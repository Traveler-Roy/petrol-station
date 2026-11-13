"""版本化数据库迁移：先一致备份，再在工作副本迁移，校验通过后原子替换。

旧库（无 schema_migrations 表）视为版本 0。升级流程：

1. 用 SQLite 在线备份 API 生成带来源版本号和微秒时间戳的一致备份；
2. 复制数据库为工作副本，在工作副本上按版本顺序执行迁移脚本；
3. 工作副本通过 integrity_check / foreign_key_check 后原子替换原库；
4. 任何失败都不触碰原库，仅清理工作副本并抛出 MigrationError。
"""

from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
from uuid import uuid4

from .paths import application_root
from .station_configuration import validate_station_settings


CURRENT_SCHEMA_VERSION = 18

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

_MIGRATION_8_STATION_CONFIGURATION_NORMALIZATION = """
CREATE TABLE IF NOT EXISTS stations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_name TEXT NOT NULL UNIQUE CHECK (length(trim(station_name)) > 0),
    display_order INTEGER NOT NULL DEFAULT 0 CHECK (display_order >= 0),
    retired_at TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_stations_display_order ON stations(retired_at, display_order, id);

CREATE TABLE IF NOT EXISTS application_preferences (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    active_station_id INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    FOREIGN KEY(active_station_id) REFERENCES stations(id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS station_config_versions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id INTEGER NOT NULL,
    version_no INTEGER NOT NULL CHECK (version_no > 0),
    effective_at TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'published' CHECK (status IN ('published', 'retired')),
    UNIQUE(station_id, version_no),
    UNIQUE(station_id, effective_at),
    FOREIGN KEY(station_id) REFERENCES stations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_station_config_versions_effective
    ON station_config_versions(station_id, effective_at DESC, version_no DESC);

CREATE TABLE IF NOT EXISTS station_business_rules (
    config_version_id INTEGER PRIMARY KEY,
    business_day_boundary TEXT NOT NULL CHECK (length(business_day_boundary) = 5),
    tank_difference_liters REAL NOT NULL CHECK (tank_difference_liters >= 0),
    FOREIGN KEY(config_version_id) REFERENCES station_config_versions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS station_fuel_parameters (
    config_version_id INTEGER NOT NULL,
    oil TEXT NOT NULL CHECK (length(trim(oil)) > 0),
    density REAL NOT NULL CHECK (density > 0),
    PRIMARY KEY(config_version_id, oil),
    FOREIGN KEY(config_version_id) REFERENCES station_config_versions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS station_gun_mappings (
    config_version_id INTEGER NOT NULL,
    gun_no INTEGER NOT NULL CHECK (gun_no > 0),
    oil TEXT NOT NULL CHECK (length(trim(oil)) > 0),
    PRIMARY KEY(config_version_id, gun_no),
    FOREIGN KEY(config_version_id) REFERENCES station_config_versions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS station_tank_mappings (
    config_version_id INTEGER NOT NULL,
    tank_no INTEGER NOT NULL CHECK (tank_no > 0),
    oil TEXT NOT NULL CHECK (length(trim(oil)) > 0),
    PRIMARY KEY(config_version_id, tank_no, oil),
    FOREIGN KEY(config_version_id) REFERENCES station_config_versions(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS station_payment_mappings (
    config_version_id INTEGER NOT NULL,
    source_keyword TEXT NOT NULL CHECK (length(trim(source_keyword)) > 0),
    payment_method TEXT NOT NULL CHECK (length(trim(payment_method)) > 0),
    PRIMARY KEY(config_version_id, source_keyword),
    FOREIGN KEY(config_version_id) REFERENCES station_config_versions(id) ON DELETE CASCADE
);
"""

# The column itself is added by the idempotent helper below: SQLite's ALTER
# TABLE support is deliberately kept compatible with the project's Win7/Python
# runtime.  The helper also binds pre-v9 batches to the version that was in
# force when each batch was created.
_MIGRATION_9_REPORT_CONFIGURATION_BINDING = """
SELECT 1;
"""

