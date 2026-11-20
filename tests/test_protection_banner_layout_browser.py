"""Actual banner/editor layout at desktop, zoom-equivalent and mobile sizes."""
import json
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient
import pytest
playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def test_protection_notice_scrolls_away_and_never_covers_report_controls(station, tmp_path):
    root=Path(__file__).resolve().parents[1]
    FinancialFactService().save(station,'2026-09-30',data(),0,'合成布局核对')
    entry,bundle=tmp_path/'entry.js',tmp_path/'browser.js'
    entry.write_text(f'''
import {{createApp}} from 'vue';
import {{PreviewWorkbench}} from {json.dumps(str(root/'frontend/report-preview.js'))};
import {{TopBar}} from {json.dumps(str(root/'frontend/global-navigation.js'))};
import {{HistoryProtectionBanner,acceptProtection}} from {json.dumps(str(root/'frontend/history-protection.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},getBusinessDate:()=> '2026-09-30',registerDraftGuard:()=>()=>{{}}}});
acceptProtection({{enabled:false,revision:1,allowed_from:'2026-09-01',allowed_to:'2026-09-30'}});
const mode=new URL(location.href).searchParams.get('mode')||'report';
window.harness=createApp({{components:{{TopBar,HistoryProtectionBanner,PreviewWorkbench}},data:()=>({{mode}}),
 template:`<div class="app-shell" :class="{{'report-preview-mode':mode==='report'}}"><main class="workspace"><header class="topbar"><TopBar/></header><HistoryProtectionBanner/><section class="view-panel active" :class="mode==='report'?'report-preview-view':'today-work-view'"><div id="report-preview-app" class="report-preview-mount"><PreviewWorkbench ref="editor" :today-mode="mode==='today'"/></div></section><div style="height:2200px"></div></main></div>`}}).mount('#app');
window.workbench=window.harness.$refs.editor;window.workbench.loadPreview('2026-09-30');
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife','--alias:vue=vue/dist/vue.esm-bundler.js','--loader:.css=empty','--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],check=True,capture_output=True)
    html='<html><head><meta name="viewport" content="width=device-width,initial-scale=1"><link rel="stylesheet" href="/styles.css"></head><body><div id="app"></div><script src="/browser.js"></script></body></html>'
    writes=[];errors=[]
    with TestClient(app) as client,playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        for mode in ('report','today'):
            for name,width,height,scale in [('desktop',1920,1080,1),('125',1536,864,1.25),('150',1280,720,1.5),('200',960,540,2),('mobile',390,844,1)]:
                context=browser.new_context(viewport={'width':width,'height':height},device_scale_factor=scale)
                page=context.new_page();page.set_default_timeout(15000)
                page.on('pageerror',lambda e:errors.append(str(e)))
                def route_request(route):
                    request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
                    if path.startswith('/?'):return route.fulfill(body=html,content_type='text/html')
                    if path=='/browser.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
                    if path=='/api/system/history-protection':
                        assert request.method=='PUT';writes.append(request.post_data_json)
                        return route.fulfill(json={'enabled':True,'revision':2,'allowed_from':'2026-09-01','allowed_to':'2026-09-30'})
                    response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
                    route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
                page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/?mode='+mode)
                page.wait_for_function('window.workbench?.financialEditor?.baseline')
                top_save=page.locator('.preview-top-actions').get_by_role('button',name='保存修改',exact=True)
                if mode=='today':
                    playwright.expect(top_save).to_be_visible()
                else:
                    playwright.expect(top_save).to_have_count(0)
                    playwright.expect(page.get_by_role('button',name='保存草稿')).to_be_visible()
                # Keep the toolbar inside a long report, rather than testing
                # the normal sticky exit after its containing report has ended.
                page.evaluate("() => {const tail=document.createElement('div');tail.style.height='2200px';document.querySelector('.preview-shell').appendChild(tail);}")
                banner=page.locator('.history-protection-banner')
                playwright.expect(banner).to_be_visible()
                assert banner.evaluate('el=>getComputedStyle(el).position')=='static'
                b=banner.bounding_box();top=page.locator('.topbar').bounding_box()
                assert b['y']>=top['y']+top['height']-1
                if width>=960:assert b['height']<=60,b
                for y in (600,1200):
                    page.evaluate('(y)=>window.scrollTo(0,y)',y)
                    page.wait_for_timeout(100)
                    geometry=page.evaluate('''() => {
                        const bar=document.querySelector('.topbar'),header=document.querySelector('.preview-sticky-header');
                        const a=bar.getBoundingClientRect(),b=header.getBoundingClientRect();
                        const visibleTop=getComputedStyle(bar).position==='sticky'?a.bottom:0;
                        const action=header.querySelector('.preview-tabs button');const box=action.getBoundingClientRect();
                        const save=document.querySelector('.payment-footer-actions button') || header.querySelector('.preview-save-button'),saveBox=save.getBoundingClientRect();
                        return {top:b.top,visibleTop,bannerBottom:document.querySelector('.history-protection-banner').getBoundingClientRect().bottom,
                            hit:action.contains(document.elementFromPoint(box.left+box.width/2,box.top+box.height/2)),
                            saveVisible:saveBox.top>=0&&saveBox.bottom<=innerHeight&&saveBox.left>=0&&saveBox.right<=innerWidth,
                            saveHit:save.contains(document.elementFromPoint(saveBox.left+saveBox.width/2,saveBox.top+saveBox.height/2))};
                    }''')
                    assert geometry['bannerBottom']<0,geometry
                    assert geometry['top']>=geometry['visibleTop']-1,geometry
                    assert geometry['hit'],geometry
                    assert geometry['saveVisible'] and geometry['saveHit'],geometry
                page.screenshot(path=str(tmp_path/f'{mode}-{name}.png'))
                page.locator('.preview-sticky-header').screenshot(path=str(tmp_path/f'top-save-{mode}-{name}.png'))
                if mode=='today' and name=='mobile':
                    page.get_by_role('tab',name='油交接班表',exact=True).click()
                    signature=page.locator('td[data-cell-target*=\'"field":"signature.cashier"\']')
                    signature.click();page.locator('.sheet-cell-input').fill('保留输入');page.locator('.sheet-cell-input').press('Enter')
                    page.evaluate('window.scrollTo(0,0)')
                    banner.get_by_role('button',name='恢复历史数据保护').click()
                    playwright.expect(banner).to_have_count(0)
                    assert writes[-1]['enabled'] is True
                    playwright.expect(signature).to_contain_text('保留输入')
                context.close()
        assert len(writes)==1,writes
        assert not errors,errors
        browser.close()
