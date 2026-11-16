"""Legacy integrity is preserved; configuration writes cannot bypass checks."""
import hashlib
import json
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest
from petrol_station_app import database
from petrol_station_app.database_constraints import (
    configuration_write_connection, foreign_key_violations, set_foreign_keys,
)
from petrol_station_app.station_settings_service import StationSettingsService


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'home'))
    database.ensure_runtime_dirs()
    return tmp_path


def seed_orphan():
    with database.connect() as connection:
        connection.execute('CREATE TABLE constraint_parent(id INTEGER PRIMARY KEY)')
        connection.execute('CREATE TABLE constraint_legacy(id INTEGER PRIMARY KEY, parent_id REFERENCES constraint_parent(id), payload TEXT)')
        connection.execute("INSERT INTO constraint_legacy VALUES (1,99,'keep original')")


def test_default_policy_and_audit_preserve_legacy_bytes(isolated):
    seed_orphan()
    path = database.paths.database_path()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    result = subprocess.run([sys.executable, 'tools/audit_database_constraints.py', '--database', str(path)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 1
    audit = json.loads(result.stdout)
    assert audit['integrity'] == ['ok'] and audit['foreign_key_violation_count'] == 1
    assert audit['foreign_key_violations'][0]['table'] == 'constraint_legacy'
    assert 'keep original' not in result.stdout
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    with database.connect() as connection:
        assert connection.execute('PRAGMA foreign_keys').fetchone()[0] == 0
        assert connection.execute('SELECT payload FROM constraint_legacy').fetchone()[0] == 'keep original'


def test_cannot_silently_change_constraint_policy_in_transaction(isolated):
    with database.connect() as connection:
        database.begin_immediate(connection)
        with pytest.raises(RuntimeError, match='事务内'):
            set_foreign_keys(connection, enabled=True)


@pytest.mark.parametrize('nested', [False, True])
def test_configuration_checks_reject_new_orphans_and_rollback(isolated, nested):
    seed_orphan()
    def invalid_write(connection, payload):
        connection.execute("INSERT INTO station_config_versions(station_id,version_no,effective_at,created_at) VALUES (-99,1,'2026-01-01','2026-01-01')")
    settings = StationSettingsService().get()
    with pytest.raises(sqlite3.IntegrityError):
        if nested:
            with database.atomic_write_scope():
                StationSettingsService().save(settings, on_saved=invalid_write)
        else:
            StationSettingsService().save(settings, on_saved=invalid_write)
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM station_config_versions WHERE station_id=-99').fetchone()[0] == 0
        assert len(foreign_key_violations(connection)) == 1
        assert connection.execute('SELECT payload FROM constraint_legacy').fetchone()[0] == 'keep original'


def test_caught_nested_constraint_failure_still_aborts_owner(isolated):
    with pytest.raises(RuntimeError, match='整批保存失败'):
        with database.atomic_write_scope():
            try:
                with configuration_write_connection(database.connect) as connection:
                    connection.execute('UPDATE application_preferences SET active_station_id=-99')
            except sqlite3.IntegrityError:
                pass
    with database.connect() as connection:
        assert not foreign_key_violations(connection)


def test_nested_configuration_valid_writes_retain_legacy_violations(isolated):
    seed_orphan()
    with database.atomic_write_scope():
        StationSettingsService().ensure_station('隔离嵌套配置站')
    assert StationSettingsService().get_for_station('隔离嵌套配置站')
    with database.connect() as connection:
        assert len(foreign_key_violations(connection)) == 1


@pytest.mark.parametrize('target', ['database', 'hardlink', 'wal'])
def test_audit_output_cannot_overwrite_database_or_sidecars(isolated, target):
    path = database.paths.database_path()
    if target == 'database':
        output = path
    elif target == 'hardlink':
        output = isolated / 'alias.db'
        output.hardlink_to(path)
    else:
        output = Path(str(path) + '-wal')
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    result = subprocess.run([sys.executable, 'tools/audit_database_constraints.py', '--database', str(path), '--output', str(output)],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 2 and '不能覆盖' in result.stderr
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
