"""Delete/edit/reimport regressions use synthetic data in an isolated database."""
from datetime import date
import sqlite3
from types import SimpleNamespace
from uuid import uuid4

import pandas as pd
import pytest

from petrol_station_app import database, paths
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.daily_price_service import DailyPriceService
from petrol_station_app.daily_return_service import DailyReturnService
from petrol_station_app.financial_fact_repository import FinancialFactRepository
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.history_protection_service import HistoryProtectionService
from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService, ManualSupplementWriteService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.revision_service import RevisionConflictError, RevisionService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService
from import_mutations import deletion_args
from station_client import StationAwareTestClient
from urllib.parse import quote


DAY = '2026-10-08'


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'isolated'))
    clock = [date(2026, 10, 8)]
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None:
                        setattr(self, 'today', today or (lambda: clock[0])))
    StationSettingsService().ensure_station('测试甲')
    StationSettingsService().ensure_station('测试乙')
    return clock


def import_order(station='测试甲', days=(DAY,), number='synthetic', file_hash=None):
    source = paths.uploads_dir() / (number + '.xlsx')
    source.write_bytes(b'synthetic test source')
    workbooks = {day: OrderWorkbook(str(source), pd.DataFrame([{
        '订单号': number, '支付时间': day + ' 12:00:00', '油号': '92#',
        '订单状态': '已支付', '油量(升)': 10, '实付金额': 100, '支付方式': '现金',
    }]), pd.DataFrame(), pd.DataFrame(), []) for day in days}
    return OrderImportWorkflowService().record(source.name, file_hash or uuid4().hex,
        source, workbooks, station)[0]['import_batch_id']


def import_shift(station='测试甲'):
    report = SimpleNamespace(shift_date=DAY, shift_label='', shift_start='08:00', shift_end='',
        station_name=station, guns=[{'gun_no': 1, 'oil': '92#', 'price': 11,
        'start_volume': 100, 'end_volume': 111}], oils=[], tanks=[], finance=[],
        gun_total={}, oil_total={}, tank_total={}, finance_total={}, warnings=[])
    return ShiftReportImportService().record('synthetic-shift.xlsx', 'synthetic-shift',
        paths.uploads_dir() / 'synthetic-shift.xlsx', report, DAY, station)['import_id']


def delete(source, station='测试甲'):
    if source.startswith('shiftreport_'):
        return ShiftReportImportService().delete(source, station,
            **deletion_args(source, station, 'shift_report'))
    return OrderImportWorkflowService().delete(source, station, **deletion_args(source, station))


def edit_day(station='测试甲', day=DAY):
    writer = ManualSupplementWriteService()
    revisions = ManualSupplementQueryService().snapshot(station, day)['supplement_revisions']
    writer.save(day, 'report_signatures', {'cashier': '旧测试签字'}, recorded_by='', station_name=station,
        reason='合成补录', expected_revision=revisions.get('report_signatures', 0))
    price_service = DailyPriceService()
    price = price_service.view(station, day)
    price_service.save(station, day,
        {'oils': [{'oil': '92#', 'prices': ['10'], 'listed_price': '11'}]},
        price['revision'], price['financial_revision'], price['source_bindings'], True, '合成价档')
    returns = DailyReturnService().view(station, day)
    DailyReturnService().save(station, day, {'rows': [{'oil': '92#', 'liters': '2.5'}]},
        returns['revision'], returns['financial_revision'], returns['source_bindings'], '合成回罐')
    financial = FinancialFactService()
    facts = financial.view(station, day)
    changed = {**facts['data'], 'payment_note': '旧测试修改', 'cumulative_before_92': '123.45'}
    financial.save(station, day, changed, facts['revision'], '合成报表修改')
    shift_revision = RevisionService().object_revision(station, day, 'shift')
    ShiftWorkflowService().save_draft(day, {'cash_actual': 99,
        'gun_rows': [{'gun_no': 1, 'oil': '92#', 'start_meter': 10, 'end_meter': 30}],
        'tank_rows': [{'tank_no': 2, 'oil': '92#', 'closing_liters': 456}]},
        station, shift_revision, reason='合成走字和油罐修改')
    with database.connect() as c:
        day_id = FinancialFactRepository(c).day(station, day)
        c.execute('''INSERT INTO customer_references(business_day_id,report_type,filename,
            file_hash,stored_path,summary_json,imported_at) VALUES (?,?,?,?,?,?,?)''',
            (day_id, 'sales_daily', 'synthetic.xlsx', 'synthetic-reference', '', '{}', 'now'))


def assert_clean(station='测试甲', day=DAY):
    with database.connect() as c:
        repo = FinancialFactRepository(c)
        day_id = repo.day(station, day)
        for table in ('order_records', 'shift_report_imports', 'manual_supplements',
                      'financial_day_facts', 'shift_sessions', 'customer_references'):
            assert c.execute(f'SELECT COUNT(*) FROM {table} WHERE business_day_id=?', (day_id,)).fetchone()[0] == 0
        assert not repo.financial_history(station, day)
    assert ManualSupplementQueryService().snapshot(station, day)['supplements'] == {}
    assert FinancialFactService().view(station, day)['data'] is None
    assert DailyPriceService().view(station, day)['config'] is None
    assert not DailyReturnService().view(station, day)['rows']


