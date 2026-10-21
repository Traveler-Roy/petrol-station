"""Real Vue price and return forms against the real isolated API."""
import json
import subprocess
from pathlib import Path
from decimal import Decimal

from fastapi.testclient import TestClient
import pytest

playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.daily_return_service import DailyReturnService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_daily_returns import shift
from test_daily_prices import set_order_method
from test_financial_fact_service import station
from report_preview_browser_audit import chromium_executable


def test_price_autofill_return_save_reload_and_regenerate(station,tmp_path):
    set_order_method(station); shift(station)
    root=Path(__file__).resolve().parents[1]
    entry=tmp_path/'entry.js';bundle=tmp_path/'bundle.js'
    entry.write_text(f'''
import {{createApp}} from 'vue';
import {{DailyPricesEditor}} from {json.dumps(str(root/'frontend/daily-prices-editor.js'))};
import {{DailyReturnsEditor}} from {json.dumps(str(root/'frontend/daily-returns-editor.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},registerDraftGuard:()=>()=>{{}},refreshBusinessDay:async()=>{{}}}});
window.editor=createApp({{components:{{DailyPricesEditor,DailyReturnsEditor}}, data:()=>({{step:3}}),
 template:`<button @click="step=3">价格步骤</button><button @click="step=4">回罐步骤</button><DailyPricesEditor v-if="step===3" business-date="2026-09-30"/><DailyReturnsEditor v-else business-date="2026-09-30"/>`}}).mount('#editor');
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife',
        '--alias:vue=vue/dist/vue.esm-bundler.js','--define:__VUE_OPTIONS_API__=true',
        '--define:__VUE_PROD_DEVTOOLS__=false','--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    html='<html><head><link rel="stylesheet" href="/styles.css"></head><body><div id="editor"></div><script src="/bundle.js"></script></body></html>'
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1280,'height':1000});page.set_default_timeout(15000)
        errors=[];page.on('pageerror',lambda error:errors.append(str(error)))
        page.on('dialog',lambda dialog:dialog.accept())
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path=='/bundle.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        page.goto('http://127.0.0.1:18987/')
        playwright.expect(page.get_by_label('92#原价',exact=True)).to_have_value('11.00')
        page.get_by_label('92#优惠价1',exact=True).fill('10')
        page.get_by_role('button',name='保存价格并生成价档',exact=True).click()
        playwright.expect(page.get_by_text('今日价格和价档已保存，请继续回罐核对与补录。',exact=True)).to_be_visible()
        page.get_by_role('button',name='回罐步骤',exact=True).click()
        field=page.get_by_label('92#回罐升数',exact=True)
        playwright.expect(field).to_have_value('')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_role('alert')).to_contain_text('无回罐请明确填写0')
        field.fill('1')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_text('回罐已保存，价档走字已更新；销量和收款不增加。',exact=True)).to_be_visible()
        page.reload();page.get_by_role('button',name='回罐步骤',exact=True).click()
        playwright.expect(field).to_have_value('1')
        page.get_by_role('button',name='价格步骤',exact=True).click()
        page.get_by_role('button',name='保存价格并生成价档',exact=True).click()
        playwright.expect(page.get_by_text('今日价格和价档已保存，请继续回罐核对与补录。',exact=True)).to_be_visible()
        page.get_by_role('button',name='回罐步骤',exact=True).click()
        playwright.expect(field).to_have_value('1')
        page.get_by_role('button',name='确认 92# 无回罐',exact=True).click()
        playwright.expect(field).to_have_value('0')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_text('回罐已保存，价档走字已更新；销量和收款不增加。',exact=True)).to_be_visible()
        assert DailyReturnService().view(station,'2026-09-30')['rows'][0]['liters']=='0'
        assert sum(Decimal(r['net_liters']) for r in FinancialFactService().view(station,'2026-09-30')['data']['price_tiers'])==10
        assert errors==[]
        browser.close()