_MIGRATION_10_CONFIGURATION_REVISION = """
CREATE TABLE IF NOT EXISTS configuration_revision (
    id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO configuration_revision VALUES (1, 0);
""" + "\n".join(
    f"CREATE TRIGGER IF NOT EXISTS config_revision_{table}_{event.lower()} AFTER {event} ON {table} "
    "BEGIN UPDATE configuration_revision SET revision = revision + 1 WHERE id = 1; END;"
    for table in (
        "stations", "application_preferences", "station_config_versions",
        "station_business_rules", "station_fuel_parameters", "station_gun_mappings",
        "station_tank_mappings", "station_payment_mappings",
    )
    for event in ("INSERT", "UPDATE", "DELETE")
)

# (目标版本, 描述, 在工作副本上执行的 SQL)
from .history_protection_repository import SCHEMA as HISTORY_PROTECTION_SCHEMA

MIGRATIONS: list[tuple[int, str, str]] = [
    (1, "安全能力：站长 PIN 凭据、安全审计事件、迁移版本表", _MIGRATION_1_SECURITY_TABLES),
    (2, "客户经营模型：按日增量客户聚合与同步状态", _MIGRATION_2_CUSTOMER_INTELLIGENCE),
    (3, "本地可信模式：移除站长 PIN 凭据与安全审计", _MIGRATION_3_REMOVE_LOCAL_PIN),
    (4, "并发编辑：对象级修订号（多标签丢失更新保护）", _MIGRATION_4_OBJECT_REVISIONS),
    (5, "报表生成：来源修订栅栏、生成状态、中断恢复与文件身份", _MIGRATION_5_REPORT_GENERATION_LIFECYCLE),
    (6, "客户运营：跟进、提醒与暂缓记录", _MIGRATION_6_CUSTOMER_FOLLOWUPS),
    (7, "业务追溯：人工补录与班报确认追加式修订链", _MIGRATION_7_BUSINESS_FACT_REVISIONS),
    (8, "站点配置：站点隔离、版本化业务规则与生效时间", _MIGRATION_8_STATION_CONFIGURATION_NORMALIZATION),
    (9, "报表追溯：绑定生成时站点配置版本并在读取时校验", _MIGRATION_9_REPORT_CONFIGURATION_BINDING),
    (10, "配置并发保护：目录、偏好及业务配置统一修订号", _MIGRATION_10_CONFIGURATION_REVISION),
    (11, "财务规则身份：旧报表保留、派生指标重建", "SELECT 1;"),
    (12, "客户组合身份与旧跟进保守关联", "SELECT 1;"),
    (13, "确认财务事实、稳定渠道及实际退款事件", "SELECT 1;"),
    (14, "未归日退款来源待确认队列", "SELECT 1;"),
    (15, "月度目标与班组生效映射", "SELECT 1;"),
    (16, "报表正式与参考用途登记", "SELECT 1;"),
    (17, "本机全部站点历史数据修改保护", HISTORY_PROTECTION_SCHEMA),
    (18, "报表原子保存回执", """
CREATE TABLE IF NOT EXISTS report_save_receipts (
 station TEXT NOT NULL, day TEXT NOT NULL, request_id TEXT NOT NULL,
 digest TEXT NOT NULL, response TEXT NOT NULL,
 PRIMARY KEY(station,day,request_id)
);
"""),
]


