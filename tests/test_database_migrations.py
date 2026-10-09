from __future__ import annotations

import sqlite3

import pytest

from petrol_station_app import migrations


def create_legacy_db(path) -> None:
    """无版本标记的旧库：只有业务表，没有 schema_migrations。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    connection.execute("INSERT INTO sample(name) VALUES ('原始数据')")
    connection.commit()
    connection.close()


def table_names(db_path) -> set:
    connection = sqlite3.connect(db_path)
    try:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        return {row[0] for row in rows}
    finally:
        connection.close()


def test_legacy_database_migrates_to_current_version_with_backup(tmp_path):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    create_legacy_db(db_path)

    applied = migrations.ensure_schema_current(db_path, backups_dir)

    assert applied == list(range(1, migrations.CURRENT_SCHEMA_VERSION + 1))
    names = table_names(db_path)
    assert {"schema_migrations", "customer_daily_metrics", "customer_intelligence_state", "customer_followups"} <= names
    assert "station_pin_credentials" not in names
    assert "security_audit_events" not in names
    connection = sqlite3.connect(db_path)
    try:
        version = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0]
        assert version == migrations.CURRENT_SCHEMA_VERSION
        assert connection.execute("SELECT name FROM sample").fetchone()[0] == "原始数据"
    finally:
        connection.close()

    backups = list(backups_dir.glob("petrol_station_pre_v0_*.db"))
    assert len(backups) == 1, "升级前必须创建带版本号的备份"
    backup_names = table_names(backups[0])
    assert "sample" in backup_names
    assert "schema_migrations" not in backup_names, "备份必须是迁移前的一致快照"


def test_migration_is_idempotent_and_skips_backup_when_current(tmp_path):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    create_legacy_db(db_path)

    first = migrations.ensure_schema_current(db_path, backups_dir)
    second = migrations.ensure_schema_current(db_path, backups_dir)

    assert first
    assert second == []
    assert len(list(backups_dir.glob("*.db"))) == 1


def test_failed_migration_keeps_original_and_removes_work_copy(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    create_legacy_db(db_path)
    original_bytes = db_path.read_bytes()
    monkeypatch.setattr(
        migrations,
        "MIGRATIONS",
        [(1, "broken step", "INSERT INTO no_such_table VALUES (1);")],
    )

    with pytest.raises(migrations.MigrationError):
        migrations.ensure_schema_current(db_path, backups_dir)

    assert db_path.read_bytes() == original_bytes, "失败迁移不得覆盖原库"
    assert "schema_migrations" not in table_names(db_path)
    assert len(list(backups_dir.glob("petrol_station_pre_v0_*.db"))) == 1, "失败前仍要保留备份"
    leftovers = [path.name for path in db_path.parent.iterdir()]
    assert leftovers == ["petrol_station.db"], "工作副本必须清理，不得残留"


def test_newer_database_version_is_rejected_without_changes(tmp_path):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    create_legacy_db(db_path)
    connection = sqlite3.connect(db_path)
    connection.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO schema_migrations(version, description, applied_at) VALUES (?, 'future', '2026-01-01')",
        (migrations.CURRENT_SCHEMA_VERSION + 1,),
    )
    connection.commit()
    connection.close()
    original_bytes = db_path.read_bytes()

    with pytest.raises(migrations.MigrationError):
        migrations.ensure_schema_current(db_path, backups_dir)

    assert db_path.read_bytes() == original_bytes
    assert not list(backups_dir.glob("*.db"))


def test_preexisting_foreign_key_violations_do_not_block_upgrade(tmp_path):
    """旧库本身带有的孤儿行不是迁移造成的，升级必须容忍并原样保留。"""
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute("PRAGMA foreign_keys = OFF")
    connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
    connection.execute(
        "CREATE TABLE child (id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL, "
        "FOREIGN KEY(parent_id) REFERENCES parent(id))"
    )
    connection.execute("INSERT INTO child(id, parent_id) VALUES (1, 999)")
    connection.commit()
    connection.close()

    applied = migrations.ensure_schema_current(db_path, backups_dir)

    assert applied == list(range(1, migrations.CURRENT_SCHEMA_VERSION + 1))
    connection = sqlite3.connect(db_path)
    try:
        assert connection.execute("SELECT parent_id FROM child").fetchone()[0] == 999
        assert len(connection.execute("PRAGMA foreign_key_check").fetchall()) == 1
    finally:
        connection.close()


def test_migration_introduced_foreign_key_violation_aborts(tmp_path, monkeypatch):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE parent (id INTEGER PRIMARY KEY)")
    connection.execute(
        "CREATE TABLE child (id INTEGER PRIMARY KEY, parent_id INTEGER NOT NULL, "
        "FOREIGN KEY(parent_id) REFERENCES parent(id))"
    )
    connection.commit()
    connection.close()
    original_bytes = db_path.read_bytes()
    broken = migrations.MIGRATIONS + [
        (99, "introduce violation", "INSERT INTO child(id, parent_id) VALUES (1, 999);")
    ]
    monkeypatch.setattr(migrations, "MIGRATIONS", broken)
    monkeypatch.setattr(migrations, "CURRENT_SCHEMA_VERSION", 99)

    with pytest.raises(migrations.MigrationError, match="新的外键违规"):
        migrations.ensure_schema_current(db_path, backups_dir)

    assert db_path.read_bytes() == original_bytes


def test_backup_name_carries_version_and_microsecond_timestamp(tmp_path):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    create_legacy_db(db_path)

    migrations.ensure_schema_current(db_path, backups_dir)

    (backup,) = list(backups_dir.glob("*.db"))
    stem = backup.name[: -len(".db")]
    prefix, _, timestamp = stem.partition("_pre_v0_")
    assert prefix == "petrol_station"
    assert len(timestamp) == len("20260731_120000_123456")
    assert timestamp.replace("_", "").isdigit()


def test_v5_upgrades_existing_report_tables_when_called_directly(tmp_path):
    db_path = tmp_path / "data" / "petrol_station.db"
    backups_dir = tmp_path / "backups"
    db_path.parent.mkdir(parents=True)
    connection = sqlite3.connect(db_path)
    connection.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    connection.executemany(
        "INSERT INTO schema_migrations VALUES (?, 'old', '2026-01-01')",
        [(version,) for version in range(1, 5)],
    )
    connection.execute("CREATE TABLE report_batches (id INTEGER PRIMARY KEY)")
    connection.execute("CREATE TABLE report_files (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()

    assert migrations.ensure_schema_current(db_path, backups_dir) == list(range(5, migrations.CURRENT_SCHEMA_VERSION + 1))

    connection = sqlite3.connect(db_path)
    try:
        batch_columns = {row[1] for row in connection.execute("PRAGMA table_info(report_batches)")}
        file_columns = {row[1] for row in connection.execute("PRAGMA table_info(report_files)")}
    finally:
        connection.close()
    assert {"status", "source_revision", "output_dir", "failure_reason", "completed_at"} <= batch_columns
    assert {"file_size", "file_sha256"} <= file_columns
