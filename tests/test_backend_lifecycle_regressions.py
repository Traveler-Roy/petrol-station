"""Lifecycle regression tests; every case owns an isolated application home."""
import sqlite3

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import analytics_cache, database, file_utils, paths, smart_import
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_query_service import OrderImportQueryService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService, ReportSourceChangedError
from petrol_station_app.shift_report_query_service import ShiftReportQueryService
from petrol_station_app.station_data_query_service import StationDataQueryService
from petrol_station_app.station_settings_service import StationSettingsService


def _save_station_settings(payload):
    normalized = StationSettingsService().save(payload)
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    return normalized


def _save_manual_supplement(business_date, category, data, *, station_name):
    from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService
    before = ManualSupplementQueryService().supplements_for_business_day(station_name, business_date).get(category)
    return ManualSupplementWriteService().save(
        business_date,
        category,
        data,
        recorded_by="",
        reason="合成生命周期回归补录",
        station_name=station_name,
        expected_revision=before['revision'] if before else 0,
    )


def _latest_report_for_business_day(business_date, station_name):
    return ReportBatchQueryService().latest_for_business_days(station_name, [business_date]).get(
        file_utils.business_date_text(business_date),
    )


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'app'))
    analytics_cache.clear_cache()
    database.ensure_runtime_dirs()


@pytest.fixture(autouse=True)
def recent_mechanics_clock(request, monkeypatch):
    import inspect, re
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    days = re.findall(r'20\d{2}-\d{2}-\d{2}', inspect.getsource(request.function))
    # 2099 timestamps test no-op triggers, not the business-date write policy.
    days = [day for day in days if not day.startswith('2099-')]
    today = date.fromisoformat(max(days or ['2026-08-02']))
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, selected=None, **kwargs: setattr(
        self, 'today', selected or kwargs.get('today') or (lambda: today)))


def orders(day='2026-08-01', number='one'):
    return OrderWorkbook(path='orders.xlsx', fuel=pd.DataFrame([{'订单号': number, '支付时间': day + ' 10:00:00', '油号': '92#', '油量(升)': 10, '实付金额': 70}]), recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def report(day, station='A'):
    path = file_utils.report_output_dir(day, station) / 'report.xlsx'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'report')
    ReportBatchWorkflowService().record(day, {'fuel': path}, station, 'orders_and_shift')
    return path


