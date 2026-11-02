"""Exercise the historical source deletion UI with the built app and isolated SQL."""
import json
import pytest
from fastapi.testclient import TestClient

playwright = pytest.importorskip('playwright.sync_api')
from petrol_station_app.app import app
from petrol_station_app.station_settings_service import StationSettingsService
from report_preview_browser_audit import chromium_executable
from test_source_deletion_cleanup import isolated, import_order, edit_day, assert_clean, DAY


def test_history_last_source_confirmation_cancel_cleanup_and_reupload(isolated, tmp_path):
    source = import_order(file_hash='repeatable-browser')
    edit_day()
    service = StationSettingsService()
    settings = service.get()
    service.save({**settings, 'active_station': '测试甲'})
    with TestClient(app) as client, playwright.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), headless=True, args=['--no-sandbox'])
        page = browser.new_page(viewport={'width': 1440, 'height': 1000})
        page.set_default_timeout(15000)
        errors, dialogs, dialog_types, deleted, deletion_bodies = [], [], [], [], []
        cancel = [True]
        page.on('pageerror', lambda error: errors.append(str(error)))
        def dialog_handler(dialog):
            dialogs.append(dialog.message)
            dialog_types.append(dialog.type)
            if dialog.type == 'prompt':
                dialog.dismiss()
            elif cancel[0]:
                dialog.dismiss()
            else:
                dialog.accept()
        page.on('dialog', dialog_handler)
        def route_request(route):
            request = route.request
            path = request.url.split('http://127.0.0.1:18987', 1)[-1]
            response = client.request(request.method, path, headers=request.headers, content=request.post_data_buffer)
            if request.method == 'DELETE':
                deleted.append((response.status_code, response.json()))
                deletion_bodies.append(json.loads(request.post_data))
            route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))
        page.route('**/*', route_request)
        page.goto('http://127.0.0.1:18987/#history')
        page.locator(f'[data-history-date="{DAY}"]').click()
        page.locator('[data-history-section="sources"]').click()
        control = page.locator(f'[data-history-delete-source="{source}"]')
        control.click()
        assert '补录、价格、回罐、走字、油罐和报表修改将同时清空' in dialogs[-1]
        assert not deleted
        assert dialog_types == ['confirm']
        playwright.expect(control).to_be_enabled()
        cancel[0] = False
        control.click()
        playwright.expect(page.locator('#toast-root')).to_contain_text('补录、价格、回罐和报表修改已清空')
        playwright.expect(page.get_by_text('还没有历史业务日', exact=True)).to_be_visible()
        assert deleted[0][0] == 200
        assert dialog_types == ['confirm', 'confirm']
        assert set(deletion_bodies[0]) == {'expected_revision'}
        assert deleted[0][1]['cleared_business_dates'] == [DAY]
        assert_clean()
        page.screenshot(path=str(tmp_path / 'history-source-cleared.png'))
        import_order(file_hash='repeatable-browser')
        page.reload()
        playwright.expect(page.locator(f'[data-history-date="{DAY}"]')).to_be_visible()
        page.locator(f'[data-history-date="{DAY}"]').click()
        page.locator('[data-history-section="sources"]').click()
        playwright.expect(page.locator('[data-history-delete-source]')).to_have_count(1)
        assert not errors, errors
        browser.close()
