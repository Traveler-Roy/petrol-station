"""Import historical orders through the shipped browser UI."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from report_preview_browser_audit import chromium_executable
from test_smart_import import _order_bytes

pw_api = pytest.importorskip('playwright.sync_api')


def test_older_orders_import_in_one_batch_without_unlock(tmp_path, monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 11, 19))))
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path))
    day = '2026-06-25'
    with TestClient(app) as client, pw_api.sync_playwright() as pw:
        class Handler(BaseHTTPRequestHandler):
            def proxy(self):
                body = self.rfile.read(int(self.headers.get('Content-Length', '0')))
                response = client.request(self.command, self.path, headers=dict(self.headers), content=body)
                self.send_response(response.status_code)
                for key, value in response.headers.items():
                    if key.lower() not in ('content-length', 'content-encoding', 'transfer-encoding'):
                        self.send_header(key, value)
                self.end_headers()
                self.wfile.write(response.content)

            do_GET = do_POST = proxy

        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            thread = Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                browser = pw.chromium.launch(executable_path=chromium_executable(pw), args=['--no-sandbox'])
                page = browser.new_page()
                errors = []
                page.on('pageerror', lambda error: errors.append(str(error)))
                page.goto(f'http://127.0.0.1:{server.server_port}/')
                pw_api.expect(page.locator('#app-version')).to_contain_text('3.')
                page.locator('#smart-import-order-files').set_input_files([
                    {'name': d + '.xlsx', 'mimeType': 'application/octet-stream', 'buffer': _order_bytes(d)}
                    for d in (day, '2026-06-26')])
                with page.expect_response(lambda response: response.url.endswith('/api/smart-import/commit')) as result:
                    page.locator('#smart-import-confirm').click()
                assert result.value.status == 200, result.value.text()
                assert sorted(result.value.json()['order_business_dates']) == [day, '2026-06-26']
                pw_api.expect(page.locator('#smart-import-dialog')).to_be_hidden(timeout=30000)
                assert not errors
                browser.close()
            finally:
                server.shutdown()
                thread.join(timeout=5)