def test_order_mutation_invalidates_downstream_atomically():
    day = '2026-08-01'
    result = OrderImportWorkflowService().record('a.xlsx', 'hash-a', paths.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    assert result[0]['inserted_orders'] == 1
    before = report('2026-07-31')
    current = report(day)
    downstream = report('2026-08-02')
    other = report(day, 'B')
    with pytest.raises(RuntimeError):
        with database.connect() as connection:
            connection.execute("UPDATE order_records SET payload_json='{}'")
            assert connection.execute("SELECT COUNT(*) FROM report_batches WHERE needs_regeneration=1").fetchone()[0] == 2
            raise RuntimeError('rollback')
    assert ReportBatchQueryService().resolve_registered_file(current, 'A') == current
    with database.connect() as connection:
        connection.execute("UPDATE order_records SET payload_json='{}'")
    assert ReportBatchQueryService().resolve_registered_file(current, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(downstream, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(before, 'A') == before
    assert ReportBatchQueryService().resolve_registered_file(other, 'B') == other


def test_exact_lookup_outside_history_cap_and_scoped_files():
    old = report('2026-01-01')
    for _ in range(101):
        report('2026-08-01')
    assert _latest_report_for_business_day('2026-01-01', 'A')['report_paths']['fuel'] == file_utils.relative_path(old)
    assert _latest_report_for_business_day('2026-01-01', 'B') is None
    assert ReportBatchQueryService().resolve_registered_file(old, 'B') is None
    unregistered = paths.uploads_dir() / 'secret.xlsx'
    unregistered.write_bytes(b'secret')
    assert ReportBatchQueryService().resolve_registered_file(unregistered, 'A') is None
    assert StationDataQueryService().has_data('A')
    assert not StationDataQueryService().has_data('empty')
    _save_manual_supplement('2026-08-01', 'non_oil', {'amount': 1}, station_name='shell')
    assert StationDataQueryService().has_data('shell')
    ManualSupplementWriteService().delete('2026-08-01', 'non_oil', 'shell', expected_revision=1, reason='撤销合成补录')
    assert not StationDataQueryService().has_data('shell')


def test_report_batch_is_generating_until_atomic_publication():
    day = '2026-08-01'
    station = 'A'
    OrderImportWorkflowService().record('a.xlsx', 'hash-a', paths.uploads_dir() / 'a.xlsx', {day: orders(day)}, station)
    revision = ReportBatchQueryService().source_revision()
    output_dir = file_utils.report_output_dir(day, station)
    staging_dir = output_dir.with_name(f'.{output_dir.name}.generating_test')
    staging_dir.mkdir(parents=True)
    staged_file = staging_dir / 'report.xlsx'
    staged_file.write_bytes(b'report')

    batch_id = ReportBatchWorkflowService().begin(
        day, station, 'orders_only', staging_dir, revision,
    )

    generating = _latest_report_for_business_day(day, station)
    assert generating['status'] == 'generating'
    assert generating['reports'] == {}
    assert ReportBatchQueryService().resolve_registered_file(staged_file, station) is None

    published = ReportBatchWorkflowService().complete(
        batch_id, {'fuel': staged_file}, staging_dir, output_dir, revision,
    )

    assert not staging_dir.exists()
    assert published['fuel'] == output_dir / 'report.xlsx'
    assert published['fuel'].read_bytes() == b'report'
    completed = _latest_report_for_business_day(day, station)
    assert completed['status'] == 'valid'
    assert completed['source_revision'] == revision
    assert ReportBatchQueryService().resolve_registered_file(published['fuel'], station) == published['fuel']


def test_report_source_change_fails_batch_without_publishing_files():
    day = '2026-08-01'
    station = 'A'
    OrderImportWorkflowService().record('a.xlsx', 'hash-a', paths.uploads_dir() / 'a.xlsx', {day: orders(day)}, station)
    revision = ReportBatchQueryService().source_revision()
    output_dir = file_utils.report_output_dir(day, station)
    staging_dir = output_dir.with_name(f'.{output_dir.name}.generating_test')
    staging_dir.mkdir(parents=True)
    staged_file = staging_dir / 'report.xlsx'
    staged_file.write_bytes(b'outdated-report')
    batch_id = ReportBatchWorkflowService().begin(
        day, station, 'orders_only', staging_dir, revision,
    )

    _save_manual_supplement(day, 'non_oil', {'amount': 1}, station_name=station)

    with pytest.raises(ReportSourceChangedError, match='未发布'):
        ReportBatchWorkflowService().complete(
            batch_id, {'fuel': staged_file}, staging_dir, output_dir, revision,
        )
    assert not staging_dir.exists()
    assert not output_dir.exists()
    failed = _latest_report_for_business_day(day, station)
    assert failed['status'] == 'failed'
    assert failed['reports'] == {}
    assert '来源数据已发生变化' in failed['failure_reason']


def test_startup_recovers_interrupted_generation_and_removes_staging_dir():
    day = '2026-08-01'
    station = 'A'
    revision = ReportBatchQueryService().source_revision()
    output_dir = file_utils.report_output_dir(day, station)
    staging_dir = output_dir.with_name(f'.{output_dir.name}.generating_test')
    staging_dir.mkdir(parents=True)
    (staging_dir / 'partial.xlsx').write_bytes(b'partial')
    ReportBatchWorkflowService().begin(day, station, 'orders_only', staging_dir, revision)

    key = str(paths.database_path())
    database._initialized_signatures.pop(key, None)
    database._report_recovery_checked_paths.discard(key)
    database.ensure_runtime_dirs()

    recovered = _latest_report_for_business_day(day, station)
    assert recovered['status'] == 'failed'
    assert '启动时标记失败' in recovered['failure_reason']
    assert not staging_dir.exists()


def test_generate_endpoint_rejects_source_mutation_during_render(monkeypatch):
    import importlib

    app_module = importlib.import_module('petrol_station_app.report_application_service')
    application = importlib.import_module('petrol_station_app.app').app
    day = '2026-08-01'
    station = StationSettingsService().get()['active_station']
    OrderImportWorkflowService().record(
        'a.xlsx', 'hash-a', paths.uploads_dir() / 'a.xlsx', {day: orders(day)}, station,
    )
    real_generate = app_module.generate_reports

    def mutate_after_render(workbook, shift_input, output_dir):
        generated = real_generate(workbook, shift_input, output_dir)
        _save_manual_supplement(day, 'non_oil', {'amount': 2}, station_name=station)
        return generated

    monkeypatch.setattr(app_module, 'generate_reports', mutate_after_render)
    response = TestClient(application).post(
        '/api/reports/generate',
        json={'business_date': day, 'mode': 'preview'},
    )

    assert response.status_code == 409
    assert '未发布' in response.json()['detail']
    history = ReportBatchQueryService().history(station)
    assert history[0]['status'] == 'failed'
    assert history[0]['reports'] == {}
    day_dir = paths.reports_dir() / file_utils.safe_dirname(station) / day
    assert not day_dir.exists() or list(day_dir.iterdir()) == []


def test_generate_binds_the_snapshot_used_before_a_scheduled_version_turns_due(monkeypatch):
    """A version becoming effective during assembly must stale, not validate, output."""
    import importlib

    app_module = importlib.import_module('petrol_station_app.report_application_service')
    application = importlib.import_module('petrol_station_app.app').app
    settings_module = importlib.import_module('petrol_station_app.station_settings_service')
    clock = type('Clock', (), {'value': '2036-01-01 10:00:00'})()
    monkeypatch.setattr(settings_module, 'now_text', lambda: clock.value)
    day = '2026-08-01'
    station = StationSettingsService().get()['active_station']
    settings_service = StationSettingsService()
    settings_service.ensure_station(station)
    before = settings_service.configuration_snapshot_for_station(station)
    settings_service.create_next_version(
        station,
        {**before['settings'], 'business_day_boundary': '06:00'},
        '2036-01-01 10:00:01',
    )
    OrderImportWorkflowService().record(
        'a.xlsx', 'configuration-boundary', paths.uploads_dir() / 'a.xlsx',
        {day: orders(day)}, station,
    )
    real_assemble = app_module.assemble_report_input
    assembled_settings = []

    def cross_scheduled_boundary(*args, **kwargs):
        assembled_settings.append(kwargs['station_settings'])
        result = real_assemble(*args, **kwargs)
        clock.value = '2036-01-01 10:00:01'
        return result

    monkeypatch.setattr(app_module, 'assemble_report_input', cross_scheduled_boundary)
    response = TestClient(application).post(
        '/api/reports/generate', json={'business_date': day, 'mode': 'preview'},
    )

    assert response.status_code == 200
    assert assembled_settings == [before['settings']]
    with database.connect() as connection:
        bound_version = connection.execute(
            "SELECT station_config_version_id FROM report_batches ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
    assert bound_version == before['version_id']
    assert settings_service.configuration_snapshot_for_station(station)['version_id'] != bound_version

    query = ReportBatchQueryService(now=lambda: clock.value)
    history = query.history(station)
    assert history[0]['configuration_stale'] is True
    filename = response.json()['files'][0]['filename']
    with pytest.raises(ValueError, match='配置版本已到期'):
        query.registered_report_file(filename, station, batch_id=response.json()['batch_id'])


def test_modified_report_is_rejected_and_failure_metadata_is_preserved():
    day = '2026-08-01'
    station = 'A'
    path = report(day, station)
    path.write_bytes(b'change')  # Same byte length as b'report': hash, not only size, must detect it.

    with pytest.raises(ValueError, match='外部修改'):
        ReportBatchQueryService().registered_report_file(path.name, station, batch_id=path.parent.name)

    history = ReportBatchQueryService().history(station)
    assert history[0]['status'] == 'failed'
    assert history[0]['needs_regeneration'] is True
    assert '外部修改' in history[0]['failure_reason']
    assert history[0]['report_paths']['fuel'] == file_utils.relative_path(path)
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM report_files').fetchone()[0] == 1


def test_missing_or_legacy_unhashed_report_is_not_downloadable():
    day = '2026-08-01'
    station = 'A'
    path = report(day, station)
    with database.connect() as connection:
        connection.execute(
            "UPDATE report_files SET file_size=-1, file_sha256='' WHERE file_path=?",
            (file_utils.relative_path(path),),
        )

    with pytest.raises(ValueError, match='身份信息'):
        ReportBatchQueryService().registered_report_file(path.name, station, batch_id=path.parent.name)

    assert ReportBatchQueryService().history(station)[0]['status'] == 'failed'


def test_same_second_content_and_date_cache_changes(monkeypatch):
    monkeypatch.setattr(database, 'now_text', lambda: '2026-08-01 00:00:00')
    _save_manual_supplement('2026-08-01', 'test', {'amount': 1}, station_name='A')
    first = analytics_cache.revision_signature('A')
    _save_manual_supplement('2026-08-01', 'test', {'amount': 2}, station_name='A')
    second = analytics_cache.revision_signature('A')
    assert first != second
    with database.connect() as connection:
        connection.execute("UPDATE business_days SET business_date='2026-08-02' WHERE station_name='A'")
    assert second != analytics_cache.revision_signature('A')


def test_duplicate_uses_persisted_effective_date(monkeypatch):
    import hashlib
    content = b'not parsed because persisted duplicate'
    file_hash = hashlib.sha256(content).hexdigest()
    OrderImportWorkflowService().record('a.xlsx', file_hash, paths.uploads_dir() / 'a.xlsx', {'2026-08-02': orders()}, 'A')
    duplicate = OrderImportWorkflowService().record('a.xlsx', file_hash, paths.uploads_dir() / 'a.xlsx', {'2026-08-01': orders()}, 'A')
    assert duplicate[0]['business_date'] == '2026-08-02'
    monkeypatch.setattr(smart_import, 'classify_file', lambda *args: pytest.fail('must not infer persisted duplicate'))
    preview = smart_import.create_preview([('a.xlsx', content)], 'A', '08:00', {file_hash})
    assert preview['files'][0]['business_dates'] == ['2026-08-02']


def test_supplement_mutations_and_failed_cleanup_do_not_serve_stale_files(monkeypatch):
    day = '2026-08-01'
    source = paths.uploads_dir() / 'a.xlsx'
    source.write_bytes(b'orders')
    imported = OrderImportWorkflowService().record('a.xlsx', 'delete-hash', source, {day: orders()}, 'A')
    first = report(day)
    _save_manual_supplement(day, 'test', {'amount': 1}, station_name='A')
    assert ReportBatchQueryService().resolve_registered_file(first, 'A') is None
    with pytest.raises(ValueError, match='重新生成'):
        ReportBatchQueryService().registered_report_file(first.name, 'A', batch_id=first.parent.name)
    assert ReportBatchQueryService().registered_report_file(first.name, 'B', batch_id=first.parent.name) is None
    second = report(day)
    assert ManualSupplementWriteService().delete(day, 'test', 'A', expected_revision=1, reason='核对后撤销测试补录')
    assert ReportBatchQueryService().resolve_registered_file(second, 'A') is None
    third = report(day)
    later = report('2026-08-02')
    from import_mutations import deletion_args
    OrderImportWorkflowService().delete(imported[0]['import_batch_id'], 'A',
        **deletion_args(imported[0]['import_batch_id'],'A'))
    assert third.exists() and later.exists()
    assert ReportBatchQueryService().resolve_registered_file(third, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(later, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(source, 'A') is None


def test_noop_supplement_order_and_day_updates_preserve_report():
    day = '2026-08-01'
    OrderImportWorkflowService().record('a.xlsx', 'noop-hash', paths.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    _save_manual_supplement(day, 'non_oil', {'amount': 1}, station_name='A')
    path = report(day)
    with database.connect() as connection:
        before = connection.execute('SELECT revision FROM lifecycle_revision').fetchone()[0]
        connection.execute('UPDATE order_records SET payload_json=payload_json, payment_time=payment_time')
        connection.execute("UPDATE business_days SET status=status, updated_at='2099-01-01'")
        connection.execute("UPDATE manual_supplements SET payload_json=payload_json, updated_at='2099-01-01'")
        assert connection.execute('SELECT revision FROM lifecycle_revision').fetchone()[0] == before
    _save_manual_supplement(day, 'non_oil', {'amount': 1}, station_name='A')
    assert ReportBatchQueryService().resolve_registered_file(path, 'A') == path
    OrderImportWorkflowService().record('duplicate.xlsx', 'different-file-hash', paths.uploads_dir() / 'duplicate.xlsx', {day: orders()}, 'A')
    assert ReportBatchQueryService().resolve_registered_file(path, 'A') == path


def test_day_status_is_local_but_date_move_invalidates_history():
    day = '2026-08-01'
    OrderImportWorkflowService().record('a.xlsx', 'move-hash', paths.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    current = report(day)
    later = report('2026-08-03')
    with database.connect() as connection:
        connection.execute("UPDATE business_days SET status='confirmed' WHERE station_name='A' AND business_date=?", (day,))
    assert ReportBatchQueryService().resolve_registered_file(current, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(later, 'A') == later
    with database.connect() as connection:
        connection.execute("UPDATE business_days SET business_date='2026-08-02' WHERE station_name='A' AND business_date=?", (day,))
    assert ReportBatchQueryService().resolve_registered_file(later, 'A') is None


def test_trigger_upgrade_replaces_prior_conditional_definition():
    with database.connect() as connection:
        connection.execute('DROP TRIGGER lifecycle_business_days_update')
        connection.execute('CREATE TRIGGER lifecycle_business_days_update AFTER UPDATE ON business_days WHEN OLD.status IS NOT NEW.status BEGIN UPDATE lifecycle_revision SET revision=revision+1; END')
    database.ensure_runtime_dirs()
    with database.connect() as connection:
        definition = connection.execute("SELECT sql FROM sqlite_master WHERE name='lifecycle_business_days_update'").fetchone()[0]
    assert 'OLD.station_name IS NOT NEW.station_name' in definition
    assert 'UPDATE report_batches' in definition


def test_bulk_helpers_above_1000_inputs_with_legacy_sqlite_limit(monkeypatch):
    from datetime import date, timedelta
    dates = [(date(2024, 1, 1) + timedelta(days=index)).isoformat() for index in range(1100)]
    first = report(dates[0])
    last = report(dates[-1])
    real_connect = database.connect

    def limited_connect():
        connection = real_connect()
        if hasattr(connection, 'setlimit'):
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
        return connection

    monkeypatch.setattr(database, 'connect', limited_connect)
    result = ReportBatchQueryService().latest_for_business_days('A', dates)
    assert result[dates[0]]['report_paths']['fuel'] == file_utils.relative_path(first)
    assert result[dates[-1]]['report_paths']['fuel'] == file_utils.relative_path(last)
    assert ShiftReportQueryService().for_business_days(dates, 'A') == {}
    flags = BusinessDayQueryService().data_flags('A', dates)
    assert len(flags) == 1100 and flags[dates[-1]]['has_reports']
    hashes = {f'missing-{index}' for index in range(1100)}
    assert OrderImportQueryService().existing_metadata(hashes, 'A') == {}
    assert OrderImportQueryService().existing_hashes(hashes, 'A') == set()


@pytest.mark.parametrize('key,value', [
    ('business_day_boundary', '07:00'),
    ('density', {'92#': 0.76}),
    ('gun_map', [{'gun_no': 1, 'oil': '95#'}]),
    ('tank_map', [{'tank_no': 1, 'oil': '95#'}]),
    ('payment_mapping', {'现金': '富友收款'}),
    ('thresholds', {'tank_difference_liters': 200}),
])
def test_generation_settings_invalidate_but_navigation_does_not(key, value):
    settings = StationSettingsService().get()
    settings['stations'] = ['A', 'B']
    settings['active_station'] = 'A'
    _save_station_settings(settings)
    first = report('2026-08-01', 'A')
    second = report('2026-08-01', 'B')
    before = analytics_cache.revision_signature('A')
    _save_station_settings(settings)
    _save_station_settings({**settings, 'active_station': 'B'})
    assert ReportBatchQueryService().resolve_registered_file(first, 'A') == first
    assert ReportBatchQueryService().resolve_registered_file(second, 'B') == second
    assert analytics_cache.revision_signature('A') == before
    _save_station_settings({**settings, key: value})
    assert ReportBatchQueryService().resolve_registered_file(first, 'A') is None
    assert ReportBatchQueryService().resolve_registered_file(second, 'B') is None
    assert analytics_cache.revision_signature('A') != before


def test_backups_unique_and_include_wal_commits():
    connection = database.connect()
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute("INSERT INTO operation_logs(created_at, action, detail, level) VALUES ('now','test','wal','info')")
        connection.commit()
        first, second = database.backup_database(), database.backup_database()
        assert first != second
        with sqlite3.connect(first) as backup:
            assert backup.execute("SELECT detail FROM operation_logs WHERE action='test'").fetchone()[0] == 'wal'
    finally:
        connection.close()
