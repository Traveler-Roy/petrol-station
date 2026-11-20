from datetime import date
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from petrol_station_app import database, paths
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService, OrderConflictError
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.station_settings_service import StationSettingsService
from station_client import StationAwareTestClient
from import_mutations import deletion_args


@pytest.fixture
def source_station(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, 'runtime_dir', lambda: tmp_path / 'runtime')
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 10, 8))))
    database.ensure_runtime_dirs()
    station = '删除保护合成站'
    StationSettingsService().ensure_station(station)
    return station


def seed(station, dates=('2026-10-08',), amount=100, replace=False):
    source = paths.uploads_dir() / ('synthetic-' + uuid4().hex + '.xlsx')
    source.write_bytes(b'synthetic order fixture')
    workbooks = {day: OrderWorkbook(path=str(source), fuel=pd.DataFrame([{
        '订单号': 'synthetic-' + day, '支付时间': day + ' 12:00:00', '油号': '92#',
        '油量(升)': 10, '实付金额': amount, '手机号': '0013800000000', '客户子编号': '0001',
    }]), recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=['油品']) for day in dates}
    file_hash=uuid4().hex;revision=None
    if replace:
        with pytest.raises(OrderConflictError) as conflict:
            OrderImportWorkflowService().record(source.name,file_hash,source,workbooks,station)
        revision=conflict.value.impact['expected_replacement_revision']
    return OrderImportWorkflowService().record(source.name,file_hash,source,workbooks,
        station,replace_conflicts=replace,replacement_reason='核对后修正订单消费' if replace else '',
        expected_replacement_revision=revision)[0]['import_batch_id']


def request_delete(station, batch, body):
    from urllib.parse import quote
    return StationAwareTestClient(app).request('DELETE', '/api/imports/' + batch,
        headers={'X-Station': quote(station, safe='')}, json=body)


def test_delete_requires_current_revision_and_rejects_invalid_metadata(source_station):
    batch = seed(source_station)
    valid = deletion_args(batch, source_station)
    for body in ({}, {'reason': '删除'}, {**valid, 'reason': 'x' * 501},
                 {**valid, 'expected_revision': 0}):
        response = request_delete(source_station, batch, body)
        assert response.status_code == 422
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (batch,)).fetchone()[0] == 1
    assert not any(item['action'] == 'deleted' for item in RevisionService().fact_history(source_station, '2026-10-08'))


@pytest.mark.parametrize('kind', ['order', 'shift_report'])
@pytest.mark.parametrize('reason', [None, '', '   '])
def test_delete_without_user_reason_removes_order_or_shift_source(source_station, kind, reason):
    if kind == 'order':
        batch = seed(source_station)
    else:
        fixture = Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx'
        batch = ShiftReportImportService().record('synthetic-reference.xlsx', uuid4().hex, fixture,
            load_shift_report(fixture), '2026-10-08', source_station)['import_id']
    body = {'expected_revision': deletion_args(batch, source_station, kind)['expected_revision']}
    if reason is not None:
        body['reason'] = reason
    response = request_delete(source_station, batch, body)
    assert response.status_code == 200, response.text
    assert response.json()['cleared_business_dates'] == ['2026-10-08']
    assert request_delete(source_station, batch, body).status_code == 404
    audit = next(item for item in RevisionService().fact_history(source_station, '2026-10-08')
                 if item['action'] == 'deleted')
    assert audit['reason'] == '用户确认删除来源'


def test_delete_stale_order_source_is_rejected_after_controlled_replacement(source_station):
    batch = seed(source_station)
    stale = deletion_args(batch, source_station)
    replacement = seed(source_station, amount=120, replace=True)
    response = request_delete(source_station, batch, stale)
    assert response.status_code == 409
    assert response.json()['detail']['code'] == 'revision_conflict'
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_import_batches WHERE id=?', (batch,)).fetchone()[0] == 1
        assert connection.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (replacement,)).fetchone()[0] == 1


def test_other_station_write_does_not_change_revision_and_delete_audits_full_before(source_station):
    batch = seed(source_station)
    previous = deletion_args(batch, source_station)
    StationSettingsService().ensure_station('其他合成站')
    other = seed('其他合成站', amount=200)
    assert deletion_args(batch, source_station)['expected_revision'] == previous['expected_revision']
    assert request_delete('其他合成站', batch, previous).status_code == 404
    assert request_delete(source_station, batch, previous).status_code == 200
    audit = next(item for item in RevisionService().fact_history(source_station, '2026-10-08') if item['action'] == 'deleted')
    assert audit['reason'] == previous['reason']
    assert audit['data']['before']['source']['id'] == batch
    assert audit['data']['before']['orders'][0]['payload_json'].find('100') >= 0
    assert audit['data']['after'] is None
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (other,)).fetchone()[0] == 1


def test_mixed_locked_dates_reject_entire_source_deletion(source_station, monkeypatch):
    batch = seed(source_station, dates=('2026-09-09', '2026-10-08'))
    # Both dates were writable at import; the older one rolls out overnight.
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 10, 9))))
    response = request_delete(source_station, batch, deletion_args(batch, source_station))
    assert response.status_code == 409
    detail = response.json()['detail']
    assert detail['code'] == 'business_date_read_only'
    assert detail['affected_dates'] == ['2026-09-09', '2026-10-08']
    assert detail['locked_dates'] == ['2026-09-09']
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (batch,)).fetchone()[0] == 2


