"""Re-dating requires the exact observed source and checks both dates atomically."""
from datetime import date
from urllib.parse import quote

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app import database
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.revision_service import RevisionService
from station_client import provision_station


@pytest.fixture
def source(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'app'))
    today = [date(2026, 10, 9)]
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: clock[0])))
    clock = today
    station = '归日隔离站'
    provision_station(station)
    workbook = OrderWorkbook('source.xlsx', pd.DataFrame([{'订单号': '合成-001',
        '支付时间': '2026-10-08 10:00:00', '订单状态': '已支付', '实付金额': 10,
        '油量(升)': 1, '油号': '92#'}]), pd.DataFrame(), pd.DataFrame(), [])
    OrderImportWorkflowService().record('source.xlsx', 'synthetic-original', tmp_path / 'source.xlsx',
        {'2026-10-07': workbook}, station)
    return TestClient(app, headers={'X-Station': quote(station, safe='')}), station, clock, workbook, tmp_path


def body(client):
    source = client.get('/api/settings/order-business-days-source').json()
    return {'confirm': True, 'expected_revision': source['expected_revision'], 'reason': '原表核对后更正归日'}


def dates(station):
    with database.connect() as connection:
        return [r[0] for r in connection.execute('SELECT d.business_date FROM order_records r '
            'JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? ORDER BY r.id', (station,))]


def test_redate_missing_and_stale_revision_never_moves_orders(source):
    client, station, clock, workbook, path = source
    assert client.post('/api/settings/rebuild-order-business-days', json={'confirm': True}).status_code == 422
    draft = body(client)
    assert client.post('/api/settings/rebuild-order-business-days', json={**draft, 'reason':'   '}).status_code == 422
    other = OrderWorkbook('other.xlsx', pd.DataFrame([{'订单号':'合成-002',
        '支付时间':'2026-10-08 11:00:00'}]), pd.DataFrame(), pd.DataFrame(), [])
    OrderImportWorkflowService().record('other.xlsx', 'synthetic-other', path / 'other.xlsx', {'2026-10-08':other}, station)
    conflict = client.post('/api/settings/rebuild-order-business-days', json=draft)
    assert conflict.status_code == 409 and conflict.json()['detail']['code'] == 'revision_conflict'
    assert dates(station) == ['2026-10-07', '2026-10-08']
    saved = client.post('/api/settings/rebuild-order-business-days', json=body(client))
    assert saved.status_code == 200 and saved.json()['moved_orders'] == 1
    history = RevisionService().fact_history(station, '2026-10-07')
    event = next(r for r in history if r['object_type'] == 'order_business_date')
    assert event['data']['before']['business_date'] == '2026-10-07'
    assert event['data']['after']['business_date'] == '2026-10-08'
    assert event['reason'] == '原表核对后更正归日'


def test_redate_checks_old_and_new_date_again_at_commit(source):
    client, station, clock, _, _ = source
    draft = body(client)
    clock[0] = date(2026, 11, 6)  # old day 30 days old; target day still allowed
    rejected = client.post('/api/settings/rebuild-order-business-days', json=draft)
    assert rejected.status_code == 409
    assert rejected.json()['detail']['locked_dates'] == ['2026-10-07']
    assert dates(station) == ['2026-10-07']
    assert not any(r['object_type']=='order_business_date' for r in RevisionService().fact_history(station,'2026-10-07'))
