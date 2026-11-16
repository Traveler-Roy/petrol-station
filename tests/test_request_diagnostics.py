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
