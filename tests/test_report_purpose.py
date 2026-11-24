from pathlib import Path

from petrol_station_app import database, paths, migrations
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService


def test_preview_does_not_supersede_formal_file_or_mark_formal_complete(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'runtime_dir', lambda: tmp_path / 'runtime')
    station = '报表用途合成站'
    StationSettingsService().ensure_station(station)
    service, query = ReportBatchWorkflowService(), ReportBatchQueryService()
    def record(folder, mode):
        path = paths.reports_dir() / folder / 'synthetic.xlsx'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'synthetic isolated report')
        key = service.record('2026-10-08', {'sales_daily': path}, station, 'orders_and_shift', report_mode=mode)
        return key, path
    formal, formal_path = record('formal-1', 'formal')
    preview, preview_path = record('preview-1', 'preview')
    latest = query.latest_for_business_days(station, ['2026-10-08'])['2026-10-08']
    assert latest['report_mode'] == 'formal'
    assert latest['report_paths']['sales_daily'].endswith('formal-1/synthetic.xlsx')
    assert BusinessDayApplicationService.report_payload('2026-10-08', latest)['formal_generated']
    assert query.registered_report_file('synthetic.xlsx', station, formal) == formal_path.resolve()
    assert query.registered_report_file('synthetic.xlsx', station, preview) == preview_path.resolve()
    old_preview = query.history(station)[0]
    assert old_preview['report_mode'] == 'preview'
    assert BusinessDayApplicationService.report_payload('2026-10-08', old_preview)['generated']
    assert not BusinessDayApplicationService.report_payload('2026-10-08', old_preview)['formal_generated']
    _, another = record('preview-2', 'preview')
    import pytest
    with pytest.raises(ValueError, match='新版本'):
        query.registered_report_file('synthetic.xlsx', station, preview)
    assert query.registered_report_file('synthetic.xlsx', station, formal) == formal_path.resolve()
    assert query.resolve_registered_file(formal_path, station) == formal_path.resolve()
    assert query.resolve_registered_file(another, station) == another.resolve()


def test_upgrade_leaves_existing_report_purpose_unverified_and_order_facts_unchanged(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, 'runtime_dir', lambda: tmp_path / 'runtime')
    database.ensure_runtime_dirs()
    with database.connect() as connection:
        connection.execute('ALTER TABLE report_batches DROP COLUMN report_mode')
        connection.execute('DELETE FROM schema_migrations WHERE version>=16')
        connection.execute("INSERT INTO report_batches(upload_id,filename,business_date,station_name,report_basis,created_at) VALUES ('legacy','old.xlsx','2026-06-25','合成旧站','orders_and_shift','2026-06-26')")
        before = [tuple(row) for row in connection.execute('SELECT * FROM order_records')]
    applied = migrations.ensure_schema_current(paths.database_path(), tmp_path / 'backups')
    assert applied == list(range(16, migrations.CURRENT_SCHEMA_VERSION + 1))
    with database.connect() as connection:
        assert connection.execute('SELECT report_mode FROM report_batches').fetchone()[0] == 'legacy_unverified'
        assert [tuple(row) for row in connection.execute('SELECT * FROM order_records')] == before
