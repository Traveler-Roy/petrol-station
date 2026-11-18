"""The complete frontend renders the running server's identity, including upgrades."""
from fastapi.testclient import TestClient
import pytest

playwright=pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.release_version import read_release_version
from test_financial_fact_service import station
from report_preview_browser_audit import chromium_executable


def test_navigation_and_help_show_server_version_without_a_hardcoded_fallback(station):
    meta=read_release_version();override=None
    with TestClient(app) as client,playwright.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page();page.set_default_timeout(15000)
        errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
        def route_request(route):
            request=route.request;url=request.url.split('http://127.0.0.1:18987',1)[-1]
            if url=='/api/health' and override is not None:
                return route.fulfill(json=override)
            response=client.request(request.method,url,headers=request.headers,content=request.post_data_buffer)
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        page.goto('http://127.0.0.1:18987/#help')
        playwright.expect(page.locator('#app-version')).to_have_text('v'+meta['version'])
        page.locator('.station-card').hover()
        playwright.expect(page.locator('#app-version')).to_be_visible()
        playwright.expect(page.locator('#help-app-version')).to_have_text(meta['version'])
        assert page.locator('#help-build-id').inner_text()
        help_page=page.locator('.help-page-content')
        playwright.expect(help_page.locator('.help-workflow li')).to_have_count(3)
        assert 'Win7' not in help_page.inner_text() and 'Windows 7' not in help_page.inner_text()
        assert '销售明细整理' not in help_page.inner_text()
        playwright.expect(help_page.get_by_role('heading',name='按来源订单合并',exact=True)).to_be_visible()
        # The same JS bundle must render a newer server after a program update.
        override={'version':'3.2.0-beta.2','build_id':'future-test-build','status':'local-running'}
        page.reload()
        playwright.expect(page.locator('#app-version')).to_have_text('v3.2.0-beta.2')
        playwright.expect(page.locator('#help-app-version')).to_have_text('3.2.0-beta.2')
        playwright.expect(page.locator('#help-build-id')).to_have_text('future-test-build')
        override={'build_id':'legacy-test-build','status':'local-running'}
        page.reload()
        playwright.expect(page.locator('#app-version')).to_have_text('未提供版本号')
        playwright.expect(page.locator('#help-app-version')).to_have_text('未提供版本号')
        assert errors==[]
        browser.close()
