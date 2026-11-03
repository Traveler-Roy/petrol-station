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


def test_channels_balance_markers_save_reload_and_session_undo_redo(station, tmp_path):
    prepare_cash(station); confirm(station, '2.5')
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
        initial={address:cell(address).locator('.sheet-cell-value').inner_text() for address in ('B19','C19','D19','B20','C20','D20')}
        total=page.evaluate("window.workbench.payload.printable_sheets.handover[0].rows.find(r=>r.cells.some(c=>c.value==='合计')).number")
        undo=page.get_by_role('button',name='撤销上一步修改',exact=True)
        redo=page.get_by_role('button',name='恢复上一步修改',exact=True)
        expect(undo).to_be_disabled();expect(redo).to_be_disabled()
        edit('E19','3')
        expect(page.locator('.sheet-balance-summary')).to_contain_text('1 项差额待核对')
        expect(cell('D19')).to_have_class(re.compile('sheet-unbalanced'))
        expect(cell('E19')).to_have_class(re.compile('sheet-modified'))
        expect(cell('J19')).to_have_class(re.compile('sheet-derived'))
        expect(cell(f'E{total}')).to_have_class(re.compile('sheet-derived'))
        for address,value in initial.items():expect(cell(address).locator('.sheet-cell-value')).to_have_text(value)
        edit('F19','7')
        expect(page.locator('.sheet-balance-summary')).to_have_count(0)
        expect(undo).to_be_enabled()
        cell(f'E{total}').click()
        panel=page.get_by_role('region',name='修改与联动详情')
        expect(panel).to_contain_text('现金升数合计')
        expect(panel).to_contain_text('系统初始 10 → 当前 3')
        expect(panel).to_contain_text('（-7）')
        panel.screenshot(path=str(tmp_path/'linked-change-details.png'))
        panel.get_by_role('button',name='关闭详情').click()
        undo.click();ready();expect(cell('F19')).to_have_text('0');expect(redo).to_be_enabled()
        undo.click();ready();expect(cell('E19')).to_have_text('10')
        expect(page.locator('td.sheet-derived')).to_have_count(0)
        expect(page.locator('td.sheet-modified')).to_have_count(0)
        expect(redo).to_be_enabled();expect(undo).to_be_disabled()
        redo.click();ready();expect(cell('E19')).to_have_text('3')
        cell('D19').focus();page.keyboard.press('Control+Shift+Z');ready();expect(cell('F19')).to_have_text('7')
        undo.click();ready();edit('F19','6');expect(redo).to_be_disabled()
        edit('F19','7')
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        expect(undo).to_be_enabled()
        undo.click();ready();expect(cell('F19')).to_have_text('6')
        assert page.evaluate('window.workbench.hasUnsaved')
        redo.click();ready();expect(cell('F19')).to_have_text('7')
        assert not page.evaluate('window.workbench.hasUnsaved')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(cell('E19')).to_have_class(re.compile('sheet-modified'))
        expect(cell('J19')).to_have_class(re.compile('sheet-derived'))
        expect(cell(f'E{total}')).to_have_class(re.compile('sheet-derived'))
        expect(undo).to_be_disabled();expect(redo).to_be_disabled()
        for address,value in initial.items():expect(cell(address).locator('.sheet-cell-value')).to_have_text(value)
        # A saved legacy signature is also undoable and becomes a new draft.
        signature=page.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
        signature.click();page.locator('.sheet-cell-input').fill('合成收银员');page.locator('.sheet-cell-input').press('Enter');ready()
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click();page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        undo.click();ready();expect(signature).to_have_text('收银员：')
        assert page.evaluate('window.workbench.hasUnsaved')
        redo.click();ready();expect(signature).to_have_text('收银员：合成收银员')
        assert not page.evaluate('window.workbench.hasUnsaved')
        # Alignment is explicit and is one undo step, including the derived gross.
        edit('E19','4')
        align=page.get_by_role('button',name='对齐第1个价档净销量',exact=True)
        expect(align).to_be_enabled();expect(cell('D19')).to_contain_text('10')
        page.locator('.report-paper-section[data-section="prices"]').screenshot(path=str(tmp_path/'net-alignment-action.png'))
        align.click();ready()
        expect(cell('D19')).to_have_text('11');expect(cell('B19')).to_have_text('11');expect(cell('C19')).to_have_text('0')
        expect(cell(f'D{total}')).to_have_text('11')
        expect(cell('D19')).to_have_class(re.compile('sheet-derived'))
        expect(cell('D19')).not_to_have_class(re.compile('sheet-modified'))
        expect(align).to_have_count(0)
        undo.click();ready();expect(cell('D19')).to_contain_text('10');expect(cell('B19')).to_have_text('10');expect(cell('E19')).to_have_text('4')
        redo.click();ready();expect(cell('D19')).to_have_text('11');expect(cell('B19')).to_have_text('11')
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click();page.wait_for_function('!window.workbench.hasUnsaved && !window.workbench.busy')
        page.reload();page.wait_for_function('window.workbench?.financialEditor?.baseline')
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        expect(cell('D19')).to_have_text('11');expect(cell('D19')).to_have_class(re.compile('sheet-derived'))
        expect(cell('C20')).to_have_text(initial['C20'])
        page.get_by_role('tab',name='销售日报',exact=True).click();ready()
        page.get_by_role('button',name='快报明细',exact=True).click()
        quick=page.locator('[data-sheet="快报明细"] [data-address="C3"]')
        expect(quick).to_have_text('11');expect(quick).to_have_class(re.compile('sheet-derived'));expect(quick).not_to_have_class(re.compile('sheet-modified'))
        page.get_by_role('tab',name='油交接班表',exact=True).click();ready()
        edit('D19','12');expect(cell('D19')).to_have_class(re.compile('sheet-modified'))
        undo.click();ready();expect(cell('D19')).to_have_text('11');expect(cell('D19')).to_have_class(re.compile('sheet-derived'))
        cell('D19').click();page.locator('.sheet-cell-input').press('Escape')
        cell(f'D{total}').click();panel.screenshot(path=str(tmp_path/'aligned-net-details.png'))
        panel.get_by_role('button',name='关闭详情').click()
        assert not failed,failed
        assert not errors,errors
        browser.close()
    client.close()
