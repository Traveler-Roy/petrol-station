"""Actual Vue/CSS layout for price order and unobscured import notices."""
import json
import subprocess
from pathlib import Path

import pytest
playwright = pytest.importorskip('playwright.sync_api')
from report_preview_browser_audit import chromium_executable


def test_price_order_and_toast_outside_header_on_desktop_and_mobile(tmp_path):
    root=Path(__file__).resolve().parents[1]
    entry,bundle=tmp_path/'entry.js',tmp_path/'bundle.js'
    entry.write_text(f'''
import {{createApp}} from 'vue';
import {{TopBar}} from {json.dumps(str(root/'frontend/global-navigation.js'))};
import {{notify}} from {json.dumps(str(root/'frontend/notifications.js'))};
import {{DailyPricesEditor}} from {json.dumps(str(root/'frontend/daily-prices-editor.js'))};
import {{acceptProtection}} from {json.dumps(str(root/'frontend/history-protection.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=> '隔离测试站',refreshBusinessDay:async()=>{{}},registerDraftGuard:()=>()=>{{}}}});
acceptProtection({{enabled:false,revision:1,allowed_from:'0001-01-01',allowed_to:'2026-11-02'}});
import {{HistoryProtectionBanner}} from {json.dumps(str(root/'frontend/history-protection.js'))};
window.notify=notify;
window.protection=acceptProtection;
window.harness=createApp({{components:{{TopBar,HistoryProtectionBanner,DailyPricesEditor}},
 template:`<main class="workspace"><header class="topbar"><TopBar/></header><HistoryProtectionBanner/><DailyPricesEditor ref="prices" business-date="2026-06-25"/></main>`}}).mount('#app');
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',
        '--alias:vue=vue/dist/vue.esm-bundler.js','--define:__VUE_OPTIONS_API__=true',
        '--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],check=True,capture_output=True)
    oils=[{'oil':oil,'prices':[value],'listed_price':value} for oil,value in [('0#','7.61'),('95#','8.38'),('92#','7.93')]]
    server={'config':{'oils':oils},'required_oils':['0#','95#','92#'],'original_prices':{r['oil']:{'prices':[r['listed_price']],'listed_price':r['listed_price']} for r in oils},
        'mutation_permissions':{'business_date':'2026-06-25','can_modify':True,'protection_revision':1,'allowed_to':'2026-11-02'},
        'revision':1,'financial_revision':1,'source_bindings':{},'has_saved_tiers':False,'previous':{'business_date':'2026-06-24','config':{'oils':oils}},'issues':[],'price_tiers':[],'allocations':[]}
    writes=[]
    with playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(10000)
        page.on('dialog',lambda d:d.accept())
        def route_request(route):
            request=route.request;p=request.url.split('http://127.0.0.1:18987',1)[-1]
            if p=='/':return route.fulfill(body='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="app"></div><script src="/bundle.js"></script></body></html>',content_type='text/html')
            if p=='/styles.css':return route.fulfill(body=(root/'src/petrol_station_app/static/styles.css').read_text(),content_type='text/css')
            if p=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            assert p=='/api/business-days/2026-06-25/daily-prices'
            if request.method=='PUT':writes.append(request.post_data_json)
            route.fulfill(json=server)
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        headings=page.locator('.daily-price-oil h3')
        playwright.expect(headings).to_have_text(['92#','95#','0# 柴油'])
        page.get_by_role('button',name='沿用 2026-06-24 的价格').click()
        playwright.expect(headings).to_have_text(['92#','95#','0# 柴油'])
        page.get_by_role('button',name='保存价格并生成价档',exact=True).click()
        page.get_by_text('今日价格和价档已保存，请继续回罐核对与补录。',exact=True).wait_for()
        assert [r['oil'] for r in writes[0]['config']['oils']]==['92#','95#','0#']
        playwright.expect(headings).to_have_text(['92#','95#','0# 柴油'])
        playwright.expect(page.get_by_label('92#原价',exact=True)).to_have_value('7.93')
        page.evaluate("window.harness.$refs.prices.rows = window.harness.$refs.prices.rows.filter(r=>r.oil!=='92#'); window.harness.$refs.prices.addOil()")
        playwright.expect(headings).to_have_text(['92#','95#','0# 柴油'])
        for name,width,height in [('desktop',1440,1000),('mobile',390,844)]:
            page.set_viewport_size({'width':width,'height':height});page.evaluate('window.scrollTo(0,0)')
            page.evaluate("window.notify('info','本次已跳过1个重复文件；已有业务日：2026-06-25。')")
            toast=page.locator('.toast').last;toast.wait_for()
            banner=page.locator('.history-protection-banner').bounding_box();box=toast.bounding_box()
            assert box['y']>=banner['y']+banner['height']
            assert box['x']>=0 and box['x']+box['width']<=width
            assert box['y']+box['height']<=height
            assert page.locator('#toast-root').evaluate('el=>el.parentElement===document.body')
            page.screenshot(path=str(tmp_path/f'notice-{name}.png'))
        browser.close()