def _apply_version_specific_schema(connection: sqlite3.Connection, version: int) -> None:
    """Apply idempotent ALTERs that SQLite cannot express with IF EXISTS."""
    if version == 16:
        columns = {row[1] for row in connection.execute('PRAGMA table_info(report_batches)')}
        if columns and 'report_mode' not in columns:
            connection.execute("ALTER TABLE report_batches ADD COLUMN report_mode TEXT NOT NULL DEFAULT 'legacy_unverified' CHECK(report_mode IN ('formal','preview','legacy_unverified'))")
        return
    if version == 15:
        from .analysis_configuration_repository import AnalysisConfigurationRepository
        AnalysisConfigurationRepository(connection).install()
        return
    if version == 14:
        from .refund_import_repository import install_pending_refund_schema
        install_pending_refund_schema(connection)
        return
    if version == 13:
        from .financial_fact_repository import install_financial_schema
        install_financial_schema(connection)
        return
    if version == 12:
        from .customer_identity_repository import IDENTITY_SCHEMA, CustomerIdentityRepository
        connection.executescript(IDENTITY_SCHEMA)
        columns = {row[1] for row in connection.execute("PRAGMA table_info(customer_followups)")}
        if "customer_key" not in columns:
            connection.execute("ALTER TABLE customer_followups ADD COLUMN customer_key TEXT REFERENCES customer_identities(customer_key)")
        if "identity_status" not in columns:
            connection.execute("ALTER TABLE customer_followups ADD COLUMN identity_status TEXT NOT NULL DEFAULT 'pending_confirmation'")
        if "identity_revision" not in columns:
            connection.execute("ALTER TABLE customer_followups ADD COLUMN identity_revision INTEGER NOT NULL DEFAULT 0")
        CustomerIdentityRepository(connection).backfill()
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for table in ("customer_daily_metrics", "customer_intelligence_state"):
            if table in tables:
                connection.execute(f"DELETE FROM {table}")
        return
    if version == 11:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "report_batches" in tables:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(report_batches)")}
            if "financial_rule_version" not in columns:
                connection.execute(
                    "ALTER TABLE report_batches ADD COLUMN financial_rule_version TEXT NOT NULL DEFAULT 'orders-v1'"
                )
            if "needs_regeneration" in columns:
                connection.execute("UPDATE report_batches SET needs_regeneration = 1")
        # These are disposable projections; original orders and followups are
        # deliberately untouched. Empty state forces rebuilding on next read.
        for table in ("customer_daily_metrics", "customer_intelligence_state"):
            if table in tables:
                connection.execute(f"DELETE FROM {table}")
        return
    if version == 8:
        _backfill_legacy_station_settings(connection)
        return
    if version == 9:
        _add_station_retirement_column(connection)
        _bind_report_batches_to_config_versions(connection)
        return
    if version == 10:
        if connection.execute("SELECT 1 FROM stations LIMIT 1").fetchone() is None:
            _backfill_legacy_station_settings(connection, initialize_empty=True)
        return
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


