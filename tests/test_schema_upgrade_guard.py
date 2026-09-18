"""F08：真实初始化入口对“更高版本数据库”必须只读拒绝，不得先写库。

既有 `test_database_migrations.py` 只测 `migrations.ensure_schema_current` 函数；
本文件测真实启动入口 `database.init_database()`（经 `ensure_runtime_dirs()` 被每个
请求触发），防止“高版本拒绝发生在写库之后”。
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys

import pytest

from petrol_station_app import database, migrations


def _table_names(db_path) -> set[str]:
    connection = sqlite3.connect(db_path)
    try:
        rows = connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        return {row[0] for row in rows}
    finally:
        connection.close()


def _create_future_version_db(db_path) -> None:
    """只含 schema_migrations(version=999) 与一张原始表的高版本库。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute(
        "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY, description TEXT NOT NULL, applied_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO schema_migrations(version, description, applied_at) VALUES (?, 'future', '2026-01-01')",
        (migrations.CURRENT_SCHEMA_VERSION + 900,),
    )
    connection.execute("CREATE TABLE keep_me (id INTEGER PRIMARY KEY, note TEXT NOT NULL)")
    connection.execute("INSERT INTO keep_me(note) VALUES ('原始数据')")
    connection.commit()
    connection.close()


def test_real_init_rejects_future_db_without_creating_tables(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_future_version_db(db_path)
    before_bytes = db_path.read_bytes()
    before_tables = _table_names(db_path)

    with pytest.raises(migrations.MigrationError):
        database.init_database()

    assert db_path.read_bytes() == before_bytes, "高版本拒绝不得改写原库文件"
    after_tables = _table_names(db_path)
    assert after_tables == before_tables, "高版本拒绝不得创建业务表"
    assert "upload_batches" not in after_tables
    assert "business_days" not in after_tables
    # 原始数据保持可读
    connection = sqlite3.connect(db_path)
    try:
        assert connection.execute("SELECT note FROM keep_me").fetchone()[0] == "原始数据"
    finally:
        connection.close()


def _create_legacy_db(db_path) -> None:
    """无 schema_migrations 的旧库：只有一张业务表。"""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path)
    connection.execute("CREATE TABLE sample (id INTEGER PRIMARY KEY, name TEXT NOT NULL)")
    connection.execute("INSERT INTO sample(name) VALUES ('原始数据')")
    connection.commit()
    connection.close()


def test_real_init_upgrade_backup_precedes_base_schema(tmp_path, monkeypatch):
    """真实入口升级旧库时，升级前备份必须是“未加基础表”的原库快照。"""
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)

    database.init_database()

    backups = list((tmp_path / "runtime" / "backups").glob("petrol_station_pre_v0_*.db"))
    assert len(backups) == 1, "真实入口必须生成且只生成一份升级前备份"
    backup_tables = _table_names(backups[0])
    assert backup_tables == {"sample"}, "升级前备份必须与升级前原库的表集合一致"
    # 原库已升级到当前版本
    connection = sqlite3.connect(db_path)
    try:
        assert migrations.schema_version(connection) == migrations.CURRENT_SCHEMA_VERSION
        assert connection.execute("SELECT name FROM sample").fetchone()[0] == "原始数据"
        assert "upload_batches" in _table_names(db_path)
    finally:
        connection.close()


def test_real_init_later_upgrade_failure_does_not_modify_original(tmp_path, monkeypatch):
    """基础表已在工作副本上写入后，后续迁移失败仍不得触碰原库。"""
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)
    before_bytes = db_path.read_bytes()
    before_tables = _table_names(db_path)

    def fail_after_base(work_path, backups_path, *, skip_backup=False):
        assert work_path != db_path
        assert "upload_batches" in _table_names(work_path), "基础结构应只写入工作副本"
        assert skip_backup is True
        raise migrations.MigrationError("注入的后续迁移失败")

    monkeypatch.setattr(migrations, "ensure_schema_current", fail_after_base)
    with pytest.raises(migrations.MigrationError, match="后续迁移失败"):
        database.init_database()

    assert db_path.read_bytes() == before_bytes
    assert _table_names(db_path) == before_tables == {"sample"}
    assert not list(db_path.parent.glob(".petrol_station.initialize_*.db"))


def test_two_processes_init_serially_without_corruption(tmp_path, monkeypatch):
    """两个进程同时真实初始化同一 HOME，必须串行、无并行迁移、无损坏。"""
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)
    code = (
        "import os;"
        "from petrol_station_app import database;"
        "database.init_database();"
        "print('ok')"
    )
    env = {**os.environ, "PETROL_STATION_HOME": str(tmp_path)}
    project_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
    env["PYTHONPATH"] = project_src + os.pathsep + env.get("PYTHONPATH", "")
    processes = [
        subprocess.Popen(
            [sys.executable, "-c", code],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        for _ in range(2)
    ]
    outputs = [process.communicate() for process in processes]
    for process, (stdout, stderr) in zip(processes, outputs):
        assert process.returncode == 0, f"初始化失败：{stderr}"
        assert "ok" in stdout

    connection = sqlite3.connect(db_path)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        assert str(integrity).lower() == "ok"
        assert migrations.schema_version(connection) == migrations.CURRENT_SCHEMA_VERSION
    finally:
        connection.close()
    backups = list((tmp_path / "runtime" / "backups").glob("petrol_station_pre_v0_*.db"))
    assert len(backups) == 1, "只有抢到锁并执行迁移的进程创建升级前备份"
