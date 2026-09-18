"""版本化数据库迁移：先一致备份，再在工作副本迁移，校验通过后原子替换。

旧库（无 schema_migrations 表）视为版本 0。升级流程：

1. 用 SQLite 在线备份 API 生成带来源版本号和微秒时间戳的一致备份；
2. 复制数据库为工作副本，在工作副本上按版本顺序执行迁移脚本；
3. 工作副本通过 integrity_check / foreign_key_check 后原子替换原库；
4. 任何失败都不触碰原库，仅清理工作副本并抛出 MigrationError。
"""

from __future__ import annotations

from datetime import datetime
import os
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

from .paths import application_root


CURRENT_SCHEMA_VERSION = 7

_MIGRATION_1_SECURITY_TABLES = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    description TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS station_pin_credentials (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    pin_hash TEXT NOT NULL DEFAULT '',
    salt TEXT NOT NULL DEFAULT '',
    iterations INTEGER NOT NULL DEFAULT 0,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT NOT NULL DEFAULT '',
    credential_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS security_audit_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    station_name TEXT NOT NULL DEFAULT '',
    customer_business_id TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    result TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_security_audit_created_at ON security_audit_events(created_at);
CREATE INDEX IF NOT EXISTS idx_security_audit_action ON security_audit_events(action);
"""

_MIGRATION_2_CUSTOMER_INTELLIGENCE = """
CREATE TABLE IF NOT EXISTS customer_daily_metrics (
    station_name TEXT NOT NULL,
    business_date TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    order_count INTEGER NOT NULL DEFAULT 0,
    paid_amount REAL NOT NULL DEFAULT 0,
    volume_liters REAL NOT NULL DEFAULT 0,
    max_order_amount REAL NOT NULL DEFAULT 0,
    first_payment_time TEXT NOT NULL DEFAULT '',
    last_payment_time TEXT NOT NULL DEFAULT '',
    latest_phone TEXT NOT NULL DEFAULT '',
    latest_card TEXT NOT NULL DEFAULT '',
    latest_plate TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (station_name, business_date, customer_id)
);
CREATE INDEX IF NOT EXISTS idx_customer_daily_metrics_station_customer
    ON customer_daily_metrics(station_name, customer_id, business_date);

CREATE TABLE IF NOT EXISTS customer_intelligence_state (
    station_name TEXT PRIMARY KEY,
    source_signature TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL DEFAULT ''
);
"""

_MIGRATION_3_REMOVE_LOCAL_PIN = """
DROP TABLE IF EXISTS station_pin_credentials;
DROP TABLE IF EXISTS security_audit_events;
"""

_MIGRATION_4_OBJECT_REVISIONS = """
CREATE TABLE IF NOT EXISTS object_revisions (
    station_name TEXT NOT NULL,
    business_date TEXT NOT NULL,
    object_key TEXT NOT NULL,
    revision INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (station_name, business_date, object_key)
);
"""

_MIGRATION_5_REPORT_GENERATION_LIFECYCLE = """
SELECT 1;
"""

_MIGRATION_6_CUSTOMER_FOLLOWUPS = """
CREATE TABLE IF NOT EXISTS customer_followups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_name TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    action_type TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    reminder_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_customer_followups_station_customer
    ON customer_followups(station_name, customer_id, id DESC);
"""

_MIGRATION_7_BUSINESS_FACT_REVISIONS = """
CREATE TABLE IF NOT EXISTS business_fact_revisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_name TEXT NOT NULL,
    business_date TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_key TEXT NOT NULL,
    revision INTEGER NOT NULL,
    action TEXT NOT NULL,
    source_id TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL DEFAULT '{}',
    actor TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_business_fact_revision_identity
    ON business_fact_revisions(station_name, business_date, object_type, object_key, revision);
CREATE INDEX IF NOT EXISTS idx_business_fact_revision_history
    ON business_fact_revisions(station_name, business_date, id DESC);
"""

# (目标版本, 描述, 在工作副本上执行的 SQL)
MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "安全能力：站长 PIN 凭据、安全审计事件、迁移版本表", _MIGRATION_1_SECURITY_TABLES),
    (2, "客户经营模型：按日增量客户聚合与同步状态", _MIGRATION_2_CUSTOMER_INTELLIGENCE),
    (3, "本地可信模式：移除站长 PIN 凭据与安全审计", _MIGRATION_3_REMOVE_LOCAL_PIN),
    (4, "并发编辑：对象级修订号（多标签丢失更新保护）", _MIGRATION_4_OBJECT_REVISIONS),
    (5, "报表生成：来源修订栅栏、生成状态、中断恢复与文件身份", _MIGRATION_5_REPORT_GENERATION_LIFECYCLE),
    (6, "客户运营：跟进、提醒与暂缓记录", _MIGRATION_6_CUSTOMER_FOLLOWUPS),
    (7, "业务追溯：人工补录与班报确认追加式修订链", _MIGRATION_7_BUSINESS_FACT_REVISIONS),
]


def _apply_version_specific_schema(connection: sqlite3.Connection, version: int) -> None:
    """Apply idempotent ALTERs that SQLite cannot express with IF EXISTS."""
    if version != 5:
        return
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
    }
    if "report_batches" in tables:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(report_batches)")}
        additions = {
            "status": "TEXT NOT NULL DEFAULT 'valid'",
            "source_revision": "INTEGER NOT NULL DEFAULT 0",
            "output_dir": "TEXT NOT NULL DEFAULT ''",
            "failure_reason": "TEXT NOT NULL DEFAULT ''",
            "completed_at": "TEXT NOT NULL DEFAULT ''",
        }
        for column, definition in additions.items():
            if column not in columns:
                connection.execute(f"ALTER TABLE report_batches ADD COLUMN {column} {definition}")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_report_batches_status ON report_batches(status)")
    if "report_files" in tables:
        columns = {row[1] for row in connection.execute("PRAGMA table_info(report_files)")}
        if "file_size" not in columns:
            connection.execute("ALTER TABLE report_files ADD COLUMN file_size INTEGER NOT NULL DEFAULT -1")
        if "file_sha256" not in columns:
            connection.execute("ALTER TABLE report_files ADD COLUMN file_sha256 TEXT NOT NULL DEFAULT ''")


class MigrationError(RuntimeError):
    """迁移失败；原数据库保持不变。"""


def _default_database_path() -> Path:
    return application_root() / "runtime" / "data" / "petrol_station.db"


def _default_backups_dir() -> Path:
    return application_root() / "runtime" / "backups"


def schema_version(connection: sqlite3.Connection) -> int:
    tables = {
        row[0]
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "schema_migrations" not in tables:
        return 0
    row = connection.execute("SELECT MAX(version) FROM schema_migrations").fetchone()
    return int(row[0] or 0)


def _backup_database(source_path: Path, from_version: int, backups_dir: Path) -> Path:
    """SQLite 在线备份 API 生成一致快照，文件名带来源版本和微秒时间戳。"""
    backups_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    target = backups_dir / f"{source_path.stem}_pre_v{from_version}_{timestamp}.db"
    source = sqlite3.connect(source_path)
    try:
        destination = sqlite3.connect(target)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()
    return target


def backup_before_upgrade(db_path: Path, from_version: int, backups_dir: Path) -> Path:
    """在应用任何基础结构写入之前，对现有库做一致备份。

    供 `database.init_database` 在真实启动入口调用：版本化迁移与基础结构
    修复共用同一份升级前快照，避免“备份晚于结构写入”。
    """
    if not Path(db_path).exists():
        raise MigrationError("数据库文件不存在，无法创建升级前备份。")
    return _backup_database(Path(db_path), from_version, Path(backups_dir))


def _foreign_key_violations(connection: sqlite3.Connection) -> set:
    return {
        tuple(str(value) for value in row)
        for row in connection.execute("PRAGMA foreign_key_check").fetchall()
    }


def _check_work_copy(connection: sqlite3.Connection, baseline_violations: set) -> None:
    """迁移不得引入新的外键违规；旧库本身已有的违规原样保留。

    真实客户库可能带有历史遗留的孤儿行（如 report_batches 引用已清理的
    upload_batches）。这些违规不是本次迁移造成的，若一律拒绝升级，客户将
    永远无法启动新版本——因此只把“迁移新增违规”作为硬失败，历史违规
    保持原样并在日志中可见。
    """
    integrity = connection.execute("PRAGMA integrity_check").fetchone()
    if not integrity or str(integrity[0]).lower() != "ok":
        raise MigrationError(f"工作副本完整性校验失败：{integrity[0] if integrity else '无结果'}")
    new_violations = _foreign_key_violations(connection) - baseline_violations
    if new_violations:
        raise MigrationError(f"迁移引入了 {len(new_violations)} 条新的外键违规，已中止")


def ensure_schema_current(
    db_path: Path | None = None,
    backups_dir: Path | None = None,
    *,
    skip_backup: bool = False,
) -> list[int]:
    """把数据库升级到 CURRENT_SCHEMA_VERSION，返回本次应用的版本列表（已最新时为 []）。

    `skip_backup=True` 供调用方已持有升级前一致备份时使用（见
    `backup_before_upgrade`），避免在基础结构写入之后重复生成“过晚”的备份。
    """
    db_path = Path(db_path) if db_path is not None else _default_database_path()
    backups_dir = Path(backups_dir) if backups_dir is not None else _default_backups_dir()
    if not db_path.exists():
        return []

    connection = sqlite3.connect(db_path)
    try:
        from_version = schema_version(connection)
        baseline_violations = _foreign_key_violations(connection)
    finally:
        connection.close()
    if from_version > CURRENT_SCHEMA_VERSION:
        raise MigrationError(
            f"数据库版本 v{from_version} 高于本程序支持的 v{CURRENT_SCHEMA_VERSION}，"
            "请使用更新版本的程序打开，已保持原库不变。"
        )
    pending = [step for step in MIGRATIONS if step[0] > from_version]
    if not pending:
        return []

    if not skip_backup:
        _backup_database(db_path, from_version, backups_dir)

    work_path = db_path.with_name(f".{db_path.stem}.migrate_{uuid4().hex}.db")
    try:
        shutil.copy2(db_path, work_path)
        connection = sqlite3.connect(work_path)
        applied: list[int] = []
        try:
            for version, description, script in sorted(pending, key=lambda step: step[0]):
                connection.executescript(script)
                _apply_version_specific_schema(connection, version)
                connection.execute(
                    "INSERT INTO schema_migrations(version, description, applied_at) VALUES (?, ?, ?)",
                    (version, description, datetime.now().isoformat(timespec="microseconds")),
                )
                applied.append(version)
            _check_work_copy(connection, baseline_violations)
            connection.commit()
        finally:
            connection.close()
        os.replace(work_path, db_path)
        return applied
    except MigrationError:
        raise
    except Exception as exc:
        raise MigrationError(f"数据库迁移失败，原库保持不变：{exc}") from exc
    finally:
        if work_path.exists():
            work_path.unlink()
