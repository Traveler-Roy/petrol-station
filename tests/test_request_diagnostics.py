import json
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from petrol_station_app import request_diagnostics as diagnostics


def test_request_trace_records_rejection_success_and_sanitizes(tmp_path, monkeypatch):
    monkeypatch.setattr(diagnostics, 'runtime_dir', lambda:tmp_path)
    app=FastAPI();app.middleware('http')(diagnostics.trace_request)
    @app.post('/api/example/{secret}')
    def command(secret:str):
        if secret=='reject':raise HTTPException(409, 'sensitive reason')
        return {'saved':True}
    client=TestClient(app)
    key='diagnostic-123456789'
    assert client.post('/api/example/private-phone',headers={'X-Diagnostic-ID':key},json={'phone':'secret'}).headers['x-diagnostic-id']==key
    assert client.post('/api/example/reject').status_code==409
    records=[json.loads(line) for line in (tmp_path/'request-diagnostics.jsonl').read_text().splitlines()]
    assert [r['status'] for r in records]==[200,409]
    assert records[0]['route']=='/api/example/{secret}'
    assert records[0]['request_id']==key
    assert 'private-phone' not in json.dumps(records) and 'sensitive reason' not in json.dumps(records)
    assert records[0]['version'] and records[0]['build_id']


def test_diagnostic_disk_failure_does_not_break_success(monkeypatch):
    def broken():raise OSError('disk unavailable')
    monkeypatch.setattr(diagnostics,'runtime_dir',broken)
    app=FastAPI();app.middleware('http')(diagnostics.trace_request)
    @app.get('/api/test')
    def success():return {'saved':True}
    assert TestClient(app).get('/api/test').json()=={'saved':True}


def test_preview_records_stage_times_on_parse_cache_hit_and_rejection(tmp_path, monkeypatch):
    from petrol_station_app.app import app
    from petrol_station_app.parser import clear_order_workbook_parse_cache
    from test_smart_import import _order_bytes

    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(diagnostics, 'runtime_dir', lambda: tmp_path)
    clear_order_workbook_parse_cache()
    url = '/api/smart-import/preview'
    workbook = _order_bytes()
    upload = {'files': ('sensitive-order-name.xlsx', workbook)}
    with TestClient(app) as client:
        fresh = client.post(url, files=upload)
        cached = client.post(url, files=upload)
        rejected = client.post(url, files=upload, data={'expected_business_date': 'invalid'})
        unrelated = client.get('/api/health')
    assert [r.status_code for r in (fresh, cached, rejected)] == [200, 200, 422]
    assert fresh.json()['files'][0]['kind'] == 'order'
    log = (tmp_path / 'request-diagnostics.jsonl').read_text()
    assert 'sensitive-order-name' not in log
    records = {r['request_id']: r for r in map(json.loads, log.splitlines())}
    def record(response):
        return records[response.headers['X-Diagnostic-ID']]
    stages = record(fresh)['preview_stage_ms']
    assert set(stages) == {'before_handler', 'prepare', 'file_staging', 'preview_cleanup',
                           'duplicate_check', 'excel_parse', 'business_date', 'other'}
    assert all(value >= 0 for value in stages.values())
    assert abs(sum(stages.values()) - record(fresh)['elapsed_ms']) < 1
    assert 'excel_parse' not in record(cached)['preview_stage_ms']
    assert set(record(rejected)['preview_stage_ms']) == {'before_handler', 'prepare', 'other'}
    assert 'preview_stage_ms' not in record(unrelated)


def test_confirm_import_logs_commit_cleanup_and_response_separately(tmp_path, monkeypatch):
    from threading import Event
    from petrol_station_app import smart_import
    from petrol_station_app.app import app
    from petrol_station_app import smart_import_workflow_service as workflow
    from station_client import provision_station
    from test_smart_import import _order_bytes

    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'home'))
    monkeypatch.setattr(diagnostics, 'runtime_dir', lambda: tmp_path)
    monkeypatch.setattr(workflow.AnalyticsQueryService, 'warm_v2', lambda *args: None)
    remove = smart_import._delete_consumed_preview
    release, started, finished = Event(), Event(), Event()

    def slow_cleanup(root):
        started.set()
        try:
            release.wait(10)
            remove(root)
        finally:
            finished.set()

    monkeypatch.setattr(smart_import, '_delete_consumed_preview', slow_cleanup)
    station = 'timing-test'
    provision_station(station)
    with TestClient(app, headers={'X-Station': station}) as client:
        preview = client.post('/api/smart-import/preview', data={'station': station}, files={
            'files': ('private-order.xlsx', _order_bytes('2026-07-23'))})
        item, = preview.json()['files']
        request = {'preview_id': preview.json()['preview_id'], 'selections': [{'file_id': item['id'], 'selected': True}]}
        saved = client.post('/api/smart-import/commit', json=request)
        assert saved.status_code == 200, saved.text
        try:
            assert started.wait(5) and not finished.is_set()
            replayed = client.post('/api/smart-import/commit', json=request)
            assert not finished.is_set()
        finally:
            release.set()
            assert finished.wait(5)
        invalid = client.post('/api/smart-import/commit', json={})
    assert saved.status_code == 200 and saved.json()['imported_count'] == 1
    assert replayed.status_code == 200 and replayed.json() == saved.json()
    assert invalid.status_code == 422
    raw = (tmp_path / 'request-diagnostics.jsonl').read_text()
    assert 'private-order' not in raw and request['preview_id'] not in raw
    records = {r['request_id']: r for r in map(json.loads, raw.splitlines())}
    assert 'commit_stage_ms' not in records[preview.headers['x-diagnostic-id']]
    success, replay, rejected = [records[r.headers['x-diagnostic-id']] for r in (saved, replayed, invalid)]
    stages = success['commit_stage_ms']
    assert {'before_handler', 'db_connect', 'db_begin', 'import_items', 'db_commit', 'db_close',
            'analytics_warm_start', 'preview_retire', 'preview_cleanup_enqueue', 'response_preparation', 'other'} <= stages.keys()
    assert 'db_commit' in replay['commit_stage_ms'] and 'import_items' not in replay['commit_stage_ms']
    assert 'preview_cleanup_enqueue' not in replay['commit_stage_ms']
    assert set(rejected['commit_stage_ms']) == {'before_handler', 'other'}
    for record in (success, replay, rejected):
        assert abs(sum(record['commit_stage_ms'].values()) - record['elapsed_ms']) < 1