def _legacy_created_at(value: object) -> str:
    """Use an existing valid update timestamp for auditability, otherwise now."""
    candidate = str(value or "").strip().replace("T", " ")
    try:
        return datetime.strptime(candidate, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _backfill_legacy_station_settings(connection: sqlite3.Connection, initialize_empty: bool = False) -> None:
    """Populate v8 tables from the single retained legacy JSON row.

    The legacy JSON had no history. Its one value therefore becomes version 1
    effective at the earliest representable application timestamp, preserving
    the pre-upgrade result for every historical lookup. The old table is not
    changed or removed, so this is safe to rerun and leaves a rollback record.
    """
    has_legacy_table = connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'station_settings'"
    ).fetchone()
    if not has_legacy_table and not initialize_empty:
        return
    row = connection.execute(
        "SELECT payload_json, updated_at FROM station_settings WHERE id = 1"
    ).fetchone() if has_legacy_table else None
    if row is None and not initialize_empty:
        return
    if row is None:
        row = ("{}", datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    try:
        settings = validate_station_settings(json.loads(str(row[0])))
    except (json.JSONDecodeError, TypeError, ValueError):
        settings = validate_station_settings({})
    created_at = _legacy_created_at(row[1])
    station_ids: dict[str, int] = {}
    for index, station_name in enumerate(settings["stations"]):
        connection.execute(
            """
            INSERT OR IGNORE INTO stations(station_name, display_order, created_at)
            VALUES (?, ?, ?)
            """,
            (station_name, index, created_at),
        )
        station = connection.execute(
            "SELECT id FROM stations WHERE station_name = ?", (station_name,)
        ).fetchone()
        if station is None:
            raise MigrationError("站点配置回填后无法读取站点。")
        station_id = int(station[0])
        station_ids[station_name] = station_id
        existing = connection.execute(
            "SELECT id FROM station_config_versions WHERE station_id = ? AND version_no = 1",
            (station_id,),
        ).fetchone()
        if existing is not None:
            continue
        cursor = connection.execute(
            """
            INSERT INTO station_config_versions(station_id, version_no, effective_at, created_at, status)
            VALUES (?, 1, '0001-01-01 00:00:00', ?, 'published')
            """,
            (station_id, created_at),
        )
        version_id = int(cursor.lastrowid)
        connection.execute(
            """
            INSERT INTO station_business_rules(config_version_id, business_day_boundary, tank_difference_liters)
            VALUES (?, ?, ?)
            """,
            (
                version_id,
                settings["business_day_boundary"],
                float(settings["thresholds"]["tank_difference_liters"]),
            ),
        )
        connection.executemany(
            "INSERT INTO station_fuel_parameters(config_version_id, oil, density) VALUES (?, ?, ?)",
            [(version_id, oil, float(density)) for oil, density in settings["density"].items()],
        )
        connection.executemany(
            "INSERT INTO station_gun_mappings(config_version_id, gun_no, oil) VALUES (?, ?, ?)",
            [(version_id, int(item["gun_no"]), item["oil"]) for item in settings["gun_map"]],
        )
        connection.executemany(
            "INSERT INTO station_tank_mappings(config_version_id, tank_no, oil) VALUES (?, ?, ?)",
            [(version_id, int(item["tank_no"]), item["oil"]) for item in settings["tank_map"]],
        )
        connection.executemany(
            """
            INSERT INTO station_payment_mappings(config_version_id, source_keyword, payment_method)
            VALUES (?, ?, ?)
            """,
            [(version_id, keyword, payment) for keyword, payment in settings["payment_mapping"].items()],
        )
    active_id = station_ids.get(settings["active_station"])
    if active_id is None:
        raise MigrationError("站点配置回填后缺少活动站点。")
    connection.execute(
        """
        INSERT OR IGNORE INTO application_preferences(id, active_station_id, updated_at)
        VALUES (1, ?, ?)
        """,
        (active_id, created_at),
    )


def _bind_report_batches_to_config_versions(connection: sqlite3.Connection) -> None:
    """Bind a report batch to the version effective when it was generated.

    Scheduled configuration versions need no timer: readers compare this
    immutable binding with the version effective *now*.  Existing batch rows
    are backfilled from their creation timestamp, which is the closest durable
    generation-time fence available before v9.  Unknown legacy free-text
    stations remain NULL and retain their pre-normalization fallback behavior.
    """
    tables = {
        str(row[0])
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "report_batches" not in tables:
        return
    columns = {
        str(row[1]) for row in connection.execute("PRAGMA table_info(report_batches)").fetchall()
    }
    if "station_config_version_id" not in columns:
        connection.execute("ALTER TABLE report_batches ADD COLUMN station_config_version_id INTEGER")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_report_batches_station_config_version "
        "ON report_batches(station_config_version_id)"
    )
    # A very old partially-created report table can be migrated directly by
    # tests/repair tools before its station columns exist.  Keep that upgrade
    # path valid; such rows cannot be safely bound until the required durable
    # timestamps and station identity are present.
    if not {"stations", "station_config_versions"} <= tables or not {"station_name", "created_at"} <= columns:
        return
    connection.execute(
        """
        UPDATE report_batches
        SET station_config_version_id = (
            SELECT version.id
            FROM stations station
            JOIN station_config_versions version ON version.station_id = station.id
            WHERE station.station_name = report_batches.station_name
              AND version.status = 'published'
              AND version.effective_at <= report_batches.created_at
            ORDER BY version.effective_at DESC, version.version_no DESC
            LIMIT 1
        )
        WHERE station_config_version_id IS NULL
        """
    )


def _add_station_retirement_column(connection: sqlite3.Connection) -> None:
    """Keep compatibility directory updates from cascading configuration history.

    A legacy full-settings payload has historically represented a complete
    station list. An omitted station is therefore soft-retired rather than
    deleted; re-adding the same name restores its existing typed versions.
    """
    tables = {
        str(row[0])
        for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    }
    if "stations" not in tables:
        return
    columns = {str(row[1]) for row in connection.execute("PRAGMA table_info(stations)").fetchall()}
    if "retired_at" not in columns:
        connection.execute("ALTER TABLE stations ADD COLUMN retired_at TEXT NOT NULL DEFAULT ''")
    connection.execute(
        "CREATE INDEX IF NOT EXISTS idx_stations_display_order "
        "ON stations(retired_at, display_order, id)"
    )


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
    consistent_snapshot(source_path, target)
    return target


def consistent_snapshot(source_path: Path, target_path: Path) -> None:
    """用 SQLite 在线备份 API 建立一致快照，包含 -wal 中已提交的内容。

    绝不能改用 shutil.copy2 复制主文件：WAL 模式下最近提交可能仍只在
    -wal 文件里，复制主文件会静默丢失这些写入，导致升级后的库版本与
    数据不一致（升级“成功”但内容停在旧快照）。
    """
    source = sqlite3.connect(source_path)
    try:
        destination = sqlite3.connect(target_path)
        try:
            source.backup(destination)
        finally:
            destination.close()
    finally:
        source.close()


def use_delete_journal_mode(db_path: Path) -> None:
    """把升级工作副本规范化为 delete 日志模式。

    备份 API 会继承源库的 WAL 文件头；若直接原子替换，目录中旧代次残留的
    -wal/-shm 会让后续打开新库时报“database disk image is malformed”。
    delete 模式是本程序一直使用的配置，打开时不会读取 -wal/-shm 残留。
    """
    connection = sqlite3.connect(db_path)
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
    finally:
        connection.close()


def remove_stale_wal_siblings(db_path: Path) -> list[str]:
    """原子替换数据库文件后，清理旧代次残留的 -wal/-shm。

    被替换文件的旧连接可能仍持有这些目录项（POSIX 下删除目录项不影响已打开的
    句柄）；本程序使用的 SQLite 版本打开新文件时探测到旧 -shm 会报
    “database disk image is malformed”。返回清理失败的文件名列表，由调用方
    决定是否中止升级，不得静默当作成功。
    """
    failures = []
    for suffix in ("-wal", "-shm"):
        name = str(db_path) + suffix
        try:
            Path(name).unlink(missing_ok=True)
        except OSError:
            failures.append(name)
    return failures


def verify_replaced_database(db_path: Path, expected_version: int) -> None:
    """原子替换后重新打开新库做最终校验：能打开、结构完整、版本达标。

    清理残留 -wal/-shm 失败会让下次打开新库报“database disk image is
    malformed”，且此时原库已被替换；任何最终校验失败都必须升级为显式
    MigrationError，并提示从升级前备份恢复——不得由外层包装成“原库保持
    不变”（替换已发生，该描述失真）。
    """
    try:
        connection = sqlite3.connect(db_path)
        try:
            integrity = connection.execute("PRAGMA integrity_check").fetchone()
            if not integrity or str(integrity[0]).lower() != "ok":
                raise MigrationError(
                    f"升级后数据库已替换但完整性校验失败：{integrity[0] if integrity else '无结果'}；"
                    "请勿直接重试启动，请从 backups 目录的升级前备份恢复。"
                )
            to_version = schema_version(connection)
        finally:
            connection.close()
    except sqlite3.Error as exc:
        raise MigrationError(
            f"升级后数据库已替换但最终校验无法完成（{exc}）；"
            "请勿直接重试启动，请从 backups 目录的升级前备份恢复。"
        ) from exc
    if to_version != expected_version:
        raise MigrationError(
            f"升级后数据库已替换但版本不符（期望 v{expected_version}，实际 v{to_version}）；"
            "请勿直接重试启动，请从 backups 目录的升级前备份恢复。"
        )


def cleanup_replaced_database(db_path: Path, expected_version: int) -> None:
    """替换后收尾：清理残留并最终校验，任一步失败都显式中止并报迁移错误。"""
    failures = remove_stale_wal_siblings(db_path)
    if failures:
        raise MigrationError(
            "升级后无法清理旧日志残留（" + "、".join(failures) + "），下次打开数据库可能失败；"
            "升级前备份已保存在 backups 目录，请勿直接重试启动。"
        )
    verify_replaced_database(db_path, expected_version)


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
        consistent_snapshot(db_path, work_path)
        use_delete_journal_mode(work_path)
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
        cleanup_replaced_database(db_path, CURRENT_SCHEMA_VERSION)
        return applied
    except MigrationError:
        raise
    except Exception as exc:
        raise MigrationError(f"数据库迁移失败，原库保持不变：{exc}") from exc
    finally:
        if work_path.exists():
            work_path.unlink()