def test_confirmed_shift_changes_source_revision_before_deletion(source_station):
    fixture = Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx'
    imported = ShiftReportImportService().record('synthetic-reference.xlsx', uuid4().hex, fixture,
        load_shift_report(fixture), '2026-10-08', source_station)
    batch = imported['import_id']
    stale = deletion_args(batch, source_station, 'shift_report')
    ShiftReportImportService().confirm('2026-10-08', '合成确认人', source_station,
        expected_revision=1, reason='核对合成确认流程')
    assert request_delete(source_station, batch, stale).status_code == 409
    fresh = deletion_args(batch, source_station, 'shift_report')
    assert request_delete(source_station, batch, fresh).status_code == 200
    audit = next(item for item in RevisionService().fact_history(source_station, '2026-10-08') if item['action'] == 'deleted')
    assert audit['data']['before']['confirmation_revision'] == 2
    assert audit['data']['before']['day_status'] == 'confirmed'
    assert audit['data']['after'] is None


def test_controlled_replacement_requires_revision_and_rejects_changed_before_value(source_station):
    seed(source_station,amount=100)
    path=paths.uploads_dir()/'replacement-candidate.xlsx';path.write_bytes(b'synthetic candidate')
    workbook=OrderWorkbook(str(path),pd.DataFrame([{'订单号':'synthetic-2026-10-08',
        '支付时间':'2026-10-08 12:00:00','油号':'92#','油量(升)':10,'实付金额':130,
        '手机号':'0013800000000','客户子编号':'0001'}]),pd.DataFrame(),pd.DataFrame(),[])
    service=OrderImportWorkflowService()
    args=('candidate.xlsx','candidate-stable-hash',path,{'2026-10-08':workbook},source_station)
    with pytest.raises(OrderConflictError) as old:
        service.record(*args)
    revision=old.value.impact['expected_replacement_revision']
    with pytest.raises(ValueError,match='修订号'):
        service.record(*args,replace_conflicts=True,replacement_reason='遗漏核对时来源修订')
    seed(source_station,amount=120,replace=True)
    with pytest.raises(OrderConflictError) as stale:
        service.record(*args,replace_conflicts=True,replacement_reason='使用旧核对结果',expected_replacement_revision=revision)
    assert stale.value.impact['revision_conflict'] is True
    assert stale.value.conflicts[0]['differences'][0]['existing']==120
    with database.connect() as connection:
        import json
        assert json.loads(connection.execute('SELECT payload_json FROM order_records r JOIN business_days d '
            'ON d.id=r.business_day_id WHERE d.station_name=?',(source_station,)).fetchone()[0])['实付金额']==120
    fresh=stale.value.impact['expected_replacement_revision']
    saved=service.record(*args,replace_conflicts=True,replacement_reason='重新核对120到130后确认',expected_replacement_revision=fresh)
    assert saved[0]['replaced_orders']==1


def test_shift_reupload_requires_reason_and_current_source_confirmation_revision(source_station):
    from petrol_station_app.shift_report_query_service import ShiftReportQueryService
    fixture=Path(__file__).parent/'fixtures/shift_report_2026-06-25.xlsx'
    service=ShiftReportImportService()
    original=service.record('original.xlsx','original-shift-source',fixture,load_shift_report(fixture),'2026-10-08',source_station)
    observed=ShiftReportQueryService().replacement_for_business_day('2026-10-08',source_station)
    for kwargs in ({},{'replacement_reason':'缺来源修订'},
                   {'expected_replacement_revision':observed['expected_revision']}):
        with pytest.raises(ValueError):
            service.record('new.xlsx','new-shift-source',fixture,load_shift_report(fixture),'2026-10-08',source_station,**kwargs)
    service.confirm('2026-10-08','合成核对',source_station,expected_revision=1,reason='窗口一确认')
    from petrol_station_app.import_mutation_service import ImportRevisionConflictError
    with pytest.raises(ImportRevisionConflictError):
        service.record('new.xlsx','new-shift-source',fixture,load_shift_report(fixture),'2026-10-08',source_station,
            expected_replacement_revision=observed['expected_revision'],replacement_reason='窗口二旧确认结果')
    fresh=ShiftReportQueryService().replacement_for_business_day('2026-10-08',source_station)
    saved=service.record('new.xlsx','new-shift-source',fixture,load_shift_report(fixture),'2026-10-08',source_station,
        expected_replacement_revision=fresh['expected_revision'],replacement_reason='核对新班报后替换')
    assert saved['replaced'] and saved['import_id']!=original['import_id']
    audit=next(row for row in RevisionService().fact_history(source_station,'2026-10-08') if row['action']=='superseded')
    assert audit['reason']=='核对新班报后替换'
    assert audit['data']['before']['file_hash']=='original-shift-source'
    assert audit['data']['after']['file_hash']=='new-shift-source'
