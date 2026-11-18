"""Re-entering a loaded report must refresh its editor's data and CAS together."""
import json
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_daily_returns import prepare, confirm
from report_preview_browser_audit import chromium_executable


def test_same_day_return_updates_refresh_clean_editor_but_preserve_conflicting_drafts(station, tmp_path):
    prepare(station)
    financial = FinancialFactService()
    root = Path(__file__).resolve().parents[1]
    entry, bundle = tmp_path/'entry.js', tmp_path/'bundle.js'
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
        f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    html='<html><body><div id="report-preview-app"></div><script src="/bundle.js"></script></body></html>'
    client=TestClient(app)
    with playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page();page.set_default_timeout(15000)
        errors=[];writes=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            if request.method == 'POST' and path.endswith('/report-save'):
                financial_op = next(op for op in request.post_data_json['operations'] if op['kind'] == 'financial')
                writes.append((path, response.status_code, financial_op['body']))
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        def ready():
            page.wait_for_function('window.workbench?.financialEditor?.baseline && !window.workbench.financialEditor.busy && !window.workbench.loading && !window.workbench.factPreviewBusy')
        ready()
        first_revision=page.evaluate('window.workbench.financialEditor.revision')
        # Same-tab workflow step updates facts while the report stays mounted.
        confirm(station,'2.5')
        current=financial.view(station,'2026-09-30')
        assert current['revision']>first_revision
        page.evaluate("window.workbench.loadPreview('2026-09-30')");ready()
        assert page.evaluate('window.workbench.financialEditor.revision')==current['revision']
        assert page.evaluate('window.workbench.financialEditor.document.return_oil_totals')=={'92#':'2.5'}
        page.evaluate("window.workbench.financialEditor.applyCell({group:'report',field:'payment_note'},'本次保存')")
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function('!window.workbench.busy && !window.workbench.hasUnsaved');ready()
        assert financial.view(station,'2026-09-30')['data']['payment_note']=='本次保存'
        assert writes[-1][1]==200 and writes[-1][2]['expected_revision']==current['revision']
        # Repeated return revisions and report activation must not reuse old CAS.
        for liters in ['1.5','0']:
            confirm(station,liters)
            page.evaluate("window.dispatchEvent(new CustomEvent('petrol:report-preview-activate'))")
            revision=financial.view(station,'2026-09-30')['revision']
            page.wait_for_function('(r)=>window.workbench.financialEditor?.revision===r',arg=revision);ready()
        # Automatic refresh must not silently rebase/replace a user's draft.
        page.evaluate("window.workbench.financialEditor.applyCell({group:'report',field:'payment_note'},'保留我的草稿')")
        draft_revision=page.evaluate('window.workbench.financialEditor.revision')
        other=financial.view(station,'2026-09-30');other['data']['payment_note']='另一窗口已保存'
        financial.save(station,'2026-09-30',other['data'],other['revision'],'第二窗口')
        page.evaluate("window.workbench.loadPreview('2026-09-30')");ready()
        assert page.evaluate('window.workbench.financialEditor.document.payment_note')=='保留我的草稿'
        assert page.evaluate('window.workbench.financialEditor.revision')==draft_revision
        page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True).click()
        page.wait_for_function("window.workbench.errorStage === 'save' && window.workbench.error.includes('本报表或共同依据已变化')")
        assert writes[-1][1]==409
        assert financial.view(station,'2026-09-30')['data']['payment_note']=='另一窗口已保存'
        assert page.evaluate('window.workbench.financialEditor.document.payment_note')=='保留我的草稿'
        assert errors==[]
        browser.close()
