"""Retired workbench has no reachable UI or API; normal reports remain available."""
import pytest
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.station_settings_service import StationSettingsService
from test_financial_fact_service import station
from report_preview_browser_audit import chromium_executable
pw=pytest.importorskip('playwright.sync_api')

def test_direct_discount_navigation(station):
    settings=StationSettingsService();settings.mutate_configuration('activate',station,settings.snapshot()['revision'])
    with TestClient(app) as client,pw.sync_playwright() as p:
        assert client.get('/api/business-days/2026-09-30/sales-workbench').status_code==404
        browser=p.chromium.launch(executable_path=chromium_executable(p),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1440,'height':1000});errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def route(r):
            q=r.request;response=client.request(q.method,q.url.split('http://127.0.0.1:18987',1)[-1],headers=q.headers,content=q.post_data_buffer)
            r.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route);page.goto('http://127.0.0.1:18987/#today');page.wait_for_load_state('networkidle')
        page.locator('[data-workflow-jump="3"]').click()
        pw.expect(page.locator('#workflow-current-task h2')).to_have_text('订单价档')
        assert page.get_by_role('button',name='进入销售明细整理',exact=True).count()==0
        page.get_by_role('button',name='继续回罐核对',exact=True).click()
        pw.expect(page.locator('[data-workflow-jump="4"]')).to_have_attribute('aria-current','step')
        page.locator('#global-nav-toggle').click()
        assert page.locator('[data-target-view="sales-workbench"]').count()==0
        page.locator('#global-nav-drawer [data-target-view="report-preview"]').click()
        page.wait_for_load_state('networkidle')
        assert page.get_by_role('button',name='销售明细整理',exact=True).count()==0
        assert not errors
        browser.close()
