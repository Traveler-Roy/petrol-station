from datetime import date
from urllib.parse import quote
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.business_days import order_workbook_handover_hints, split_order_workbook
from petrol_station_app.database import connect
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.revision_service import RevisionService, RevisionConflictError
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from station_client import provision_station


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2026, 9, 30))))


@pytest.fixture
def station():
    value = '修改保护-' + uuid4().hex
    provision_station(value)
    return value


def workbook(status='已支付', amount=10, day='2026-09-30'):
    return OrderWorkbook('source.xlsx', pd.DataFrame([{
        '订单号': 'original-001', '支付时间': day+' 10:00:00',
        '订单状态': status, '实付金额': amount, '油量(升)': 2,
        '应付金额': amount, '支付方式': '现金', '油号': '92#',
    }]), pd.DataFrame(), pd.DataFrame(), [])


def test_http_saved_supplement_cannot_borrow_reason_or_omit_revision(station):
    client = TestClient(app)
    headers = {'X-Station': quote(station, safe='')}
    url = '/api/business-days/2026-09-30/supplements/non_oil'
    first = client.put(url, headers=headers, json={'data': {'cash_amount': 1}, 'reason': '初始凭证', 'expected_revision': 0})
    assert first.status_code == 200, first.text
    revision = first.json()['supplement']['revision']
    no_reason = client.put(url, headers=headers, json={'data': {'cash_amount': 2}, 'expected_revision': revision})
    assert no_reason.status_code == 400, no_reason.text
    missing_revision = client.put(url, headers=headers, json={'data': {'cash_amount': 2}, 'reason': '本次更正'})
    assert missing_revision.status_code == 409
    assert missing_revision.json()['detail']['code'] == 'revision_conflict'
    no_delete_reason = client.request('DELETE', url, headers=headers, json={'expected_revision': revision})
    assert no_delete_reason.status_code == 400
    stale = client.request('DELETE', url, headers=headers, json={'reason': '删除错录', 'expected_revision': revision-1})
    assert stale.status_code == 409
    saved = client.get('/api/business-days/2026-09-30/supplements', headers=headers).json()['supplements']['non_oil']
    assert saved['data']['cash_amount'] == 1
    assert len(RevisionService().fact_history(station, '2026-09-30')) == 1
    changed = client.put(url, headers=headers, json={'data': {'cash_amount': 2}, 'reason': '本次更正', 'expected_revision': revision})
    assert changed.status_code == 200, changed.text
    assert client.request('DELETE', url, headers=headers, json={'reason': '撤销错录', 'expected_revision': revision+1}).status_code == 200
    history = RevisionService().fact_history(station, '2026-09-30')
    assert history[0]['data']['before']['cash_amount'] == 2
    assert history[0]['data']['after'] is None
    assert history[0]['reason'] == '撤销错录'
    assert history[1]['data']['before']['cash_amount'] == 1
    assert history[1]['data']['after']['cash_amount'] == 2
    assert history[0]['created_at']


def test_shift_edit_requires_reason_revision_and_keeps_before_after(station):
    service = ShiftWorkflowService()
    initial = service.save_draft('2026-09-30', {'cash_actual': 0}, station, 0)
    with pytest.raises(ValueError, match='本次修改原因'):
        service.save_handover('2026-09-30', {'cash_actual': 10}, station, initial['revision'])
    with pytest.raises(RevisionConflictError):
        service.save_draft('2026-09-30', {'reason': '更正泵码', 'cash_actual': 10}, station, None)
    result = service.save_draft('2026-09-30', {'reason': '更正现金', 'cash_actual': 10}, station, initial['revision'])
    assert result['revision'] == initial['revision']+1
    fact = RevisionService().fact_history(station, '2026-09-30')[0]
    assert fact['data']['before']['cash_actual'] == 0
    assert fact['data']['after']['cash_actual'] == 10
    assert fact['source_id']


def test_direct_import_delete_requires_revision_and_audits_deleted_source(station, tmp_path):
    service = OrderImportWorkflowService()
    result = service.record('source.xlsx', uuid4().hex, tmp_path/'source.xlsx', {'2026-09-30': workbook()}, station)[0]
    client = TestClient(app)
    url = '/api/imports/'+result['import_batch_id']
    headers = {'X-Station': quote(station, safe='')}
    assert client.delete(url, headers=headers).status_code == 409
    assert client.request('DELETE', url, headers=headers, json={'reason': '错源'}).status_code == 409
    assert client.request('DELETE', url, headers=headers, json={'reason': '错源', 'expected_revisions': {'2026-09-30': 0}}).status_code == 409
    good = client.request('DELETE', url, headers=headers, json={'reason': '错源', 'expected_revisions': {'2026-09-30': result['revision']}})
    assert good.status_code == 200, good.text
    fact = RevisionService().fact_history(station, '2026-09-30')[0]
    assert fact['reason'] == '错源'
    assert fact['source_id'] == result['import_batch_id']
    assert len(fact['data']['before']) == 1
    assert fact['data']['after'] is None


def test_replacement_is_guarded_and_refund_snapshot_preserves_original(station, tmp_path):
    service = OrderImportWorkflowService()
    first = service.record('source.xlsx', uuid4().hex, tmp_path/'source.xlsx', {'2026-09-30': workbook()}, station)[0]
    with pytest.raises(RevisionConflictError):
        service.record('replacement.xlsx', uuid4().hex, tmp_path/'replacement.xlsx', {'2026-09-30': workbook(amount=20)}, station,
            replace_conflicts=True, replacement_reason='金额更正')
    refund = service.record('refund.xlsx', uuid4().hex, tmp_path/'refund.xlsx', {'2026-09-30': workbook(status='已退款')}, station)[0]
    assert refund['replaced_orders'] == 0
    assert refund['revision'] == first['revision']
    with connect() as connection:
        original = connection.execute('SELECT payload_json FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=?', (station,)).fetchone()[0]
        assert '已支付' in original
        pending = connection.execute('SELECT COUNT(*) FROM pending_refund_evidence WHERE station_name=?', (station,)).fetchone()[0]
        assert pending == 1


def test_handover_window_inclusive_and_does_not_split_workbook():
    source = workbook()
    source.fuel = pd.DataFrame([{'订单号': str(index), '支付时间': '2026-09-30 '+value} for index,value in enumerate(
        ('07:49:59','07:50:00','08:00:00','08:10:00','08:10:01'))])
    hints = order_workbook_handover_hints(source, '08:00')
    assert [hint['order_no'] for hint in hints] == ['1','2','3']
    assert all(hint['needs_manual_confirmation'] for hint in hints)
    split = split_order_workbook(source, '08:00', '2026-09-30')
    assert list(split) == ['2026-09-30']
    assert len(split['2026-09-30'].fuel) == 5
    actual = order_workbook_handover_hints(source, '08:00', ['2026-09-30 08:10:00'])
    assert [hint['order_no'] for hint in actual] == ['2','3','4']
