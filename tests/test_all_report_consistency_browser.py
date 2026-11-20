"""Real worksheet edits, trial calculations and session undo/redo over isolated APIs."""
import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from test_daily_returns import prepare, confirm
from test_financial_fact_service import station
from test_handover_review import prepare_cash
from report_preview_browser_audit import chromium_executable


def test_all_report_edit_totals_markers_and_undo_redo(station, tmp_path):
    from test_financial_fact_service import data
    from petrol_station_app.financial_fact_service import FinancialFactService
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    FinancialFactService().save(station,'2026-09-30',data(),0,'合成核对')
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[{'gun_no':1,'oil':'92#','start_meter':100,'end_meter':111}],'tank_rows':[{'tank_no':1,'oil':'92#','opening_liters':200,'incoming_liters':0,'transfer_liters':0,'closing_liters':190}]},station,0,reason='合成读数')
    root = Path(__file__).resolve().parents[1]
    entry = tmp_path / 'entry.js'; bundle = tmp_path / 'bundle.js'
    entry.write_text(f'''
import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:()=>()=>{{}}}});
window.workbench=createApp(PreviewWorkbench).mount('#report-preview-app');
window.workbench.loadPreview('2026-09-30');
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',
        '--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true',
        '--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><script src="/bundle.js"></script></body></html>'
    client = TestClient(app)  # Fixtures initialize storage; unrelated startup backup is outside this test.
    with playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(12000)
        errors=[];failed=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if response.status_code>=400:failed.append((path,response.status_code,response.text))
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表',exact=True).click()
        expect=playwright.expect
        def ready():
            page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.busy && !window.workbench.loading')
        def cell(address):return page.locator(f'[data-sheet="油交接班表"] [data-address="{address}"]')
        def edit(address,value):
            ready();cell(address).click();page.locator('.sheet-cell-input').fill(value);page.locator('.sheet-cell-input').press('Enter');ready()
        ready()
        footer_save=page.locator('.payment-footer').get_by_role('button',name='保存草稿',exact=True)
        expect(footer_save).to_be_visible()
        expect(footer_save).to_be_disabled()
        expect(page.get_by_role('button',name='保存修改',exact=True)).to_have_count(0)
        original_fact_status=page.evaluate('({source:window.workbench.financialEditor.document.source,confirmed:window.workbench.financialEditor.document.confirmed})')
        expect(page.locator('.report-confirmation')).to_have_count(0)
        expect(page.locator('.report-fact-entry').get_by_text('资料来源',exact=True)).to_have_count(0)
        expect(page.locator('.report-fact-entry input[type=checkbox]')).to_have_count(0)
        legend=page.get_by_role('note',name='角标说明')
        expect(legend).to_contain_text('红色角标：手动修改')
        expect(legend).to_contain_text('蓝色角标：自动计算变化')
        expect(legend).to_contain_text('保存、重新打开后角标仍保留；恢复系统初始值后角标消失')
        assert legend.evaluate('el=>parseFloat(getComputedStyle(el).fontSize)')>=18
        legend.screenshot(path=str(tmp_path/'marker-legend-desktop.png'))
        page.set_viewport_size({'width':390,'height':844})
        bounds=legend.bounding_box()
        assert bounds['x']>=0 and bounds['x']+bounds['width']<=390
        legend.screenshot(path=str(tmp_path/'marker-legend-mobile.png'))
        page.set_viewport_size({'width':1440,'height':1000})
        page.get_by_role('tab',name='销售日报',exact=True).click();ready()
        def sales(address):return page.locator(f'[data-sheet="销售快报"] [data-address="{address}"]')
        expect(page.locator('.sheet-subtotal-note')).to_have_count(0)
        expect(page.locator('.report-review-summary')).not_to_contain_text('未填齐')
        sales('F3').click()
        page.locator('.sheet-cell-input').fill('5')
        expect(footer_save).to_be_enabled()
        page.locator('.sheet-cell-input').press('Enter');ready()
        expect(sales('F3')).to_have_class(re.compile('sheet-modified'))
        total=page.evaluate("window.workbench.payload.printable_sheets.sales[0].rows.find(r=>r.cells.some(c=>c.value==='合计')).number")
        expect(sales(f'F{total}')).to_have_text('5')
        expect(sales(f'F{total}')).to_have_class(re.compile('sheet-derived'))
        sales(f'F{total}').click()
        panel=page.get_by_role('region',name='修改与联动详情')
        expect(panel).to_contain_text('车流量合计');expect(panel).to_contain_text('当前 5')
        panel.get_by_role('button',name='关闭详情').click()
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        expect(sales('F3')).to_have_text('1')
        expect(sales(f'F{total}')).not_to_have_class(re.compile('sheet-derived'))
        page.get_by_role('button',name='恢复上一步修改',exact=True).click();ready()
        page.get_by_role('tab',name='班结收款明细',exact=True).click();ready()
        def pay(address):return page.locator(f'[data-sheet="班结收款明细"] [data-address="{address}"]')
        address=page.evaluate("window.workbench.payload.printable_sheets.payment[0].rows.flatMap(r=>r.cells).find(c=>c.descriptor.fact_target?.channel_id==='cash'&&c.descriptor.fact_target.field==='fuel_sales').address")
        pay(address).click();page.locator('.sheet-cell-input').fill('70');page.locator('.sheet-cell-input').press('Enter');ready()
        expect(pay('P4')).to_have_text('90.00');expect(pay('Q4')).to_have_text('10.00')
        expect(pay('P4')).to_have_class(re.compile('sheet-derived'))
        expect(pay('P8')).to_have_class(re.compile('sheet-derived'))
        expect(pay('C4')).to_have_text('100.00')
        pay('P4').click()
        expect(panel.locator('article')).to_have_count(1)
        expect(panel).to_contain_text('系统初始 未填 → 当前 90')
        expect(panel).not_to_contain_text('应收与实收核对')
        expect(panel).not_to_contain_text('参考')
        expect(panel).not_to_contain_text('计算依据')
        expect(panel).not_to_contain_text('定位')
        close=panel.get_by_role('button',name='关闭详情',exact=True)
        expect(close).to_have_text('×')
        expect(panel.get_by_text('修改与联动详情',exact=True)).to_have_count(0)
        expect(panel.get_by_role('button',name='查看全部变化',exact=True)).to_be_visible()
        assert panel.locator('.sheet-review-label').evaluate('el=>parseFloat(getComputedStyle(el).fontSize)') >= 20
        assert panel.locator('.sheet-review-current').evaluate('el=>parseFloat(getComputedStyle(el).fontSize)') >= 24
        panel.screenshot(path=str(tmp_path/'compact-change-details.png'))
        page.set_viewport_size({'width':390,'height':844})
        bounds=panel.bounding_box()
        assert bounds['x']>=0 and bounds['x']+bounds['width']<=390
        expect(close).to_be_visible()
        panel.screenshot(path=str(tmp_path/'compact-change-details-mobile.png'))
        page.set_viewport_size({'width':1440,'height':1000})
        panel.get_by_role('button',name='查看全部变化',exact=True).click()
        assert panel.locator('article').count()>1
        close.click();expect(panel).to_have_count(0)
        pay('P4').focus();page.keyboard.press('Enter');expect(panel).to_be_visible()
        page.keyboard.press('Escape');expect(panel).to_have_count(0)

        expect(page.locator('.sheet-subtotal-note')).to_have_count(0)
        expect(page.locator('.report-review-summary')).not_to_contain_text('未填齐')
        address_blank=page.evaluate("window.workbench.payload.printable_sheets.payment[0].rows.flatMap(r=>r.cells).find(c=>c.descriptor.fact_target?.channel_id==='cash'&&c.descriptor.fact_target.field==='non_oil_sales').address")
        pay(address_blank).click();page.locator('.sheet-cell-input').fill('');page.locator('.sheet-cell-input').press('Enter');ready()
        expect(pay(address_blank)).to_have_text('')
        expect(pay('P4')).to_have_text('90.00')
        expect(page.locator('.sheet-subtotal-note')).to_have_count(0)
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        opening=page.locator("""td[data-cell-target*='"field":"tank.0.opening_liters"']""")
        opening.click();page.locator('.sheet-cell-input').fill('250');page.locator('.sheet-cell-input').press('Enter');ready()
        expect(opening).to_have_text(re.compile(r'^250(?:\.0+)?$'))
        expect(opening).to_have_class(re.compile('sheet-modified'))
        expect(page.locator('.report-section-totals')).to_have_count(0)
        expect(page.locator('[data-summary-address]')).to_have_count(0)
        cashier=page.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
        cashier.click();page.locator('.sheet-cell-input').fill('顶部保存收银员')
        expect(footer_save).to_be_enabled()
        footer_save.click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        expect(footer_save).to_be_disabled()
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline');ready()
        assert page.evaluate('({source:window.workbench.financialEditor.document.source,confirmed:window.workbench.financialEditor.document.confirmed})')==original_fact_status
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(cashier).to_contain_text('顶部保存收银员')
        page.get_by_role('tab',name='班结收款明细',exact=True).click();ready()
        expect(pay('P4')).to_have_class(re.compile('sheet-derived'));expect(pay(address)).to_have_class(re.compile('sheet-modified'))
        page.get_by_role('tab',name='销售日报',exact=True).click();ready()
        expect(sales('F3')).to_have_class(re.compile('sheet-modified'));expect(sales(f'F{total}')).to_have_class(re.compile('sheet-derived'))
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(opening).to_have_text(re.compile(r'^250(?:\.0+)?$'));expect(opening).to_have_class(re.compile('sheet-modified'))
        expect(page.locator('.report-section-totals')).to_have_count(0)
        page.screenshot(path=str(tmp_path/'handover-without-summary-cards.png'))
        assert not errors,errors
        assert not failed,failed
        browser.close()
    client.close()
