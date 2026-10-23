"""Partial subtotals remain visible and locate real missing inputs in Vue."""
import json
import re
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

playwright=pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from test_daily_returns import confirm
from test_financial_fact_service import station
from test_handover_review import prepare_cash
from report_preview_browser_audit import chromium_executable


def test_partial_zero_and_pending_subtotals_locate_missing_inputs_and_survive_reload(station,tmp_path):
    prepare_cash(station);confirm(station,'2.5')
    root=Path(__file__).resolve().parents[1];entry=tmp_path/'entry.js';bundle=tmp_path/'bundle.js'
    entry.write_text(f'''
import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:()=>()=>{{}}}});
window.workbench=createApp(PreviewWorkbench).mount('#report-preview-app');window.workbench.loadPreview('2026-09-30');
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',
        '--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true',
        '--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="report-preview-app"></div><script src="/bundle.js"></script></body></html>'
    client=TestClient(app)
    with playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(12000)
        errors=[];failures=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if response.status_code>=400:failures.append((path,response.status_code,response.text))
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表',exact=True).click()
        expect=playwright.expect
        def ready():page.wait_for_function('!window.workbench.factPreviewBusy && !window.workbench.busy && !window.workbench.loading')
        def cell(address):return page.locator(f'[data-sheet="油交接班表"] [data-address="{address}"]')
        def edit(address,value):
            ready();cell(address).click();page.locator('.sheet-cell-input').fill(value);page.locator('.sheet-cell-input').press('Enter');ready()
        ready();expect(cell('E21')).to_have_text('10');expect(cell('J21')).to_have_text('100.00')
        edit('E20','')
        for address,amount in [('E21','10'),('J21','100.00')]:
            expect(cell(address)).to_contain_text(amount)
            expect(cell(address).locator('.sheet-subtotal-note')).to_have_text('已填小计，缺 1 项')
            # Same number, changed completeness: a missing warning still opens.
            expect(cell(address)).not_to_have_class(re.compile(r'\bsheet-derived\b'))
        cell('J21').locator('.sheet-subtotal-note').click()
        panel=page.get_by_role('region',name='修改与联动详情')
        expect(panel).to_contain_text('已填小计，缺 1 项')
        panel.get_by_role('button',name=re.compile('定位待补齐：.*现金升数')).click()
        expect(cell('E20')).to_be_focused()
        page.screenshot(path=str(tmp_path/'cash-subtotal-missing-input.png'))
        panel.get_by_role('button',name='关闭详情',exact=True).click()
        edit('E20','0');expect(page.locator('.sheet-subtotal-note')).to_have_count(0)
        edit('E19','')
        expect(cell('E21')).to_contain_text('0');expect(cell('J21')).to_contain_text('0.00')
        expect(cell('E21').locator('.sheet-subtotal-note')).to_have_text('已填小计，缺 1 项')
        edit('E20','')
        expect(cell('E21')).to_contain_text('—');expect(cell('J21')).to_contain_text('—')
        expect(cell('E21').locator('.sheet-subtotal-note')).to_have_text('待补齐，缺 2 项')
        expect(cell('J21').locator('.sheet-subtotal-note')).to_have_text('待补齐，缺 2 项')
        page.get_by_role('button',name='撤销上一步修改',exact=True).click();ready()
        expect(cell('E21').locator('.sheet-subtotal-note')).to_have_text('已填小计，缺 1 项')
        page.get_by_role('button',name='恢复上一步修改',exact=True).click();ready()
        expect(cell('E21').locator('.sheet-subtotal-note')).to_have_text('待补齐，缺 2 项')
        edit('E19','2.5');edit('E20','0')
        expect(cell('E21')).to_have_text('2.5');expect(cell('J21')).to_have_text('25.00')
        expect(page.locator('.sheet-subtotal-note')).to_have_count(0)
        edit('E20','')
        page.get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(cell('E21')).to_contain_text('2.5');expect(cell('J21')).to_contain_text('25.00')
        expect(cell('E21').locator('.sheet-subtotal-note')).to_have_text('已填小计，缺 1 项')
        expect(cell('J21').locator('.sheet-subtotal-note')).to_have_text('已填小计，缺 1 项')
        page.locator('.report-paper-section[data-section="prices"]').screenshot(path=str(tmp_path/'cash-subtotals-saved.png'))
        assert not errors,errors
        assert not failures,failures
        browser.close()
    client.close()
