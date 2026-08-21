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


CURRENT_SCHEMA_VERSION = 3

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

# (目标版本, 描述, 在工作副本上执行的 SQL)
MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "安全能力：站长 PIN 凭据、安全审计事件、迁移版本表", _MIGRATION_1_SECURITY_TABLES),
    (2, "客户经营模型：按日增量客户聚合与同步状态", _MIGRATION_2_CUSTOMER_INTELLIGENCE),
    (3, "本地可信模式：移除站长 PIN 凭据与安全审计", _MIGRATION_3_REMOVE_LOCAL_PIN),
]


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


def ensure_schema_current(db_path: Path | None = None, backups_dir: Path | None = None) -> list[int]:
    """把数据库升级到 CURRENT_SCHEMA_VERSION，返回本次应用的版本列表（已最新时为 []）。"""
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

    _backup_database(db_path, from_version, backups_dir)

    work_path = db_path.with_name(f".{db_path.stem}.migrate_{uuid4().hex}.db")
    try:
        shutil.copy2(db_path, work_path)
        connection = sqlite3.connect(work_path)
        applied: list[int] = []
        try:
            for version, description, script in sorted(pending, key=lambda step: step[0]):
                connection.executescript(script)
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