@pytest.mark.parametrize('first_kind', ['order', 'shift'])
def test_last_source_clears_inputs_in_either_deletion_order_and_reimport_is_fresh(isolated, first_kind):
    order = import_order(file_hash='same-file')
    shift = import_shift()
    other = import_order('测试乙', file_hash='same-file')
    edit_day()
    original_revision = FinancialFactService().view('测试甲', DAY)['revision']
    first, last = (order, shift) if first_kind == 'order' else (shift, order)
    assert delete(first)['cleared_business_dates'] == []
    assert FinancialFactService().view('测试甲', DAY)['data']['payment_note'] == '旧测试修改'
    assert delete(last)['cleared_business_dates'] == [DAY]
    assert_clean()
    assert FinancialFactService().view('测试甲', DAY)['revision'] > original_revision
    # Exact same source hashes are accepted again, and no inputs are revived.
    import_order(file_hash='same-file')
    import_shift()
    assert FinancialFactService().view('测试甲', DAY)['data'] is None
    assert DailyReturnService().view('测试甲', DAY)['rows'][0]['liters'] is None
    assert BusinessDayApplicationService().shift_payload('测试甲', DAY)['cash_actual'] is None
    preview = BusinessDayApplicationService().report_preview('测试甲', DAY)
    assert preview['shift_revision'] == RevisionService().object_revision('测试甲', DAY, 'shift')
    with database.connect() as c:
        assert c.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (other,)).fetchone()[0] == 1


def test_repeated_clear_reimport_rejects_old_tabs_and_new_edits_save(isolated):
    old_facts = None
    for cycle in range(2):
        source = import_order(file_hash='repeatable')
        edit_day()
        service = FinancialFactService()
        current = service.view('测试甲', DAY)
        if old_facts:
            with pytest.raises(RevisionConflictError):
                service.save('测试甲', DAY, old_facts['data'], old_facts['revision'], '旧窗口保存')
        old_facts = current
        old_supplements = ManualSupplementQueryService().snapshot('测试甲', DAY)
        old_shift = RevisionService().object_revision('测试甲', DAY, 'shift')
        assert delete(source)['cleared_business_dates'] == [DAY]
        assert_clean()
        with pytest.raises(RevisionConflictError):
            service.save('测试甲', DAY, current['data'], current['revision'], '旧窗口保存')
        with pytest.raises(RevisionConflictError):
            ManualSupplementWriteService().save(DAY, 'report_signatures', {'cashier': '旧窗口'}, recorded_by='', station_name='测试甲',
                expected_revision=old_supplements['supplement_revisions']['report_signatures'], reason='旧窗口保存')
        with pytest.raises(RevisionConflictError):
            ShiftWorkflowService().save_draft(DAY, {'cash_actual': 99}, '测试甲', old_shift, reason='旧窗口保存')


def test_deleting_one_of_multiple_order_sources_preserves_remaining_day_and_other_dates(isolated):
    source = import_order(days=('2026-10-07', DAY))
    import_order(days=('2026-10-07',), number='remaining')
    edit_day(day='2026-10-07')
    edit_day()
    assert delete(source)['cleared_business_dates'] == [DAY]
    assert_clean()
    assert FinancialFactService().view('测试甲', '2026-10-07')['data']['payment_note'] == '旧测试修改'


def test_cleanup_failure_rolls_back_source_inputs_and_audits(isolated):
    source = import_order()
    edit_day()
    with database.connect() as c:
        c.execute('''CREATE TRIGGER reject_day_reset BEFORE INSERT ON business_fact_revisions
            WHEN NEW.object_type='business_day_reset' BEGIN SELECT RAISE(ABORT,'injected cleanup failure'); END''')
    with pytest.raises(sqlite3.IntegrityError, match='injected cleanup failure'):
        delete(source)
    assert FinancialFactService().view('测试甲', DAY)['data']['payment_note'] == '旧测试修改'
    with database.connect() as c:
        assert c.execute('SELECT COUNT(*) FROM order_records WHERE import_batch_id=?', (source,)).fetchone()[0] == 1
        assert c.execute("SELECT COUNT(*) FROM business_fact_revisions WHERE action='deleted'").fetchone()[0] == 0


def test_empty_old_tabs_cannot_save_after_reset_even_before_new_inputs_exist(isolated):
    source = import_order()
    stale_facts = FinancialFactService().view('测试甲', DAY)
    assert stale_facts['revision'] == 0
    delete(source)
    import_order()
    new = FinancialFactService().view('测试甲', DAY)
    with pytest.raises(RevisionConflictError):
        FinancialFactService().save('测试甲', DAY, new['reference_data'], 0, '空白旧窗口')
    with pytest.raises(RevisionConflictError):
        ManualSupplementWriteService().save(DAY, 'report_signatures', {}, recorded_by='', station_name='测试甲',
            expected_revision=0, reason='空白旧窗口')
    with pytest.raises(RevisionConflictError):
        ShiftWorkflowService().save_draft(DAY, {'cash_actual': 99}, '测试甲', 0, reason='空白旧窗口')


def test_history_protection_blocks_cleanup_until_unlocked_and_api_reports_cleared_dates(isolated):
    source = import_order()
    edit_day()
    isolated[0] = date(2026, 11, 8)
    client = StationAwareTestClient(app)
    headers = {'X-Station': quote('测试甲', safe='')}
    args = deletion_args(source, '测试甲')
    response = client.request('DELETE', '/api/imports/' + source, headers=headers, json=args)
    assert response.status_code == 409
    assert FinancialFactService().view('测试甲', DAY)['data']['payment_note'] == '旧测试修改'
    service = HistoryProtectionService()
    service.change(False, service.get()['revision'], '隔离副本重复测试', confirmed=True)
    response = client.request('DELETE', '/api/imports/' + source, headers=headers, json=args)
    assert response.status_code == 200, response.text
    assert response.json()['cleared_business_dates'] == [DAY]
    assert_clean()
