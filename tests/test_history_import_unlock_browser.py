"""Exercise the confirmation over a live import preview in the shipped UI."""
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from report_preview_browser_audit import chromium_executable
from test_smart_import import _order_bytes

pw_api = pytest.importorskip('playwright.sync_api')


def test_cancel_then_continue_same_order_preview(tmp_path, monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 11, 19))))
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path))
    day = '2026-06-25'
    origin = 'http://127.0.0.1:18987'
    with TestClient(app) as client, pw_api.sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=chromium_executable(pw), args=['--no-sandbox'])
        page = browser.new_page()
        errors, commits = [], []
        page.on('pageerror', lambda error: errors.append(str(error)))

        def route_request(route):
            req = route.request
            path = req.url.removeprefix(origin)
            response = client.request(req.method, path, headers=req.headers, content=req.post_data_buffer)
            if path == '/api/smart-import/commit':
                commits.append((req.post_data_json, response.status_code))
            route.fulfill(status=response.status_code, body=response.content, headers=dict(response.headers))

        page.route('**/*', route_request)
        page.goto(origin)
        pw_api.expect(page.locator('#app-version')).to_contain_text('3.')
        page.locator('#smart-import-order-files').set_input_files([
            {'name': d + '.xlsx', 'mimeType': 'application/octet-stream', 'buffer': _order_bytes(d)}
            for d in (day, '2026-06-26')])
        confirm = page.locator('#smart-import-confirm')
        confirm.click()
        dialog = page.locator('dialog[open]')
        pw_api.expect(dialog).to_contain_text(day)
        dialog.get_by_role('button', name='取消').click()
        pw_api.expect(page.locator('#smart-import-status')).to_contain_text('文件选择已保留')
        assert client.get('/api/system/history-protection').json()['enabled']
        confirm.click()
        dialog.get_by_role('button', name='关闭保护并继续').click()
        pw_api.expect(page.locator('#smart-import-dialog')).to_be_hidden(timeout=30000)
        assert [code for _, code in commits] == [409, 409, 200]
        assert commits[0][0] == commits[1][0] == commits[2][0]
        assert not client.get('/api/system/history-protection').json()['enabled']
        assert not errors
        browser.close()
