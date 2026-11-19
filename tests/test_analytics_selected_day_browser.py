"""Real shell dropdown, view navigation and APIs with two synthetic dates."""
from datetime import date
import json
from pathlib import Path
import subprocess
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

playwright=pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data
from test_analytics_v2_api import workbook, activate
from report_preview_browser_audit import chromium_executable


def test_dashboard_follows_real_business_day_dropdown_on_entry_and_while_visible(station,tmp_path,monkeypatch):
    for day,amount in [('2026-06-25',100),('2026-10-18',9000)]:
        monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None,day=day:setattr(self,'today',today or (lambda:date.fromisoformat(day))))
        OrderImportWorkflowService().record(day+'.xlsx',uuid4().hex,tmp_path/(day+'.xlsx'),{day:workbook(day,[{'customer_id':day,'amount':amount}])},station)
        facts=data();facts['settlements'][0]['fuel_sales']=str(amount-20)
        FinancialFactService().save(station,day,facts,0,'看板切日测试')
    activate(station)
    root=Path(__file__).resolve().parents[1];entry=tmp_path/'entry.js';bundle=tmp_path/'bundle.js'
    entry.write_text(f'''
import {{startApplication}} from {json.dumps(str(root/'frontend/component-host.js'))};
import {json.dumps(str(root/'frontend/application.js'))};
import {{PetrolAppBridge}} from {json.dumps(str(root/'frontend/app-context.js'))};
import {{shellState}} from {json.dumps(str(root/'frontend/controllers/shell.js'))};
import {{analysisState}} from {json.dumps(str(root/'frontend/analysis-state.js'))};
window.testApp={{bridge:PetrolAppBridge,shellState,analysisState}};
startApplication();
''')
    subprocess.run([str(root/'node_modules/.bin/esbuild'),str(entry),'--bundle','--format=iife','--loader:.html=text',
        '--alias:vue=vue/dist/vue.esm-bundler.js','--define:__VUE_OPTIONS_API__=true','--define:__VUE_PROD_DEVTOOLS__=false',
        '--define:__VUE_PROD_HYDRATION_MISMATCH_DETAILS__=false',f'--outfile={bundle}'],cwd=root,check=True,capture_output=True)
    static = root / 'src/petrol_station_app/static'
    html = (static / 'index.html').read_text(encoding='utf-8')
    client=TestClient(app)
    with playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});page.set_default_timeout(15000)
        errors=[];requests=[]
        page.on('pageerror',lambda error:errors.append(str(error)))
        def route_request(route):
            request=route.request;path=request.url.split('http://127.0.0.1:18987',1)[-1]
            if path=='/':return route.fulfill(body=html,content_type='text/html')
            if path.split('?', 1)[0]=='/app.js':return route.fulfill(body=bundle.read_text(),content_type='text/javascript')
            if path.startswith('/api/analytics/overview'):requests.append(path)
            response=client.request(request.method,path,headers=request.headers,content=request.post_data_buffer)
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request);page.goto('http://127.0.0.1:18987/')
        page.wait_for_function("window.testApp?.shellState.activeBusinessDate==='2026-10-18' && typeof window.testApp.bridge.selectBusinessDate==='function'")
        expect=playwright.expect
        selector=page.locator('#business-day-select')
        # Select June on today's workspace, then enter the dashboard.
        selector.select_option('2026-06-25')
        page.wait_for_function("window.testApp.shellState.activeBusinessDate==='2026-06-25'")
        page.evaluate("window.testApp.bridge.showView('analytics')")
        heading=page.locator('#analytics-current-day-title')
        expect(heading).to_contain_text('2026-06-25')
        assert requests[-1].endswith('business_date=2026-06-25')
        assert page.evaluate('window.testApp.analysisState.analyticsOverviewPayload.current_day_summary.fuel_paid_amount')=='100.00'
        # The same dropdown must refresh an already visible dashboard.
        selector.select_option('2026-10-18');expect(heading).to_contain_text('2026-10-18')
        assert page.evaluate('window.testApp.analysisState.analyticsOverviewPayload.current_day_summary.fuel_paid_amount')=='9000.00'
        selector.select_option('2026-06-25');expect(heading).to_contain_text('2026-06-25')
        assert page.evaluate('window.testApp.analysisState.analyticsOverviewPayload.data_quality.cutoff')=='2026-06-25'
        page.get_by_role('tab',name='趋势总览',exact=True).click()
        trends = page.get_by_role('region', name='经营趋势')
        compare = page.get_by_role('region', name='区间对比')
        expect(page.locator('#analytics-trends-panel h2')).to_have_text(['经营趋势', '区间对比'])
        expect(trends).to_contain_text('2026-05-27 至 2026-06-25')
        expect(trends).to_contain_text('其余 29 天无记录')
        expect(compare).to_contain_text('上期无可比数据')
        page.screenshot(path=str(tmp_path/'selected-june-dashboard.png'),full_page=True)
        trends.get_by_role('button', name='订单', exact=True).click()
        expect(trends.get_by_role('list')).to_contain_text('1 笔')
        trends.get_by_role('button', name='近12个月').click()
        expect(trends.get_by_role('heading', name='按月查看')).to_be_visible()
        trends.get_by_role('button', name='近7个业务日').click()
        expect(trends.get_by_role('heading', name='按日查看')).to_be_visible()
        selector.select_option('2026-10-18')
        expect(trends.get_by_role('list')).to_contain_text('2026-10-18')
        compare.get_by_role('button', name='对比设置').click()
        for label, day in [('本期开始', '2026-10-18'), ('本期结束', '2026-10-18'),
                           ('对比期开始', '2026-06-25'), ('对比期结束', '2026-06-25')]:
            compare.get_by_label(label, exact=True).fill(day)
        compare.get_by_role('button', name='应用对比').click()
        expect(compare.get_by_role('row', name='油品订单（笔） 1 1 0 0.0%')).to_be_visible()
        compare.get_by_label('对比方式').select_option('year')
        expect(compare).to_contain_text('上期无可比数据')
        selector.select_option('2026-06-25')
        expect(trends.locator('header p')).to_contain_text('2026-06-25 至 2026-06-25')
        # Return from another view without changing date; selection stays authoritative.
        page.evaluate("window.testApp.bridge.showView('history')")
        page.evaluate("window.testApp.bridge.showView('analytics')")
        page.get_by_role('tab',name='今日数据',exact=True).click();expect(heading).to_contain_text('2026-06-25')
        assert not errors,errors
        browser.close()
    client.close()
