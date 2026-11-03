"""Numeric typing/paste/IME with real Vue reports and isolated persistence."""
import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from test_financial_fact_service import station
from test_daily_returns import confirm
from test_handover_review import prepare_cash
from report_preview_browser_audit import chromium_executable


def test_report_numeric_input_and_text_exceptions(station, tmp_path):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[], 'tank_rows':[
        {'tank_no':1,'oil':'92#','opening_liters':1234,'closing_liters':1200,'transfer_liters':0}]},station,0,reason='数值输入隔离验证')
    prepare_cash(station); confirm(station, '2.5')
    from petrol_station_app.financial_fact_service import FinancialFactService
    financial=FinancialFactService();saved=financial.view(station,'2026-09-30');facts=saved['data']
    facts['traffic_92']='2.0';facts['pumps']=[{'oil':'92#','gross_liters':'12.5','returned_liters':'2.5'}]
    financial.save(station,'2026-09-30',facts,saved['revision'],'整数历史格式及原泵码选择测试')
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
    subprocess.run([str(root/'node_modules/.bin/esbuild'), str(entry), '--bundle', '--format=iife',
        '--alias:vue=vue/dist/vue.esm-bundler.js', '--define:__VUE_OPTIONS_API__=true',
        '--define:__VUE_PROD_DEVTOOLS__=false', '--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',
        f'--outfile={bundle}'], cwd=root, check=True, capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><script src="/bundle.js"></script></body></html>'
    client=TestClient(app)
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
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        expect=playwright.expect
        def ready():page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.busy && !window.workbench.loading')
        def cell(sheet,address):return page.locator(f'[data-sheet="{sheet}"] [data-address="{address}"]')
        def reject_text(sheet,address):
            ready();target=cell(sheet,address);target.click();field=page.locator('.sheet-cell-input')
            original=field.input_value()
            for bad in ['现金123','12abc','1e3','0x10','NaN','1,234','1.2.3','-1']:
                field.fill(bad);expect(field).to_have_value(original)
                assert not page.evaluate('window.workbench.hasUnsaved')
            field.press('Control+End');field.press('a');expect(field).to_have_value(original)
            # IME commits and old browsers without beforeinput use input fallback.
            field.evaluate('''el=>{el.dispatchEvent(new CompositionEvent('compositionstart',{bubbles:true}));
              el.value='中文';el.dispatchEvent(new InputEvent('input',{bubbles:true,isComposing:true}));
              el.dispatchEvent(new CompositionEvent('compositionend',{bubbles:true,data:'中文'}));}''')
            expect(field).to_have_value(original)
            field.evaluate('''el=>{el.value='12元';el.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertFromPaste'}));}''')
            expect(field).to_have_value(original)
            assert not page.evaluate('window.workbench.hasUnsaved')
            field.press('Escape')
        page.get_by_role('tab',name='销售日报',exact=True).click();ready()
        anchor=page.locator('[data-sheet="销售快报"] td[data-cell-target*="cumulative_before_92"]')
        reject_text('销售快报',anchor.get_attribute('data-address'))
        count=cell('销售快报','F3');count.click();field=page.locator('.sheet-cell-input')
        expect(field).to_have_attribute('inputmode','numeric');original=field.input_value()
        assert original=='2'
        field.press('Enter');expect(page.locator('.sheet-cell-input')).to_have_count(0)
        assert not page.evaluate('window.workbench.hasUnsaved')
        assert page.evaluate('window.workbench.financialEditor.document.traffic_92')=='2.0'
        expect(page.get_by_role('button',name='撤销上一步修改',exact=True)).to_be_disabled()
        count.click();field=page.locator('.sheet-cell-input')
        field.fill('2.5');expect(field).to_have_value(original);field.press('Escape')
        page.get_by_role('tab',name='班结收款明细',exact=True).click();ready()
        reject_text('班结收款明细','D4')
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        legacy=page.locator('.legacy-pump-review');legacy.locator('summary').click()
        oil_select=legacy.locator('select[data-pump-field="oil"]')
        expect(oil_select).to_have_count(1);expect(legacy.locator('input[data-pump-field="oil"]')).to_have_count(0)
        oil_select.select_option('95#');ready()
        assert page.evaluate('window.workbench.financialEditor.document.pumps[0].oil')=='95#'
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready();expect(oil_select).to_have_value('92#')
        page.get_by_role('button',name='恢复上一步修改',exact=True).click();ready();expect(oil_select).to_have_value('95#')
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready();expect(oil_select).to_have_value('92#')
        assert not page.evaluate('window.workbench.hasUnsaved')
        reject_text('油交接班表','E19')
        # Oil labels cannot receive arbitrary text; use the same explicit selector.
        cell('油交接班表','A19').click();expect(page.locator('select.sheet-cell-input')).to_be_visible()
        page.locator('select.sheet-cell-input').press('Escape')
        tank=page.locator('[data-sheet="油交接班表"] td[data-cell-target*="tank.0.opening_liters"]')
        reject_text('油交接班表',tank.get_attribute('data-address'))
        tank_oil=page.locator('[data-sheet="油交接班表"] td[data-cell-target*="tank.0.oil"]')
        tank_oil.click();expect(page.locator('select.sheet-cell-input')).to_be_visible()
        page.locator('select.sheet-cell-input').press('Escape')
        transfer=page.locator('[data-sheet="油交接班表"] td[data-cell-target*="tank.0.transfer_liters"]')
        transfer.click();field=page.locator('.sheet-cell-input');field.fill('-1.25');field.press('Enter');ready()
        expect(transfer).to_have_text('-1.25')
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        assert not page.evaluate('window.workbench.hasUnsaved')
        cell('油交接班表','E19').click();field=page.locator('.sheet-cell-input')
        expect(field).to_have_attribute('inputmode','decimal')
        field.fill('.125');field.press('Enter');ready()
        expect(cell('油交接班表','E19')).to_have_text('0.125')
        expect(cell('油交接班表','E19')).to_have_class(re.compile('sheet-modified'))
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        assert not page.evaluate('window.workbench.hasUnsaved')
        # Existing signature names and multiline notes remain editable text.
        signature=page.locator('[data-sheet="油交接班表"] td[data-cell-target*="signature.cashier"]')
        signature.click();page.locator('.sheet-cell-input').fill('张三');page.locator('.sheet-cell-input').press('Enter');ready()
        oil_select.select_option('95#');ready()
        page.get_by_role('tab',name='班结收款明细',exact=True).click();ready()
        cell('班结收款明细','A9').click();note=page.locator('textarea.sheet-note-input')
        note.fill('备注第一行\n保留中文 123 元');note.press('Control+Enter');ready()
        cell('班结收款明细','D4').click();field=page.locator('.sheet-cell-input')
        field.fill('12.34');field.press('Enter');ready()
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline');ready()
        page.get_by_role('tab',name='班结收款明细',exact=True).click();ready()
        expect(cell('班结收款明细','D4')).to_have_text('12.34')
        expect(cell('班结收款明细','A9')).to_have_text('备注第一行\n保留中文 123 元')
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(page.locator('[data-sheet="油交接班表"] td[data-cell-target*="signature.cashier"]')).to_contain_text('张三')
        legacy=page.locator('.legacy-pump-review');legacy.locator('summary').click()
        expect(legacy.locator('select[data-pump-field="oil"]')).to_have_value('95#')
        assert not failed,failed
        assert not errors,errors
        browser.close()
    client.close()
