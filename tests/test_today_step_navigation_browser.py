"""Three-step preparation, guarded return input and report-preview handoff."""
from fastapi.testclient import TestClient
import pytest
playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.station_settings_service import StationSettingsService
from test_financial_fact_service import station, data
from report_preview_browser_audit import chromium_executable


def test_three_steps_save_returns_and_enter_preview(station, tmp_path):
    service = StationSettingsService()
    service.mutate_configuration('activate', station, service.snapshot()['revision'])
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成导航核验')
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 1500, 'height': 1000})
        page.set_default_timeout(15000)
        errors, writes = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))
        def route_request(route):
            request = route.request
            path = request.url.split('http://127.0.0.1:18987', 1)[-1]
            response = client.request(request.method, path, headers=request.headers, content=request.post_data_buffer)
            if request.method == 'PUT': writes.append((path, response.status_code))
            route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))
        page.route('**/*', route_request)
        page.goto('http://127.0.0.1:18987/#today')
        bar = page.locator('#workflow-steps')
        playwright.expect(bar.locator('button')).to_have_count(3)
        third = bar.locator('[data-workflow-jump="3"]')
        playwright.expect(third).to_be_disabled()
        page.once('dialog', lambda dialog: dialog.accept())
        page.get_by_role('button', name='暂不上传班报', exact=True).click()
        field = page.get_by_label('92#回罐升数', exact=True)
        playwright.expect(field).to_have_value('0')
        playwright.expect(third).to_have_attribute('aria-current', 'step')
        playwright.expect(page.locator('#today-header')).not_to_be_visible()
        field.fill('59.92')
        page.once('dialog', lambda dialog: dialog.dismiss())
        bar.locator('[data-workflow-jump="1"]').click()
        playwright.expect(third).to_have_attribute('aria-current', 'step')
        playwright.expect(field).to_have_value('59.92')
        assert writes == []
        field.fill('')
        page.get_by_role('button', name='保存回罐并更新价档', exact=True).click()
        playwright.expect(page.get_by_role('heading', name='数据准备完成', exact=True)).to_be_visible()
        playwright.expect(page.locator('.home-progress-ring')).to_have_attribute('aria-valuenow', '3')
        assert any(path.endswith('/daily-returns') and status == 200 for path, status in writes)
        third.click()
        playwright.expect(field).to_have_value('0')
        page.get_by_role('button', name='返回数据准备完成', exact=True).click()
        page.get_by_role('button', name='进入报表预览', exact=True).click()
        playwright.expect(page.locator('#topbar-page-title')).to_have_text('报表预览')
        page.locator('#report-preview-app .report-paper').first.wait_for()
        page.screenshot(path=str(tmp_path/'three-step-preview.png'), full_page=True)
        assert errors == [], errors
        browser.close()
