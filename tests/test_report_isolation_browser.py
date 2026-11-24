"""Real Vue/API regression for report-owned rows and report boundaries."""
import json
import subprocess
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable

pw_api=pytest.importorskip('playwright.sync_api')
expect=pw_api.expect


@pytest.fixture
def workbench(station,tmp_path,request):
    root=Path(__file__).resolve().parents[1]
    today_mode=getattr(request,'param',{}).get('today_mode',False)
    real_http=getattr(request,'param',{}).get('real_http',False)
    facts=data();facts['confirmed']=False
    facts['pumps'][0]['report_row_id']='kept-handover'
    facts['price_tiers'][0].update(report_row_id='kept-handover',report_channels={'cash':'4','member':'6','bank':'0','third_party':'0'})
    FinancialFactService().save(station,'2026-09-30',facts,0,'隔离初始资料',system_update=True)
    entry=tmp_path/'entry.js';bundle=tmp_path/'bundle.js'
    entry.write_text(f'''import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{DecisionDialogs}} from {json.dumps(str(root/'frontend/decision-dialog.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
window.switchChoice='cancel';window.leavePrompts=0;
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:guard=>{{window.guardReportPage=guard;return ()=>{{}};}},openSalesWorkbench:opts=>{{window.workbenchNavigation=opts;}},askUnsaved:async()=>{{window.leavePrompts++;return window.switchChoice;}}}});
createApp(DecisionDialogs).mount('#decision-dialogs');
window.workbench=createApp(PreviewWorkbench,{{todayMode:{json.dumps(today_mode)}}}).mount('#report-preview-app');window.workbench.loadPreview('2026-09-30');''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife','--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><div id="decision-dialogs"></div><script src="/bundle.js"></script></body></html>'
    client=TestClient(app)
    with pw_api.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(15000)
        page.on('dialog',lambda d:d.accept());errors=[];requests=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def route_request(route):
            r=route.request;path=r.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            if path=='/styles.css':return route.fulfill(body=(root/'src/petrol_station_app/static/styles.css').read_text(),content_type='text/css')
            if r.method=='POST' and path.endswith('/report-save'):
                batch=json.loads(r.post_data)
                requests.extend({**op['body'],'report_scope':batch['report_scope']} for op in batch['operations'] if op['kind']=='financial')
                if page.evaluate('Boolean(window.rejectReportSave)'):
                    return route.fulfill(status=409,json={'detail':'隔离保存冲突'})
            if r.method=='PUT' and path.endswith('/financial-facts'):
                requests.append(json.loads(r.post_data))
                if page.evaluate('Boolean(window.rejectReportSave)'):
                    return route.fulfill(status=409,json={'detail':'隔离保存冲突'})
            response=client.request(r.method,path,headers=r.headers,content=r.post_data_buffer)
            return route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        server=None
        if real_http:
            # Chromium's intercepted postData excludes file bytes. Use real
            # HTTP for upload tests so the entire multipart body reaches ASGI.
            class Handler(BaseHTTPRequestHandler):
                def log_message(self,*args):pass
                def handle_request(self):
                    body=self.rfile.read(int(self.headers.get('Content-Length','0')))
                    if self.path=='/':data=html.encode();status=200;headers={'content-type':'text/html'}
                    elif self.path=='/bundle.js':data=bundle.read_bytes();status=200;headers={'content-type':'text/javascript'}
                    elif self.path=='/styles.css':data=(root/'src/petrol_station_app/static/styles.css').read_bytes();status=200;headers={'content-type':'text/css'}
                    else:
                        if self.command=='PUT' and self.path.endswith('/financial-facts'):requests.append(json.loads(body))
                        response=client.request(self.command,self.path,headers=dict(self.headers),content=body)
                        data=response.content;status=response.status_code;headers=dict(response.headers)
                    self.send_response(status)
                    for key,value in headers.items():
                        if key.lower() not in ('content-length','transfer-encoding','connection'):self.send_header(key,value)
                    self.send_header('Content-Length',str(len(data)));self.end_headers();self.wfile.write(data)
                do_GET=do_POST=do_PUT=handle_request
            server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
            thread=Thread(target=server.serve_forever,daemon=True);thread.start()
            page.goto(f'http://127.0.0.1:{server.server_port}/')
        else:
            page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline && !window.workbench.loading')
        yield page,station,requests,tmp_path
        assert not errors,errors
        browser.close()
        if server:server.shutdown();server.server_close();thread.join(timeout=5)


def ready(page):
    page.wait_for_function('window.workbench?.financialEditor?.baseline && !window.workbench.financialEditor.actionBusy && !window.workbench.loading && !window.workbench.busy && !window.workbench.factPreviewBusy && !window.workbench.factPreviewStructurePending')


def edit(page,sheet,address,value):
    ready(page);page.locator(f'[data-sheet="{sheet}"] [data-address="{address}"]').click()
    page.locator('.sheet-cell-input').fill(value);page.locator('.sheet-cell-input').press('Enter');ready(page)


def switch(page,name):
    page.get_by_role('tab',name=name,exact=True).click();ready(page)


def save(page):
    with page.expect_response(lambda r:r.request.method=='POST' and r.url.endswith('/report-save')) as result:
        if page.evaluate('window.workbench.todayMode'):
            page.locator('.preview-top-actions').get_by_role('button', name='保存修改', exact=True).click()
        else:
            page.get_by_role('button', name='保存草稿', exact=True).click()
    assert result.value.status==200, result.value.text();ready(page)


def test_sales_add_edit_delete_save_reopen_keeps_handover(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService()
    original=service.view(station,'2026-09-30')['data']
    switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click()
    page.get_by_role('button',name='新增快报单价行',exact=True).first.click();ready(page)
    edit(page,'快报明细','B4','8.38');edit(page,'快报明细','C4','59.55')
    save(page);assert requests[-1]['report_scope']=='sales'
    saved=service.view(station,'2026-09-30')['data'];assert len(saved['sales_price_rows'])==2
    assert saved['pumps']==original['pumps'] and saved['price_tiers']==original['price_tiers']
    switch(page,'油交接班表')
    assert page.get_by_role('button',name='新增油品单价行',exact=True).count()==1
    assert page.locator('[data-sheet="油交接班表"] [data-address="I19"]').inner_text().strip()=='10'
    page.reload();ready(page);switch(page,'销售日报');page.get_by_role('button',name='快报明细',exact=True).click()
    assert page.locator('[data-sheet="快报明细"] [data-address="C4"]').inner_text().strip()=='59.55'
    edit(page,'快报明细','B3','11')
    # Price changes insert comparison-only rows. Locate the editable row by
    # document identity rather than assuming its worksheet address is fixed.
    target=page.locator('[data-sheet="快报明细"] td[data-cell-target]').all()
    address=next(c.get_attribute('data-address') for c in target if json.loads(c.get_attribute('data-cell-target'))=={'group':'sales_price_rows','index':0,'field':'net_liters'})
    edit(page,'快报明细',address,'20');save(page)
    # Deleting the source-linked sales row never deletes the actual pump.
    page.get_by_role('button',name='快报明细',exact=True).click()
    page.get_by_role('button',name='删除第1行快报单价行',exact=True).click();ready(page);save(page)
    last=service.view(station,'2026-09-30')['data']
    assert len(last['sales_price_rows'])==1 and last['pumps']==original['pumps'] and last['price_tiers']==original['price_tiers']
    page.get_by_role('button',name='快报明细',exact=True).click()
    assert page.get_by_role('button',name='销售明细整理',exact=True).count()==0
    assert page.get_by_role('region',name='销售明细整理',exact=True).count()==0
    assert page.evaluate('window.workbenchNavigation') is None
    assert service.view(station,'2026-09-30')['data']['sales_price_rows'][0]['unit_price']=='8.38'
    page.screenshot(path=str(tmp/'sales-isolated.png'),full_page=True)


def test_switch_save_discard_cancel_failure_and_undo_do_not_cross_reports(workbench):
    page,station,requests,tmp=workbench;service=FinancialFactService()
    switch(page, '油交接班表')
    page.get_by_role('button', name='价档明细', exact=True).click()
    edit(page, '油交接班表', 'I19', '11')
    # Cancel leaves the current draft and report intact.
    switch(page,'销售日报');assert page.evaluate('window.workbench.activeReport')=='handover'
    page.evaluate("window.switchChoice='save';window.rejectReportSave=true")
    switch(page,'销售日报');assert page.evaluate('window.workbench.activeReport')=='handover'
    assert service.view(station,'2026-09-30')['data']['price_tiers'][0]['unit_price']=='10'
    page.evaluate('window.rejectReportSave=false');switch(page,'销售日报')
    assert page.evaluate('window.workbench.activeReport')=='sales'
    assert requests[-1]['report_scope']=='handover'
    assert service.view(station,'2026-09-30')['data']['price_tiers'][0]['unit_price']=='11'
    assert page.locator('.preview-top-actions').get_by_role('button',name='撤销上一步修改',exact=True).is_disabled()
    page.get_by_role('button', name='快报明细', exact=True).click()
    price_cell = page.locator('[data-sheet="快报明细"] [data-cell-target*=\'"group":"sales_price_rows"\'][data-cell-target*=\'"field":"unit_price"\']')
    edit(page, '快报明细', price_cell.get_attribute('data-address'), '12')
    page.locator('.payment-more summary').click()
    page.get_by_role('button', name='撤销全部修改', exact=True).click()
    ready(page)
    assert service.view(station,'2026-09-30')['data']['price_tiers'][0]['unit_price']=='11'
    edit(page, '快报明细', price_cell.get_attribute('data-address'), '13')
    page.evaluate("window.switchChoice='discard'")
    switch(page, '油交接班表')
    assert page.evaluate('window.workbench.activeReport')=='handover'
    page.get_by_role('button', name='价档明细', exact=True).click()
    assert page.locator('[data-sheet="油交接班表"] [data-address="I19"]').inner_text().strip()=='11'
    assert len(requests)==2  # Failed save plus successful handover save only.


def test_save_and_confirm_review_from_active_tank_cell(workbench):
    from petrol_station_app.shift_report_import_service import ShiftReportImportService
    from petrol_station_app.shift_report_parser import load_shift_report

    page, site, _, _ = workbench
    source = Path(__file__).parent / 'fixtures' / 'shift_report_2026-06-25.xlsx'
    ShiftReportImportService().record(source.name, 'confirmation-fixture', source,
                                      load_shift_report(source), '2026-09-30', site)
    page.reload()
    ready(page)
    switch(page, '油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='油罐与签字').click()
    cell = page.locator('td[data-cell-target*="tank.0.opening_liters"]')
    cell.click()
    page.locator('.sheet-cell-input').fill('123')
    button = page.get_by_role('button', name='保存并确认核对', exact=True)
    writes = []
    page.on('request', lambda r: writes.append(r.url.split('/')[-1]) if r.method == 'POST'
            and r.url.endswith(('/report-save', '/confirm-shift-report')) else None)
    page.evaluate("() => { window.promptCalls = 0; window.prompt = () => { window.promptCalls++; return ''; }; }")
    page.evaluate('window.rejectReportSave = true')
    with page.expect_response(lambda r: r.url.endswith('/report-save')) as failed:
        button.click()
    assert failed.value.status == 409
    ready(page)
    assert writes == ['report-save']
    assert page.evaluate('window.workbench.hasUnsaved')
    page.evaluate('window.rejectReportSave = false')
    with page.expect_response(lambda r: r.url.endswith('/confirm-shift-report')) as confirmed:
        button.click()
    assert confirmed.value.status == 200, confirmed.value.text()
    assert confirmed.value.request.post_data_json['reason'] == ''
    assert writes == ['report-save', 'report-save', 'confirm-shift-report']
    ready(page)
    assert page.evaluate('window.guardReportPage()')
    assert page.evaluate('window.leavePrompts') == 0
    assert page.evaluate('window.promptCalls') == 0
    confirmed_button = page.locator('.payment-footer').get_by_role('button', name='已确认核对', exact=True)
    expect(confirmed_button).to_be_visible()
    expect(confirmed_button).to_be_disabled()
    page.reload()
    ready(page)
    switch(page, '油交接班表')
    assert page.evaluate('window.workbench.tankRows[0].opening_liters') == 123
    expect(confirmed_button).to_be_disabled()
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='油罐与签字').click()
    cell.click()
    page.locator('.sheet-cell-input').fill('124')
    expect(button).to_be_enabled()
    with page.expect_response(lambda r: r.url.endswith('/confirm-shift-report')) as reconfirmed:
        button.click()
    assert reconfirmed.value.ok
    ready(page)
    assert page.evaluate('window.workbench.tankRows[0].opening_liters') == 124
    expect(confirmed_button).to_be_disabled()


def test_footer_draft_save_with_overlapping_refresh_allows_leaving(workbench):
    page, _, _, _ = workbench
    switch(page, '油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='油罐与签字').click()
    cell = page.locator('td[data-cell-target*="tank.0.opening_liters"]')
    cell.click()
    page.locator('.sheet-cell-input').fill('321')
    # A same-day refresh can arrive while the save is reloading the committed snapshot.
    page.evaluate("""() => {
      const fetch = window.fetch.bind(window);
      let saved = false;
      window.fetch = async (...args) => {
        const path = String(args[0]);
        const response = await fetch(...args);
        if (path.endsWith('/report-save') && response.ok) saved = true;
        if (saved && path.endsWith('/report-preview')) {
          saved = false;
          await window.workbench.loadPreview('2026-09-30');
        }
        return response;
      };
    }""")
    with page.expect_response(lambda r: r.url.endswith('/report-save')) as saved:
        page.get_by_role('button', name='保存草稿', exact=True).click()
    assert saved.value.ok
    ready(page)
    assert page.evaluate('window.guardReportPage()')
    assert page.evaluate('window.leavePrompts') == 0
    assert page.evaluate('window.workbench.tankRows[0].opening_liters') == 321
    assert page.locator('.preview-top-actions').get_by_role('button', name='保存修改').count() == 0
    expect(page.get_by_role('button', name='保存草稿', exact=True)).to_be_disabled()
    switch(page, '销售日报')
    assert page.evaluate('window.workbench.activeReport') == 'sales'
    switch(page, '油交接班表')
    page.get_by_role('navigation', name='交接班核对分区').get_by_role('button', name='油罐与签字').click()
    cell.click()
    page.locator('.sheet-cell-input').fill('322')
    assert not page.evaluate('window.guardReportPage()')
    assert page.evaluate('window.leavePrompts') == 1


def test_generate_with_volume_difference_can_cancel_or_confirm(workbench):
    page, site, _, _ = workbench
    day = '2026-09-30'
    service = FinancialFactService()
    facts = data()
    facts['price_tiers'][0]['net_liters'] = '10.04'
    service.save(site, day, facts, 1, '确认人工采用量')
    page.reload()
    ready(page)
    revision = service.readiness(site, day)['source_revision']
    requests = []
    page.on('request', lambda r: requests.append(r.post_data_json) if r.url.endswith('/reports/generate') else None)
    page.evaluate("window.confirm = text => { window.promptText = text; return Boolean(window.acceptDifference); }")
    generate = page.get_by_role('button', name='生成报表', exact=True).filter(visible=True).last
    generate.click()
    page.wait_for_function('window.promptText && !window.workbench.formalActionPending')
    message = page.evaluate('window.promptText')
    assert all(text in message for text in ('92#', '泵码净量 10 升', '价档销量 10.04 升', '差额 +0.04 升'))
    assert not requests
    page.evaluate('window.acceptDifference=true')
    with page.expect_response(lambda r: r.url.endswith('/reports/generate')) as response:
        generate.click()
    assert response.value.json()['mode'] == 'formal'
    assert requests[-1]['expected_source_revision'] == revision and requests[-1]['accept_volume_difference'] is True
    page.wait_for_function('!window.workbench.formalActionPending')


def test_report_draft_can_be_parked_and_edited_after_switching(workbench):
    page, site, writes, _ = workbench
    service = FinancialFactService()
    day = '2026-09-30'
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    edit(page, '快报明细', 'C3', '15')
    page.evaluate("window.switchChoice='keep'")
    switch(page, '班结收款明细')
    edit(page, '班结收款明细', 'J5', '8')
    save(page)
    assert [write['report_scope'] for write in writes] == ['payment']
    assert service.view(site, day)['data']['sales_price_rows'][0]['net_liters'] == '10'

    switch(page, '销售日报')
    assert page.get_by_role('button', name='快报明细', exact=True).get_attribute('aria-pressed') == 'true'
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text() == '15.00'
    assert page.get_by_role('button', name='撤销上一步修改', exact=True).is_enabled()
    save(page)
    saved = service.view(site, day)['data']
    assert saved['sales_price_rows'][0]['net_liters'] == '15'
    assert saved['payment_recharge_refund'] == '8'


def test_undo_after_save_and_reset_to_system_after_reopening(workbench):
    page, site, writes, _ = workbench
    service = FinancialFactService()
    day = '2026-09-30'
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    edit(page, '快报明细', 'C3', '15')
    page.evaluate("window.switchChoice='save'")
    switch(page, '班结收款明细')
    edit(page, '班结收款明细', 'J5', '8')
    save(page)
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()

    undo = page.get_by_role('button', name='撤销上一步修改', exact=True)
    redo = page.get_by_role('button', name='恢复上一步修改', exact=True)
    assert undo.is_enabled()
    undo.click()
    ready(page)
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text() == '10.00'
    redo.click()
    ready(page)
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text() == '15.00'
    page.reload()
    ready(page)
    switch(page, '销售日报')
    page.get_by_role('button', name='快报明细', exact=True).click()
    assert not page.evaluate('window.workbench.hasUnsaved')
    page.locator('.payment-more summary').click()
    reset = page.get_by_role('button', name='撤销全部修改', exact=True)
    assert reset.is_enabled()
    reset.click()
    ready(page)
    assert page.evaluate('window.workbench.hasUnsaved')
    assert page.locator('[data-sheet="快报明细"] [data-address="C3"]').inner_text() == '10.00'
    assert service.view(site, day)['data']['sales_price_rows'][0]['net_liters'] == '15'
    save(page)
    saved = service.view(site, day)
    assert saved['sales_follow_handover']
    assert saved['data']['sales_price_rows'][0]['net_liters'] == '10'
    assert saved['data']['payment_recharge_refund'] == '8'


def test_reset_payment_preserves_other_report_and_can_redo_after_save(workbench):
    page, site, _, _ = workbench
    service = FinancialFactService()
    day = '2026-09-30'
    switch(page, '班结收款明细')
    edit(page, '班结收款明细', 'J5', '8')
    save(page)
    page.locator('.payment-more summary').click()
    page.get_by_role('button', name='撤销全部修改', exact=True).click()
    ready(page)
    save(page)
    assert 'payment_recharge_refund' not in service.view(site, day)['data']

    page.get_by_role('button', name='撤销上一步修改', exact=True).click()
    ready(page)
    save(page)
    assert service.view(site, day)['data']['payment_recharge_refund'] == '8'
    page.get_by_role('button', name='恢复上一步修改', exact=True).click()
    ready(page)
    save(page)
    result = service.view(site, day)['data']
    assert 'payment_recharge_refund' not in result
    assert result['price_tiers'][0]['unit_price'] == '10'


def test_reset_handover_restores_system_readings_and_signatures(workbench):
    from petrol_station_app.manual_supplement_service import ManualSupplementService
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService

    page, site, _, _ = workbench
    day = '2026-09-30'
    switch(page, '油交接班表')
    page.get_by_role('button', name='油罐与签字', exact=True).click()
    page.evaluate("""() => {
        window.workbench.applySheetLegacy('tank.0.closing_liters', '5500');
        window.workbench.applySheetLegacy('signature.cashier', '人工收银员');
    }""")
    ready(page)
    save(page)
    page.reload()
    ready(page)
    switch(page, '油交接班表')
    page.get_by_role('button', name='油罐与签字', exact=True).click()
    page.locator('.payment-more summary').click()
    page.get_by_role('button', name='撤销全部修改', exact=True).click()
    ready(page)
    save(page)
    shift = ShiftWorkflowService().shift_queries.for_business_day(day, site, 'shift')
    assert shift['tank_rows'][0]['closing_liters'] is None
    saved = ManualSupplementService().view(site, day)['supplements']['report_signatures']['data']
    assert saved['cashier'] == ''
