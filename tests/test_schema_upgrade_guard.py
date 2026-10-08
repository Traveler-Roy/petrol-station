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


def test_verify_replaced_database_rejects_unchanged_version(tmp_path):
    """真实升级参数（v0 → 期望 CURRENT）：替换后仍为 v0 必须失败。"""
    db_path = tmp_path / "unchanged.db"
    _create_legacy_db(db_path)

    with pytest.raises(migrations.MigrationError, match="版本不符"):
        migrations.verify_replaced_database(db_path, migrations.CURRENT_SCHEMA_VERSION)


def test_real_init_failure_after_replace_does_not_claim_original_unchanged(tmp_path, monkeypatch):
    """替换后新库无法重新打开：错误必须如实描述（不得声称“原库保持不变”）。"""
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)

    replaced = {"done": False}
    real_replace = os.replace

    def tracking_replace(source, target):
        real_replace(source, target)
        if str(target) == str(db_path):
            replaced["done"] = True

    real_connect = sqlite3.connect

    def failing_connect(target, *args, **kwargs):
        if replaced["done"] and str(target) == str(db_path):
            raise sqlite3.DatabaseError("injected post-replace open failure")
        return real_connect(target, *args, **kwargs)

    monkeypatch.setattr(database.os, "replace", tracking_replace)
    monkeypatch.setattr(sqlite3, "connect", failing_connect)

    with pytest.raises(migrations.MigrationError) as captured:
        database.init_database()

    message = str(captured.value)
    assert "原库保持不变" not in message, "替换已发生，错误描述不得声称原库未动"
    assert "升级前备份" in message, "错误必须给出可执行的恢复指引"


def test_ensure_schema_current_fails_when_wal_cleanup_fails(tmp_path, monkeypatch):
    """-wal/-shm 清理失败不得静默当作升级成功（注入清理失败）。"""
    db_path = tmp_path / "cleanup-failure.db"
    _create_legacy_db(db_path)

    def blocked_cleanup(path):
        return [str(path) + "-wal"]

    monkeypatch.setattr(migrations, "remove_stale_wal_siblings", blocked_cleanup)

    with pytest.raises(migrations.MigrationError, match="无法清理旧日志残留"):
        migrations.ensure_schema_current(db_path, tmp_path / "backups")
    backups = list((tmp_path / "backups").glob("cleanup-failure_pre_v0_*.db"))
    assert len(backups) == 1, "清理失败时升级前备份必须已存在，便于恢复"


def test_real_init_fails_when_wal_cleanup_fails(tmp_path, monkeypatch):
    """真实启动入口同样不得报告成功（注入清理失败）。"""
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)

    def blocked_cleanup(path):
        return [str(path) + "-shm"]

    monkeypatch.setattr(migrations, "remove_stale_wal_siblings", blocked_cleanup)

    with pytest.raises(migrations.MigrationError, match="无法清理旧日志残留"):
        database.init_database()


def test_real_init_upgrade_includes_committed_wal_frames(tmp_path, monkeypatch):
    """WAL 旧库：已提交但尚未 checkpoint 的写入必须进入升级工作副本。

    打开 WAL 连接期间主文件可能不含最近提交；若用 shutil.copy2 复制主文件，
    升级会“成功”但实际停留在旧快照。真实入口必须用一致快照建立工作副本。
    """
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    db_path = tmp_path / "runtime" / "data" / "petrol_station.db"
    _create_legacy_db(db_path)

    connection = sqlite3.connect(db_path)
    assert connection.execute("PRAGMA journal_mode=WAL").fetchone()[0] == "wal"
    connection.execute("INSERT INTO sample(name) VALUES ('WAL 中已提交')")
    connection.commit()
    try:
        # 连接保持打开：已提交内容可能仍只存在于 -wal 文件。
        database.init_database()
    finally:
        connection.close()

    connection = sqlite3.connect(db_path)
    try:
        assert migrations.schema_version(connection) == migrations.CURRENT_SCHEMA_VERSION
        names = {row[0] for row in connection.execute("SELECT name FROM sample")}
        assert names == {"原始数据", "WAL 中已提交"}, "WAL 中已提交写入必须进入升级后的库"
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


def test_program_supporting_v15_rejects_activated_v16_before_business_write(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    database.ensure_runtime_dirs()
    db_path = tmp_path / "runtime/data/petrol_station.db"
    with sqlite3.connect(db_path) as connection:
        assert migrations.schema_version(connection) == 16
        connection.execute("CREATE TABLE preserved_source(note TEXT NOT NULL)")
        connection.execute("INSERT INTO preserved_source VALUES ('schema16 原始资料')")
    before = db_path.read_bytes()
    before_tables = _table_names(db_path)
    # A separate process has no cached successful init. Its supported maximum
    # matches the actual prior executable; a business write follows init and
    # must be unreachable when the database has already activated v16.
    code = """
import sys
from petrol_station_app import database, migrations
migrations.CURRENT_SCHEMA_VERSION = 15
migrations.MIGRATIONS = [step for step in migrations.MIGRATIONS if step[0] <= 15]
try:
    database.init_database()
except migrations.MigrationError as exc:
    print(str(exc))
    sys.exit(42)
with database.connect() as connection:
    connection.execute("INSERT INTO preserved_source VALUES ('旧程序非法写入')")
sys.exit(0)
"""
    project_src = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=30,
        env={**os.environ, "PETROL_STATION_HOME": str(tmp_path), "PYTHONPATH": project_src},
    )
    assert result.returncode == 42, result.stderr
    assert "数据库版本 v16 高于本程序支持的 v15" in result.stdout
    assert db_path.read_bytes() == before
    assert _table_names(db_path) == before_tables
    with sqlite3.connect(db_path) as connection:
        assert connection.execute("SELECT note FROM preserved_source").fetchall() == [("schema16 原始资料",)]
    assert not list((tmp_path / "runtime/backups/full").glob("pre_upgrade_*"))


def test_activation_rules_do_not_reuse_pre_v16_analysis_cache(tmp_path, monkeypatch):
    from petrol_station_app import analytics_cache

    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    database.ensure_runtime_dirs()
    station = "盈曦建北加油站"
    analytics_cache.clear_cache()
    calls = []

    def build(_station, _cutoff):
        calls.append(analytics_cache.ANALYTICS_RULES_VERSION)
        return {"rule_version": analytics_cache.ANALYTICS_RULES_VERSION}

    try:
        signature = analytics_cache.revision_signature(station)
        old_rules = "v2-rules-4-schema12-identities"
        with monkeypatch.context() as old_program:
            old_program.setattr(analytics_cache, "ANALYTICS_RULES_VERSION", old_rules)
            old = analytics_cache.load_analytics_v2(station, "2026-08-01", build)
            assert analytics_cache.load_analytics_v2(station, "2026-08-01", build) is old
        assert analytics_cache.ANALYTICS_RULES_VERSION != old_rules
        rebuilt = analytics_cache.load_analytics_v2(station, "2026-08-01", build)
        assert rebuilt["rule_version"] == analytics_cache.ANALYTICS_RULES_VERSION
        assert rebuilt is not old
        assert len(calls) == 2
        assert analytics_cache.load_analytics_v2(station, "2026-08-01", build) is rebuilt
        assert analytics_cache.revision_signature(station) == signature
    finally:
        analytics_cache.clear_cache()
