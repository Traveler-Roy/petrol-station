"""Saved manual facts cannot be changed by bypassing the browser's CAS/reason UI."""
from datetime import date
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.revision_service import RevisionService
from station_client import provision_station


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'app'))
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 10, 9))))
    provision_station('补录保护隔离站')
    return TestClient(app, headers={'X-Station':quote('补录保护隔离站', safe='')})


URL = '/api/business-days/2026-10-08/supplements/non_oil'


def save(client, amount, revision, reason):
    return client.put(URL, json={'data':{'cash_amount':amount},'expected_revision':revision,'reason':reason})


def test_saved_supplement_requires_reason_and_revision_without_mutating(client):
    assert save(client, 10, 0, '核对合成小票').status_code == 200
    for body in [
        {'data':{'cash_amount':99},'reason':'无修订号绕过'},
        {'data':{'cash_amount':99},'expected_revision':1},
        {'data':{'cash_amount':99},'expected_revision':True,'reason':'错误修订类型'},
    ]:
        assert client.put(URL, json=body).status_code in (400, 422)
    record = client.get('/api/business-days/2026-10-08/supplements').json()['supplements']['non_oil']
    assert record['revision'] == 1 and record['data']['cash_amount'] == 10
    assert len(RevisionService().fact_history('补录保护隔离站','2026-10-08')) == 1


def test_stale_delete_keeps_latest_and_success_records_full_before_after(client):
    assert save(client, 10, 0, '初录小票').status_code == 200
    assert save(client, 20, 1, '更正小票金额').status_code == 200
    assert client.request('DELETE', URL).status_code == 422
    stale = client.request('DELETE', URL, json={'expected_revision':1,'reason':'旧窗口撤销'})
    assert stale.status_code == 409 and stale.json()['detail']['current_revision'] == 2
    assert client.request('DELETE', URL, json={'expected_revision':2,'reason':'   '}).status_code == 400
    deleted = client.request('DELETE', URL, json={'expected_revision':2,'reason':'核对后撤销错误小票'})
    assert deleted.status_code == 200
    history = RevisionService().fact_history('补录保护隔离站','2026-10-08')
    assert history[0]['data']['before']['data']['cash_amount'] == 20
    assert history[0]['data']['after'] is None
    assert history[0]['reason'] == '核对后撤销错误小票'
    assert history[1]['data']['before']['data']['cash_amount'] == 10
    assert history[1]['data']['after']['data']['cash_amount'] == 20
    # Deletion does not turn the date back into a virgin fact: missing or old
    # revisions cannot resurrect the original record.
    assert client.put(URL, json={'data':{'cash_amount':30},'reason':'缺修订号重建'}).status_code == 400
    assert save(client, 30, 1, '旧窗口重建').status_code == 409
    query = client.get('/api/business-days/2026-10-08/supplements').json()
    assert query['supplements'] == {} and query['supplement_revisions']['non_oil'] == 3
    assert save(client, 30, query['supplement_revisions']['non_oil'], '重新核对后补录').status_code == 200


def test_supplement_lock_is_enforced_before_cas_and_never_recreates_history(client):
    old = '/api/business-days/2026-10-10/supplements/non_oil'
    response = client.put(old, json={'data':{'cash_amount':0,'manual_confirmed':True},'expected_revision':0,'reason':'直接接口绕过日期'})
    assert response.status_code == 409
    assert response.json()['detail']['code'] == 'business_date_read_only'
    assert client.get('/api/business-days/2026-10-10/supplements').json()['supplements'] == {}
