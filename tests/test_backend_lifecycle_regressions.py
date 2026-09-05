"""Lifecycle regression tests; every case owns an isolated application home."""
import sqlite3

import pandas as pd
import pytest

from petrol_station_app import analytics_cache, smart_import, storage
from petrol_station_app.models import OrderWorkbook


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'app'))
    analytics_cache.clear_cache()
    storage.ensure_runtime_dirs()


def orders(day='2026-08-01', number='one'):
    return OrderWorkbook(path='orders.xlsx', fuel=pd.DataFrame([{'订单号': number, '支付时间': day + ' 10:00:00', '油号': '92#', '油量(升)': 10, '实付金额': 70}]), recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def report(day, station='A'):
    path = storage.report_output_dir(day, station) / 'report.xlsx'
    path.parent.mkdir(parents=True)
    path.write_bytes(b'report')
    storage.record_business_day_report_batch(day, {'fuel': path}, station)
    return path


def test_order_mutation_invalidates_downstream_atomically():
    day = '2026-08-01'
    result = storage.record_order_import('a.xlsx', 'hash-a', storage.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    assert result[0]['inserted_orders'] == 1
    before = report('2026-07-31')
    current = report(day)
    downstream = report('2026-08-02')
    other = report(day, 'B')
    with pytest.raises(RuntimeError):
        with storage.connect() as connection:
            connection.execute("UPDATE order_records SET payload_json='{}'")
            assert connection.execute("SELECT COUNT(*) FROM report_batches WHERE needs_regeneration=1").fetchone()[0] == 2
            raise RuntimeError('rollback')
    assert storage.resolve_registered_file(current, 'A') == current
    with storage.connect() as connection:
        connection.execute("UPDATE order_records SET payload_json='{}'")
    assert storage.resolve_registered_file(current, 'A') is None
    assert storage.resolve_registered_file(downstream, 'A') is None
    assert storage.resolve_registered_file(before, 'A') == before
    assert storage.resolve_registered_file(other, 'B') == other


def test_exact_lookup_outside_history_cap_and_scoped_files():
    old = report('2026-01-01')
    for _ in range(101):
        report('2026-08-01')
    assert storage.latest_report_for_business_day('2026-01-01', 'A')['report_paths']['fuel'] == storage._rel(old)
    assert storage.latest_report_for_business_day('2026-01-01', 'B') is None
    assert storage.resolve_registered_file(old, 'B') is None
    unregistered = storage.uploads_dir() / 'secret.xlsx'
    unregistered.write_bytes(b'secret')
    assert storage.resolve_registered_file(unregistered, 'A') is None
    assert storage.station_has_data('A')
    assert not storage.station_has_data('empty')
    storage.save_manual_supplement('2026-08-01', 'non_oil', {'amount': 1}, station_name='shell')
    assert storage.station_has_data('shell')
    storage.delete_manual_supplement('2026-08-01', 'non_oil', 'shell')
    assert not storage.station_has_data('shell')


def test_same_second_content_and_date_cache_changes(monkeypatch):
    monkeypatch.setattr(storage, 'now_text', lambda: '2026-08-01 00:00:00')
    storage.save_manual_supplement('2026-08-01', 'test', {'amount': 1}, station_name='A')
    first = analytics_cache.revision_signature('A')
    storage.save_manual_supplement('2026-08-01', 'test', {'amount': 2}, station_name='A')
    second = analytics_cache.revision_signature('A')
    assert first != second
    with storage.connect() as connection:
        connection.execute("UPDATE business_days SET business_date='2026-08-02' WHERE station_name='A'")
    assert second != analytics_cache.revision_signature('A')


def test_duplicate_uses_persisted_effective_date(monkeypatch):
    import hashlib
    content = b'not parsed because persisted duplicate'
    file_hash = hashlib.sha256(content).hexdigest()
    storage.record_order_import('a.xlsx', file_hash, storage.uploads_dir() / 'a.xlsx', {'2026-08-02': orders()}, 'A')
    duplicate = storage.record_order_import('a.xlsx', file_hash, storage.uploads_dir() / 'a.xlsx', {'2026-08-01': orders()}, 'A')
    assert duplicate[0]['business_date'] == '2026-08-02'
    monkeypatch.setattr(smart_import, 'classify_file', lambda *args: pytest.fail('must not infer persisted duplicate'))
    preview = smart_import.create_preview([('a.xlsx', content)], 'A', '08:00', {file_hash})
    assert preview['files'][0]['business_dates'] == ['2026-08-02']


def test_supplement_mutations_and_failed_cleanup_do_not_serve_stale_files(monkeypatch):
    day = '2026-08-01'
    source = storage.uploads_dir() / 'a.xlsx'
    source.write_bytes(b'orders')
    imported = storage.record_order_import('a.xlsx', 'delete-hash', source, {day: orders()}, 'A')
    first = report(day)
    storage.save_manual_supplement(day, 'test', {'amount': 1}, station_name='A')
    assert storage.resolve_registered_file(first, 'A') is None
    with pytest.raises(ValueError, match='重新生成'):
        storage.registered_report_file(first.name, 'A', batch_id=first.parent.name)
    assert storage.registered_report_file(first.name, 'B', batch_id=first.parent.name) is None
    second = report(day)
    assert storage.delete_manual_supplement(day, 'test', 'A')
    assert storage.resolve_registered_file(second, 'A') is None
    third = report(day)
    later = report('2026-08-02')
    monkeypatch.setattr(storage, 'purge_business_day_reports', lambda *args: {'batches': 0, 'files': 0})
    storage.delete_import_batch(imported[0]['import_batch_id'], 'A')
    assert third.exists() and later.exists()
    assert storage.resolve_registered_file(third, 'A') is None
    assert storage.resolve_registered_file(later, 'A') is None
    assert storage.resolve_registered_file(source, 'A') is None


def test_noop_supplement_order_and_day_updates_preserve_report():
    day = '2026-08-01'
    storage.record_order_import('a.xlsx', 'noop-hash', storage.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    storage.save_manual_supplement(day, 'non_oil', {'amount': 1}, station_name='A')
    path = report(day)
    with storage.connect() as connection:
        before = connection.execute('SELECT revision FROM lifecycle_revision').fetchone()[0]
        connection.execute('UPDATE order_records SET payload_json=payload_json, payment_time=payment_time')
        connection.execute("UPDATE business_days SET status=status, updated_at='2099-01-01'")
        connection.execute("UPDATE manual_supplements SET payload_json=payload_json, updated_at='2099-01-01'")
        assert connection.execute('SELECT revision FROM lifecycle_revision').fetchone()[0] == before
    storage.save_manual_supplement(day, 'non_oil', {'amount': 1}, station_name='A')
    assert storage.resolve_registered_file(path, 'A') == path
    storage.record_order_import('duplicate.xlsx', 'different-file-hash', storage.uploads_dir() / 'duplicate.xlsx', {day: orders()}, 'A')
    assert storage.resolve_registered_file(path, 'A') == path


def test_day_status_is_local_but_date_move_invalidates_history():
    day = '2026-08-01'
    storage.record_order_import('a.xlsx', 'move-hash', storage.uploads_dir() / 'a.xlsx', {day: orders()}, 'A')
    current = report(day)
    later = report('2026-08-03')
    with storage.connect() as connection:
        connection.execute("UPDATE business_days SET status='confirmed' WHERE station_name='A' AND business_date=?", (day,))
    assert storage.resolve_registered_file(current, 'A') is None
    assert storage.resolve_registered_file(later, 'A') == later
    with storage.connect() as connection:
        connection.execute("UPDATE business_days SET business_date='2026-08-02' WHERE station_name='A' AND business_date=?", (day,))
    assert storage.resolve_registered_file(later, 'A') is None


def test_trigger_upgrade_replaces_prior_conditional_definition():
    with storage.connect() as connection:
        connection.execute('DROP TRIGGER lifecycle_business_days_update')
        connection.execute('CREATE TRIGGER lifecycle_business_days_update AFTER UPDATE ON business_days WHEN OLD.status IS NOT NEW.status BEGIN UPDATE lifecycle_revision SET revision=revision+1; END')
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        definition = connection.execute("SELECT sql FROM sqlite_master WHERE name='lifecycle_business_days_update'").fetchone()[0]
    assert 'OLD.station_name IS NOT NEW.station_name' in definition
    assert 'UPDATE report_batches' in definition


def test_bulk_helpers_above_1000_inputs_with_legacy_sqlite_limit(monkeypatch):
    from datetime import date, timedelta
    dates = [(date(2024, 1, 1) + timedelta(days=index)).isoformat() for index in range(1100)]
    first = report(dates[0])
    last = report(dates[-1])
    real_connect = storage.connect

    def limited_connect():
        connection = real_connect()
        if hasattr(connection, 'setlimit'):
            connection.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 999)
        return connection

    monkeypatch.setattr(storage, 'connect', limited_connect)
    result = storage.latest_reports_for_business_days(dates, 'A')
    assert result[dates[0]]['report_paths']['fuel'] == storage._rel(first)
    assert result[dates[-1]]['report_paths']['fuel'] == storage._rel(last)
    assert storage.shift_reports_for_business_days(dates, 'A') == {}
    flags = storage.business_day_data_flags(dates, 'A')
    assert len(flags) == 1100 and flags[dates[-1]]['has_reports']
    hashes = {f'missing-{index}' for index in range(1100)}
    assert storage.existing_import_metadata(hashes, 'A') == {}
    assert storage.existing_import_hashes(hashes, 'A') == set()


@pytest.mark.parametrize('key,value', [
    ('business_day_boundary', '07:00'),
    ('density', {'92#': 0.76}),
    ('gun_map', [{'gun_no': 1, 'oil': '95#'}]),
    ('tank_map', [{'tank_no': 1, 'oil': '95#'}]),
    ('payment_mapping', {'现金': '富友收款'}),
    ('thresholds', {'tank_difference_liters': 200}),
])
def test_generation_settings_invalidate_but_navigation_does_not(key, value):
    settings = storage.station_settings()
    settings['stations'] = ['A', 'B']
    settings['active_station'] = 'A'
    storage.save_station_settings(settings)
    first = report('2026-08-01', 'A')
    second = report('2026-08-01', 'B')
    before = analytics_cache.revision_signature('A')
    storage.save_station_settings(settings)
    storage.save_station_settings({**settings, 'active_station': 'B'})
    assert storage.resolve_registered_file(first, 'A') == first
    assert storage.resolve_registered_file(second, 'B') == second
    assert analytics_cache.revision_signature('A') == before
    storage.save_station_settings({**settings, key: value})
    assert storage.resolve_registered_file(first, 'A') is None
    assert storage.resolve_registered_file(second, 'B') is None
    assert analytics_cache.revision_signature('A') != before


def test_backups_unique_and_include_wal_commits():
    connection = storage.connect()
    try:
        connection.execute('PRAGMA journal_mode=WAL')
        connection.execute("INSERT INTO operation_logs(created_at, action, detail, level) VALUES ('now','test','wal','info')")
        connection.commit()
        first, second = storage.backup_database(), storage.backup_database()
        assert first != second
        with sqlite3.connect(first) as backup:
            assert backup.execute("SELECT detail FROM operation_logs WHERE action='test'").fetchone()[0] == 'wal'
    finally:
        connection.close()
