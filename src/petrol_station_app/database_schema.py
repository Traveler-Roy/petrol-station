"""基础表结构、生命周期触发器与一次性历史数据修复。

只包含数据库结构本身的 DDL 与修复逻辑；连接工厂、目录准备、迁移协调和
启动恢复在 database 模块。这里的函数直接用 sqlite3 连接，调用方负责事务。
"""
from __future__ import annotations

import re
import sqlite3
from pathlib import Path

from . import paths
from .business_day_repository import BusinessDayRepository


def read_schema_version_readonly(path: Path) -> int:
    """只读探测数据库版本，绝不创建或改写文件。

    旧库无 schema_migrations 表视为版本 0；文件不存在返回 0。URI `mode=ro`
    保证即使目标不存在也不会被 sqlite 隐式创建。
    """
    if not path.exists():
        return 0
    from .migrations import schema_version

    uri = f"file:{path.as_posix()}?mode=ro"
    try:
        connection = sqlite3.connect(uri, uri=True)
    except sqlite3.OperationalError:
        # 极旧 sqlite 不支持 URI，退回普通只读连接：文件已确认存在，不会新建。
        connection = sqlite3.connect(path)
    try:
        return schema_version(connection)
    finally:
        connection.close()


def apply_base_schema(db_path: Path) -> None:
    target = Path(db_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(target)
    connection.row_factory = sqlite3.Row
    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS upload_batches (
                upload_id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                business_date TEXT NOT NULL,
                validation_json TEXT NOT NULL,
                summary_json TEXT NOT NULL DEFAULT '{}',
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS report_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                upload_id TEXT NOT NULL,
                filename TEXT NOT NULL,
                business_date TEXT NOT NULL,
                station_name TEXT NOT NULL DEFAULT '盈曦建北加油站',
                station_config_version_id INTEGER,
                created_at TEXT NOT NULL,
                FOREIGN KEY(upload_id) REFERENCES upload_batches(upload_id),
                FOREIGN KEY(station_config_version_id) REFERENCES station_config_versions(id) ON DELETE SET NULL
            );

            CREATE TABLE IF NOT EXISTS report_files (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                batch_id INTEGER NOT NULL,
                report_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(batch_id) REFERENCES report_batches(id)
            );

            CREATE TABLE IF NOT EXISTS operation_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                created_at TEXT NOT NULL,
                action TEXT NOT NULL,
                detail TEXT NOT NULL,
                level TEXT NOT NULL DEFAULT 'info'
            );

            CREATE INDEX IF NOT EXISTS idx_reports_upload_id ON report_batches(upload_id);
            CREATE INDEX IF NOT EXISTS idx_reports_business_date ON report_batches(business_date);
            CREATE INDEX IF NOT EXISTS idx_logs_created_at ON operation_logs(created_at);

            CREATE TABLE IF NOT EXISTS business_days (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                station_name TEXT NOT NULL,
                business_date TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'open',
                shift_report_mode TEXT NOT NULL DEFAULT 'pending',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(station_name, business_date)
            );

            CREATE TABLE IF NOT EXISTS order_import_batches (
                id TEXT PRIMARY KEY,
                filename TEXT NOT NULL,
                file_hash TEXT NOT NULL,
                station_name TEXT NOT NULL DEFAULT '盈曦建北加油站',
                stored_path TEXT NOT NULL,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS order_records (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_day_id INTEGER NOT NULL,
                import_batch_id TEXT NOT NULL,
                order_type TEXT NOT NULL,
                order_no TEXT NOT NULL,
                payment_time TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(business_day_id, order_type, order_no),
                FOREIGN KEY(business_day_id) REFERENCES business_days(id),
                FOREIGN KEY(import_batch_id) REFERENCES order_import_batches(id)
            );

            CREATE INDEX IF NOT EXISTS idx_order_records_business_day ON order_records(business_day_id);
            CREATE INDEX IF NOT EXISTS idx_order_records_import_batch ON order_records(import_batch_id);

            CREATE TABLE IF NOT EXISTS shift_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_day_id INTEGER NOT NULL UNIQUE,
                status TEXT NOT NULL DEFAULT 'draft',
                shift_start TEXT,
                shift_end TEXT,
                handover_leader TEXT,
                handover_employee_id TEXT,
                takeover_leader TEXT,
                takeover_employee_id TEXT,
                cash_actual REAL,
                return_reason TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY(business_day_id) REFERENCES business_days(id)
            );

            CREATE TABLE IF NOT EXISTS shift_gun_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                gun_no INTEGER NOT NULL,
                oil TEXT NOT NULL,
                start_meter REAL,
                end_meter REAL,
                returned_liters REAL,
                note TEXT,
                handover_status TEXT NOT NULL DEFAULT 'draft',
                takeover_status TEXT NOT NULL DEFAULT 'pending',
                UNIQUE(session_id, gun_no),
                FOREIGN KEY(session_id) REFERENCES shift_sessions(id)
            );

            CREATE TABLE IF NOT EXISTS shift_tank_readings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL,
                tank_no INTEGER NOT NULL,
                oil TEXT NOT NULL,
                opening_total_height REAL,
                opening_water_height REAL,
                opening_liters REAL,
                incoming_liters REAL,
                transfer_liters REAL,
                closing_total_height REAL,
                closing_liters REAL,
                UNIQUE(session_id, tank_no, oil),
                FOREIGN KEY(session_id) REFERENCES shift_sessions(id)
            );

            CREATE TABLE IF NOT EXISTS customer_references (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_day_id INTEGER NOT NULL,
                report_type TEXT NOT NULL,
                filename TEXT NOT NULL,
                file_hash TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                summary_json TEXT NOT NULL,
                imported_at TEXT NOT NULL,
                UNIQUE(business_day_id, report_type, file_hash),
                FOREIGN KEY(business_day_id) REFERENCES business_days(id)
            );
            CREATE INDEX IF NOT EXISTS idx_customer_references_day ON customer_references(business_day_id);

            CREATE TABLE IF NOT EXISTS manual_supplements (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                business_day_id INTEGER NOT NULL,
                category TEXT NOT NULL,
                payload_json TEXT NOT NULL,
                recorded_by TEXT NOT NULL DEFAULT '',
                reason TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(business_day_id, category),
                FOREIGN KEY(business_day_id) REFERENCES business_days(id)
            );
            CREATE INDEX IF NOT EXISTS idx_manual_supplements_day ON manual_supplements(business_day_id);

            CREATE TABLE IF NOT EXISTS station_settings (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                payload_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS shift_report_imports (
                id TEXT PRIMARY KEY,
                business_day_id INTEGER NOT NULL UNIQUE,
                station_name TEXT NOT NULL DEFAULT '盈曦建北加油站',
                filename TEXT NOT NULL,
                file_hash TEXT NOT NULL,
                stored_path TEXT NOT NULL,
                shift_label TEXT NOT NULL DEFAULT '',
                shift_date TEXT NOT NULL DEFAULT '',
                shift_start TEXT NOT NULL DEFAULT '',
                shift_end TEXT NOT NULL DEFAULT '',
                report_station_name TEXT NOT NULL DEFAULT '',
                gun_payload_json TEXT NOT NULL DEFAULT '{}',
                oil_payload_json TEXT NOT NULL DEFAULT '{}',
                tank_payload_json TEXT NOT NULL DEFAULT '{}',
                finance_payload_json TEXT NOT NULL DEFAULT '{}',
                warnings_json TEXT NOT NULL DEFAULT '[]',
                created_at TEXT NOT NULL,
                FOREIGN KEY(business_day_id) REFERENCES business_days(id)
            );
            CREATE INDEX IF NOT EXISTS idx_shift_report_imports_station ON shift_report_imports(station_name);
            CREATE INDEX IF NOT EXISTS idx_shift_report_imports_station_hash ON shift_report_imports(station_name, file_hash);
            """
        )
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(upload_batches)").fetchall()}
        if "summary_json" not in columns:
            connection.execute("ALTER TABLE upload_batches ADD COLUMN summary_json TEXT NOT NULL DEFAULT '{}'")
        for table in ["order_import_batches", "report_batches"]:
            columns = {row["name"] for row in connection.execute(f"PRAGMA table_info({table})").fetchall()}
            if "station_name" not in columns:
                connection.execute(f"ALTER TABLE {table} ADD COLUMN station_name TEXT NOT NULL DEFAULT '盈曦建北加油站'")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_order_import_batches_station_hash ON order_import_batches(station_name, file_hash)"
        )
        business_day_columns = {row["name"] for row in connection.execute("PRAGMA table_info(business_days)").fetchall()}
        if "shift_report_mode" not in business_day_columns:
            connection.execute("ALTER TABLE business_days ADD COLUMN shift_report_mode TEXT NOT NULL DEFAULT 'pending'")
        report_batch_columns = {row["name"] for row in connection.execute("PRAGMA table_info(report_batches)").fetchall()}
        if "report_basis" not in report_batch_columns:
            connection.execute("ALTER TABLE report_batches ADD COLUMN report_basis TEXT NOT NULL DEFAULT 'orders_and_shift'")
        if "needs_regeneration" not in report_batch_columns:
            connection.execute("ALTER TABLE report_batches ADD COLUMN needs_regeneration INTEGER NOT NULL DEFAULT 0")
        if "station_config_version_id" not in report_batch_columns:
            connection.execute("ALTER TABLE report_batches ADD COLUMN station_config_version_id INTEGER")
        lifecycle_columns = {
            "status": "TEXT NOT NULL DEFAULT 'valid'",
            "source_revision": "INTEGER NOT NULL DEFAULT 0",
            "output_dir": "TEXT NOT NULL DEFAULT ''",
            "failure_reason": "TEXT NOT NULL DEFAULT ''",
            "completed_at": "TEXT NOT NULL DEFAULT ''",
        }
        for column, definition in lifecycle_columns.items():
            if column not in report_batch_columns:
                connection.execute(f"ALTER TABLE report_batches ADD COLUMN {column} {definition}")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_report_batches_status ON report_batches(status)")
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_report_batches_station_config_version "
            "ON report_batches(station_config_version_id)"
        )
        report_file_columns = {row["name"] for row in connection.execute("PRAGMA table_info(report_files)").fetchall()}
        if "file_size" not in report_file_columns:
            connection.execute("ALTER TABLE report_files ADD COLUMN file_size INTEGER NOT NULL DEFAULT -1")
        if "file_sha256" not in report_file_columns:
            connection.execute("ALTER TABLE report_files ADD COLUMN file_sha256 TEXT NOT NULL DEFAULT ''")
        scope_order_record_uniqueness_to_business_day(connection)
        repair_reference_business_day_links(connection)
        install_lifecycle_triggers(connection)
    # sqlite3 的 with 只负责提交/回滚，不会关闭连接。Windows 不允许替换被占用
    # 句柄的文件（os.replace → WinError 5），迁移前必须显式关闭。
    connection.close()


def install_lifecycle_triggers(connection: sqlite3.Connection) -> None:
    """Invalidate derived artifacts atomically, including writes outside the HTTP API."""
    connection.execute("CREATE TABLE IF NOT EXISTS lifecycle_revision (id INTEGER PRIMARY KEY CHECK(id = 1), revision INTEGER NOT NULL)")
    connection.execute("INSERT OR IGNORE INTO lifecycle_revision VALUES (1, 0)")
    tables = {
        "order_records": ("{ref}.business_day_id", ">="),
        "business_days": ("{ref}.id", "="),
        "shift_report_imports": ("{ref}.business_day_id", "="),
        "manual_supplements": ("{ref}.business_day_id", "="),
        "customer_references": ("{ref}.business_day_id", "="),
        "shift_sessions": ("{ref}.business_day_id", "="),
        "shift_gun_readings": ("(SELECT business_day_id FROM shift_sessions WHERE id = {ref}.session_id)", "="),
        "shift_tank_readings": ("(SELECT business_day_id FROM shift_sessions WHERE id = {ref}.session_id)", "="),
    }
    for table, (day_expression, comparison) in tables.items():
        for event in ("INSERT", "UPDATE", "DELETE"):
            refs = ("OLD", "NEW") if event == "UPDATE" else (("OLD",) if event == "DELETE" else ("NEW",))
            statements = ["UPDATE lifecycle_revision SET revision = revision + 1 WHERE id = 1;"]
            for ref in refs:
                if table == "business_days":
                    station = f"{ref}.station_name"
                    day = f"{ref}.business_date"
                    # Only moving historical orders between station/date scopes
                    # changes later pricing. Confirmation/status edits are local.
                    operator = ">=" if event == "DELETE" else comparison
                else:
                    expression = day_expression.format(ref=ref)
                    station = f"(SELECT station_name FROM business_days WHERE id = {expression})"
                    day = f"(SELECT business_date FROM business_days WHERE id = {expression})"
                    operator = comparison
                date_predicate = f'business_date {operator} {day}'
                if table == 'business_days' and event == 'UPDATE':
                    date_predicate = f'(business_date = {day} OR (business_date >= {day} AND (OLD.station_name IS NOT NEW.station_name OR OLD.business_date IS NOT NEW.business_date)))'
                draft_filter = f" AND {ref}.category != 'sales_workbench'" if table == 'manual_supplements' else ''
                statements.append(f"UPDATE report_batches SET needs_regeneration = 1 WHERE station_name = {station} AND {date_predicate}{draft_filter} AND needs_regeneration = 0;")
            trigger_name = f"lifecycle_{table}_{event.lower()}"
            condition = ''
            if event == 'UPDATE':
                columns = [row['name'] for row in connection.execute(f'PRAGMA table_info({table})') if row['name'] not in {'created_at', 'updated_at', 'imported_at'}]
                condition = ' WHEN ' + ' OR '.join(f'OLD.{column} IS NOT NEW.{column}' for column in columns)
            definition = f"CREATE TRIGGER {trigger_name} AFTER {event} ON {table}{condition} BEGIN {' '.join(statements)} END"
            existing = connection.execute("SELECT sql FROM sqlite_master WHERE type='trigger' AND name=?", (trigger_name,)).fetchone()
            if existing and existing['sql'].strip() != definition:
                connection.execute(f'DROP TRIGGER {trigger_name}')
                existing = None
            if not existing:
                connection.execute(definition)


def scope_order_record_uniqueness_to_business_day(connection: sqlite3.Connection) -> None:
    """Rebuild legacy order_records so order-number dedup is per business day, not global.

    The legacy UNIQUE(order_type, order_no) index blocked importing the same source
    file into a second station; scoping the constraint to business_day_id keeps
    within-day dedup while allowing per-station copies of the same order numbers.
    """
    for index in connection.execute("PRAGMA index_list(order_records)").fetchall():
        if not index["unique"]:
            continue
        columns = [row["name"] for row in connection.execute(f"PRAGMA index_info({index['name']})").fetchall()]
        if columns == ["order_type", "order_no"]:
            break
    else:
        return
    connection.executescript(
        """
        CREATE TABLE order_records_migrated (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_day_id INTEGER NOT NULL,
            import_batch_id TEXT NOT NULL,
            order_type TEXT NOT NULL,
            order_no TEXT NOT NULL,
            payment_time TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(business_day_id, order_type, order_no),
            FOREIGN KEY(business_day_id) REFERENCES business_days(id),
            FOREIGN KEY(import_batch_id) REFERENCES order_import_batches(id)
        );
        INSERT INTO order_records_migrated(
            id, business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at
        )
        SELECT id, business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at
        FROM order_records;
        DROP TABLE order_records;
        ALTER TABLE order_records_migrated RENAME TO order_records;
        CREATE INDEX IF NOT EXISTS idx_order_records_business_day ON order_records(business_day_id);
        CREATE INDEX IF NOT EXISTS idx_order_records_import_batch ON order_records(import_batch_id);
        """
    )


def repair_reference_business_day_links(connection: sqlite3.Connection) -> None:
    """Correct legacy reference imports created from non-padded date form values."""
    rows = connection.execute(
        """
        SELECT r.id, r.stored_path, r.report_type, r.file_hash, d.station_name, d.business_date
        FROM customer_references r
        JOIN business_days d ON d.id = r.business_day_id
        """
    ).fetchall()
    current = None
    for row in rows:
        match = re.search(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", str(row["stored_path"]))
        if not match:
            continue
        inferred_date = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
        if inferred_date == str(row["business_date"]):
            continue
        if current is None:
            from .database import now_text

            current = now_text()
        target_id = BusinessDayRepository(connection).ensure_day(str(row["station_name"]), inferred_date, current)
        duplicate = connection.execute(
            """
            SELECT id FROM customer_references
            WHERE business_day_id = ? AND report_type = ? AND file_hash = ?
            """,
            (target_id, str(row["report_type"]), str(row["file_hash"])),
        ).fetchone()
        if duplicate:
            connection.execute("DELETE FROM customer_references WHERE id = ?", (int(row["id"]),))
        else:
            connection.execute("UPDATE customer_references SET business_day_id = ? WHERE id = ?", (target_id, int(row["id"])))
