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
import {{WorkflowTask, panelState}} from {json.dumps(str(root/'frontend/today-workflow-task.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
Object.assign(PetrolAppBridge,{{getStationName:()=>{json.dumps(station)},registerDraftGuard:()=>()=>{{}},refreshBusinessDay:async()=>{{}}}});
panelState.model = {{dailyReturns:true,businessDate:'2026-09-30',actions:[]}};
createApp(WorkflowTask).mount('#editor');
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
        playwright.expect(page.get_by_label('92#回罐原价',exact=True)).to_have_value('11.00')
        page.get_by_role('button',name='固定优惠价',exact=True).click()
        oil_selector = page.get_by_role('group', name='选择油品', exact=True)
        first = page.get_by_label('92#固定优惠价 1', exact=True)
        first.fill('1.23')
        page.get_by_role('button',name='试算价档',exact=True).click()
        playwright.expect(page.get_by_text('已填写 1 个固定优惠价，本次匹配到 0 个价档。',exact=True)).to_be_visible()
        playwright.expect(page.locator('.daily-price-results .sheet-fixed-discount')).to_have_count(0)
        first.fill('9.99')
        oil_selector.get_by_role('button',name='95#',exact=True).click()
        page.get_by_label('95#固定优惠价 1',exact=True).fill('8.75')
        oil_selector.get_by_role('button',name='92#',exact=True).click()
        playwright.expect(first).to_have_value('9.99')
        add_price = page.get_by_role('button', name='＋ 添加价格', exact=True)
        add_price.click()
        second = page.get_by_label('92#固定优惠价 2',exact=True)
        playwright.expect(second).to_be_focused()
        first_row, second_row = page.locator('.daily-price-field').all()
        assert first_row.bounding_box()['x'] == second_row.bounding_box()['x']
        assert first_row.bounding_box()['y'] + first_row.bounding_box()['height'] < second_row.bounding_box()['y']
        assert second_row.bounding_box()['y'] + second_row.bounding_box()['height'] < add_price.bounding_box()['y']
        for field in (first, second):
            field.click()
            playwright.expect(field).to_have_css('outline-style', 'none')
            playwright.expect(field).to_have_css('box-shadow', 'none')
            playwright.expect(field.locator('..')).to_have_css('outline-style', 'solid')
        page.screenshot(path=str(tmp_path/'fixed-prices-vertical.png'))
        second.fill('8.45')
        page.get_by_role('button',name='删除固定优惠价 2',exact=True).click()
        assert second.count() == 0
        page.screenshot(path=str(tmp_path/'fixed-prices.png'))
        limit_message = '本次生成 1002 个价档，超过 1000 行上限。请检查或补充固定优惠价后重新试算。'
        def over_limit(route):
            request = route.request
            response = client.post('/api/business-days/2026-09-30/daily-prices/preview',
                                   headers=request.headers, content=request.post_data_buffer)
            route.fulfill(json={**response.json(), 'generation_error': limit_message})
        page.route('**/daily-prices/preview', over_limit, times=1)
        save_prices = page.get_by_role('button', name='保存价格并生成价档', exact=True)
        page.get_by_role('button',name='试算价档',exact=True).click()
        playwright.expect(page.get_by_role('alert').filter(has_text=limit_message)).to_be_visible()
        playwright.expect(save_prices).to_be_disabled()
        first.fill('9.98')
        first.fill('9.99')
        playwright.expect(save_prices).to_be_enabled()
        page.get_by_role('button',name='试算价档',exact=True).click()
        playwright.expect(page.get_by_text('已填写 2 个固定优惠价，本次匹配到 1 个价档。',exact=True)).to_be_visible()
        matched_price = page.locator('.daily-price-results td').filter(has=page.locator('.sheet-fixed-discount'))
        playwright.expect(matched_price).to_contain_text('9.99')
        assert FinancialFactService().view(station,'2026-09-30')['revision'] == 0
        page.get_by_role('button',name='保存价格并生成价档',exact=True).click()
        playwright.expect(page.get_by_text('价档已生成。可在报表预览核对和微调净销量。',exact=True)).to_be_visible()
        page.get_by_role('button',name='回罐核对',exact=True).click()
        field=page.get_by_label('92#回罐升数',exact=True)
        playwright.expect(field).to_have_value('0')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_text('回罐已保存，价档走字已更新；销量和收款不增加。',exact=True)).to_be_visible()
        field.fill('1')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_text('回罐已保存，价档走字已更新；销量和收款不增加。',exact=True)).to_be_visible()
        page.reload();page.get_by_role('button',name='回罐核对',exact=True).click()
        playwright.expect(field).to_have_value('1')
        page.get_by_role('button',name='固定优惠价',exact=True).click()
        playwright.expect(page.get_by_label('92#固定优惠价 1',exact=True)).to_have_value('9.99')
        page.get_by_role('button',name='保存价格并生成价档',exact=True).click()
        playwright.expect(page.get_by_text('价档已生成。可在报表预览核对和微调净销量。',exact=True)).to_be_visible()
        page.get_by_role('button',name='回罐核对',exact=True).click()
        playwright.expect(field).to_have_value('1')
        field.fill('')
        field.blur()
        playwright.expect(field).to_have_value('0')
        page.get_by_role('button',name='保存回罐并更新价档',exact=True).click()
        playwright.expect(page.get_by_text('回罐已保存，价档走字已更新；销量和收款不增加。',exact=True)).to_be_visible()
        assert DailyReturnService().view(station,'2026-09-30')['rows'][0]['liters']=='0'
        assert sum(Decimal(r['net_liters']) for r in FinancialFactService().view(station,'2026-09-30')['data']['price_tiers'])==10
        assert errors==[]
        browser.close()
