"""The shipped bundle must finish startup decisions before opening business UI."""
import sqlite3

import pytest
from fastapi.testclient import TestClient
from petrol_station_app import database, paths
from petrol_station_app.app import app
from report_preview_browser_audit import chromium_executable

pw_api = pytest.importorskip('playwright.sync_api')


def test_old_dataset_opens_without_prompt_and_reuses_home(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    database.ensure_runtime_dirs()
    original = paths.database_path()
    with sqlite3.connect(original) as conn: conn.execute('PRAGMA application_id=0')
    before = original.read_bytes()
    with TestClient(app,base_url='http://127.0.0.1:18987') as client, pw_api.sync_playwright() as pw:
        browser=pw.chromium.launch(executable_path=chromium_executable(pw),headless=True,args=['--no-sandbox'])
        page=browser.new_page(viewport={'width':1280,'height':800})
        requests=[];errors=[]
        page.on('pageerror',lambda e:errors.append(str(e)))
        def route_request(route):
            req=route.request;path=req.url.split('http://127.0.0.1:18987',1)[-1]
            requests.append(path)
            response=client.request(req.method,path,headers=req.headers,content=req.post_data_buffer)
            route.fulfill(status=response.status_code,body=response.content,headers=dict(response.headers))
        page.route('**/*',route_request)
        page.goto('http://127.0.0.1:18987/#help')
        pw_api.expect(page.locator('#app-version')).to_contain_text('3.2.')
        assert original.read_bytes()==before
        selected=paths.database_path()
        page.reload()
        pw_api.expect(page.locator('#app-version')).to_contain_text('3.2.')
        assert page.locator('.data-startup').count()==0
        assert selected != original
        assert '/api/startup' not in requests
        assert paths.database_path()==selected
        assert errors==[]
        browser.close()
