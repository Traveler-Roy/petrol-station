from datetime import date
from pathlib import Path
from urllib.parse import quote
import shutil

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, paths
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy, BusinessDateLockedError
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.revision_service import RevisionService
from station_client import provision_station
from import_mutations import deletion_args
from test_smart_import import _order_bytes
from test_financial_fact_service import data

DAYS = ['2026-06-25', '2026-07-28']


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'isolated'))
    clock = [date(2026, 10, 9)]
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: clock[0])))
    for station in ['隔离甲', '隔离乙']:
        provision_station(station)
    yield TestClient(app), clock


def headers(station='隔离甲'):
    return {'X-Station': quote(station, safe='')}


@pytest.mark.parametrize('day', DAYS)
def test_direct_correction_of_old_orders_and_shift(isolated, day):
    client, clock = isolated
    shift = Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx'
    def seed(station):
        order_path = paths.uploads_dir() / (station + day + '-orders.xlsx')
        order_path.write_bytes(_order_bytes(day))
        batch = OrderImportWorkflowService().record(order_path.name, station + day, order_path,
            {day: load_order_workbook(order_path)}, station)[0]['import_batch_id']
        shift_path = paths.uploads_dir() / (station + day + '-shift.xlsx')
        shutil.copy2(shift, shift_path)
        shift_id = ShiftReportImportService().record(shift_path.name, station + day + '-shift',
            shift_path, load_shift_report(shift_path), day, station)['import_id']
        return batch, shift_id

    batch, shift_id = seed('隔离甲')
    other, _ = seed('隔离乙')
    permission_url = f'/api/business-days/{day}/mutation-permissions'
    args = deletion_args(batch, '隔离甲')
    for station in ['隔离甲', '隔离乙']:
        assert client.get(permission_url, headers=headers(station)).json()['can_modify']
    with pytest.raises(BusinessDateLockedError):
        BusinessDatePolicy().validate(['2026-10-10'])
    future = client.put('/api/business-days/2026-10-10/financial-facts', headers=headers(),
        json={'data': data(), 'reason': '未来日期仍不可写', 'expected_revision': 0})
    assert future.status_code == 409 and 'future_business_date' in future.text
    assert client.request('DELETE', '/api/imports/' + batch, headers=headers(),
        json={'expected_revision': args['expected_revision']}).status_code == 200
    shift_args = deletion_args(shift_id, '隔离甲', 'shift_report')
    assert client.request('DELETE', '/api/imports/' + shift_id, headers=headers(), json=shift_args).status_code == 200
    # Reupload the corrected order through the real HTTP import workflow.
    preview = client.post('/api/smart-import/preview', headers=headers(),
        files={'files': ('corrected.xlsx', _order_bytes(day, paid_amount=9), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')})
    assert preview.status_code == 200, preview.text
    item = preview.json()['files'][0]
    uploaded = client.post('/api/smart-import/commit', headers=headers(), json={
        'preview_id': preview.json()['preview_id'], 'selections': [{'file_id': item['id'], 'order_business_date': day}],
        'confirm_date_mismatch': True, 'confirm_expected_date_mismatch': True})
    assert uploaded.status_code == 200, uploaded.text
    shift_path = paths.uploads_dir() / ('corrected-' + day + '.xlsx')
    shutil.copy2(Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx', shift_path)
    ShiftReportImportService().record(shift_path.name, day + '-corrected', shift_path, load_shift_report(shift_path), day, '隔离甲')
    detail = client.get('/api/business-days/' + day + '?include_analytics=false', headers=headers()).json()
    confirm = client.post(f'/api/business-days/{day}/confirm-shift-report', headers=headers(), json={
        'confirmed_by': '隔离复核', 'reason': '纠错后重新核对', 'expected_revision': detail['shift_report']['confirmation_revision']})
    assert confirm.status_code == 200, confirm.text
    service = FinancialFactService()
    channel = next(row for row in service.channels('隔离甲')['channels'] if row['label'] == '现金')
    facts = data(); facts['settlements'] = [{**facts['settlements'][0], 'channel_id': channel['channel_id'], 'fuel_sales': '100'}]
    url = f'/api/business-days/{day}/financial-facts'
    revision = client.get(url, headers=headers()).json()['revision']
    first = client.put(url, headers=headers(), json={'data': facts, 'reason': '合成财务核对', 'expected_revision': revision})
    assert first.status_code == 200, first.text
    facts['settlements'][0]['fuel_sales'] = '90'; facts['discount_amount'] = '10'
    assert client.put(url, headers=headers(), json={'data': facts, 'reason': ' ', 'expected_revision': first.json()['revision']}).status_code == 422
    saved = client.put(url, headers=headers(), json={'data': facts, 'reason': '合成修订90与优惠10', 'expected_revision': first.json()['revision']})
    assert saved.status_code == 200, saved.text
    assert client.get(url, headers=headers()).json()['data'] == saved.json()['data']
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (other,)).fetchone()[0] == 2
    audits = RevisionService().fact_history('隔离甲', day)
    assert any(a['action'] == 'deleted' and a['reason'] for a in audits)
def test_financial_snapshot_uses_same_policy_connection(isolated, monkeypatch):
    # Analytics borrows a read snapshot while other requests may be committing.
    # Opening a second reader here can deadlock it against a pending writer.
    with database.connect() as connection:
        database.begin_read(connection)
        def unexpected_connection():
            raise AssertionError('permission lookup must reuse the existing snapshot')
        monkeypatch.setattr(database, 'connect', unexpected_connection)
        result = FinancialFactService(lambda: database.borrow_transaction(connection)).view('隔离甲', DAYS[0])
        assert result['mutation_permissions']['can_modify']

def test_batch_orders_first_then_shift_and_restart(isolated):
    client, _ = isolated
    day = DAYS[0]
    def preview(files):
        response = client.post('/api/smart-import/preview', headers=headers(), files=files)
        assert response.status_code == 200, response.text
        result = response.json()
        assert 'historical_initial_dates' not in result
        return {'preview_id': result['preview_id'], 'selections': [
            {'file_id': item['id']} for item in result['files']]}

    def commit(payload):
        return client.post('/api/smart-import/commit', headers=headers(), json=payload)

    orders = preview([('files', (d + '.xlsx', _order_bytes(d))) for d in DAYS])
    result = commit(orders)
    assert result.status_code == 200, result.text
    assert sorted(result.json()['order_business_dates']) == DAYS
    assert client.get('/api/startup').json()['state'] == 'ready'
    shift = Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx'
    shifted = commit(preview([('files', (shift.name, shift.read_bytes()))]))
    assert shifted.status_code == 200, shifted.text
    assert shifted.json()['imported_count'] == 1
    assert FinancialFactService().view('隔离甲', day)['data'] is None
    with TestClient(app) as restarted:
        assert restarted.get(f'/api/business-days/{day}/mutation-permissions', headers=headers()).json()['can_modify']
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records').fetchone()[0] == 4
