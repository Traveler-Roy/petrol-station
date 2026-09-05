from __future__ import annotations

import json
import re
import shutil
import sqlite3
from collections import Counter
from datetime import date, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from .business_days import business_date_for
from .models import OrderWorkbook
from .paths import application_root
from .shift_report_parser import ShiftReport


DEFAULT_STATION_SETTINGS: dict[str, Any] = {
    "business_day_boundary": "08:00",
    "density": {"92#": 0.75, "95#": 0.75, "0#": 0.835},
    "gun_map": [
        *[{"gun_no": gun_no, "oil": "92#"} for gun_no in range(1, 13)],
        *[{"gun_no": gun_no, "oil": "95#"} for gun_no in range(13, 19)],
        {"gun_no": 19, "oil": "92#"},
        {"gun_no": 20, "oil": "92#"},
        {"gun_no": 21, "oil": "0#"},
        {"gun_no": 22, "oil": "0#"},
    ],
    "tank_map": [
        # 以客户现场液位仪（SS160 PLUS）实体罐为准；班报"罐号"只是油品槽位
        {"tank_no": 1, "oil": "0#"},
        {"tank_no": 2, "oil": "92#"},
        {"tank_no": 3, "oil": "0#"},
        {"tank_no": 4, "oil": "95#"},
    ],
    "payment_mapping": {
        "现金": "现金",
        "双屏机": "富友收款",
        "富友": "富友收款",
        "会员": "本站会员卡消费",
        "储值": "本站会员卡消费",
        "微信": "易宝收款",
        "支付宝": "易宝收款",
        "对公": "电汇",
        "电汇": "电汇",
        "滴滴": "滴滴",
        "团油": "团油",
        "抖音": "抖音",
        "交行": "交行",
        "北国": "北国",
        "返利": "充值返利",
    },
    "thresholds": {"tank_difference_liters": 100.0},
    "stations": ["盈曦建北加油站"],
    "active_station": "盈曦建北加油站",
}


def project_root() -> Path:
    return application_root()


def runtime_dir() -> Path:
    return project_root() / "runtime"


def data_dir() -> Path:
    return runtime_dir() / "data"


def database_path() -> Path:
    return data_dir() / "petrol_station.db"


def uploads_dir() -> Path:
    return runtime_dir() / "uploads"


def reports_dir() -> Path:
    return runtime_dir() / "reports"


def backups_dir() -> Path:
    return runtime_dir() / "backups"


def backup_database() -> Path | None:
    ensure_runtime_dirs()
    source = database_path()
    if not source.exists():
        return None
    target = backups_dir() / f"petrol_station_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid4().hex}.db"
    source_connection = sqlite3.connect(source)
    destination = sqlite3.connect(target)
    try:
        source_connection.backup(destination)
    finally:
        destination.close()
        source_connection.close()
    return target


def ensure_runtime_dirs() -> None:
    for path in [data_dir(), uploads_dir(), reports_dir(), backups_dir()]:
        path.mkdir(parents=True, exist_ok=True)
    init_database()


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _date_parts(value: str | date | datetime | None) -> tuple[str, str, str]:
    if isinstance(value, datetime):
        current = value.date()
    elif isinstance(value, date):
        current = value
    elif value:
        text = str(value).strip()
        try:
            match = re.search(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", text)
            if match:
                current = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
            else:
                current = datetime.fromisoformat(text[:10]).date()
        except ValueError:
            raise ValueError(f"无法解析日期：{value!r}") from None
    else:
        current = datetime.now().date()
    return f"{current.year:04d}", f"{current.month:02d}", f"{current.day:02d}"


def business_date_text(value: str | date | datetime | None) -> str:
    year, month, day = _date_parts(value)
    return f"{year}-{month}-{day}"


def order_upload_dir(value: str | date | datetime | None) -> Path:
    year, month, _ = _date_parts(value)
    return uploads_dir() / "orders" / year / month


def rejected_upload_dir(value: str | date | datetime | None = None) -> Path:
    year, month, _ = _date_parts(value)
    return uploads_dir() / "rejected" / year / month


def safe_dirname(name: str | None, fallback: str = "folder") -> str:
    return safe_filename(name, fallback).rstrip(" .") or fallback


def report_output_dir(value: str | date | datetime | None, station_name: str | None = None) -> Path:
    year, month, day = _date_parts(value)
    business_date = f"{year}-{month}-{day}"
    station = safe_dirname(station_name or "盈曦建北加油站", "加油站")
    base_dir = reports_dir() / station / business_date
    base_dir.mkdir(parents=True, exist_ok=True)
    prefix = f"{year}{month}{day}_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}"
    index = 0
    while True:
        suffix = "" if index == 0 else f"_{index:02d}"
        candidate = base_dir / f"{prefix}{suffix}"
        if not candidate.exists():
            return candidate
        index += 1


def safe_filename(name: str | None, fallback: str = "file.xlsx") -> str:
    source = (name or fallback).strip() or fallback
    source = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", source)
    return source[:160]


def connect() -> sqlite3.Connection:
    data_dir().mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database_path())
    connection.row_factory = sqlite3.Row
    return connection


def init_database() -> None:
    with connect() as connection:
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
                created_at TEXT NOT NULL,
                FOREIGN KEY(upload_id) REFERENCES upload_batches(upload_id)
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
        _scope_order_record_uniqueness_to_business_day(connection)
        _repair_reference_business_day_links(connection)
        _install_lifecycle_triggers(connection)
    # sqlite3 的 with 只负责提交/回滚，不会关闭连接。Windows 不允许替换被占用
    # 句柄的文件（os.replace → WinError 5），迁移前必须显式关闭。
    connection.close()
    # 旧库视为版本 0；版本化迁移（备份→工作副本→校验→原子替换）由 migrations 模块负责。
    from .migrations import ensure_schema_current

    ensure_schema_current(database_path(), backups_dir())


def _install_lifecycle_triggers(connection: sqlite3.Connection) -> None:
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
                statements.append(f"UPDATE report_batches SET needs_regeneration = 1 WHERE station_name = {station} AND {date_predicate} AND needs_regeneration = 0;")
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


def _scope_order_record_uniqueness_to_business_day(connection: sqlite3.Connection) -> None:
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


def _merged_settings(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    result = json.loads(json.dumps(DEFAULT_STATION_SETTINGS, ensure_ascii=False))
    for key, value in (payload or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key].update(value)
        else:
            result[key] = value
    # 一次性迁移：0# 柴油密度旧默认值 0.84 → 0.835（客户 2026-06-25~29 报表均按 0.835 换算），
    # 存量 station_settings 里恰好等于旧默认值的按迁移处理，下次保存配置时落库。
    density = result.get("density")
    try:
        legacy_default = isinstance(density, dict) and density.get("0#") is not None and float(density["0#"]) == 0.84
    except (TypeError, ValueError):
        legacy_default = False
    if legacy_default:
        density["0#"] = 0.835
    return result


def _validate_station_settings(payload: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("站点配置必须是对象。")
    result = _merged_settings(payload)
    boundary = str(result.get("business_day_boundary") or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", boundary):
        raise ValueError("业务日边界必须是 HH:MM 格式。")
    result["business_day_boundary"] = boundary

    density: dict[str, float] = {}
    for oil, value in dict(result.get("density") or {}).items():
        numeric = float(value)
        if numeric <= 0:
            raise ValueError("油品密度必须大于 0。")
        density[str(oil)] = numeric
    result["density"] = density

    guns: list[dict[str, Any]] = []
    seen_guns: set[int] = set()
    for item in list(result.get("gun_map") or []):
        gun_no = int(item["gun_no"])
        oil = str(item.get("oil") or "").strip()
        if gun_no <= 0 or not oil or gun_no in seen_guns:
            raise ValueError("油枪配置存在空油品、无效枪号或重复枪号。")
        seen_guns.add(gun_no)
        guns.append({"gun_no": gun_no, "oil": oil})
    result["gun_map"] = sorted(guns, key=lambda item: item["gun_no"])

    tanks: list[dict[str, Any]] = []
    seen_tanks: set[tuple[int, str]] = set()
    for item in list(result.get("tank_map") or []):
        tank_no = int(item["tank_no"])
        oil = str(item.get("oil") or "").strip()
        identity = (tank_no, oil)
        if tank_no <= 0 or not oil or identity in seen_tanks:
            raise ValueError("油罐配置存在空油品、无效罐号或重复油罐。")
        seen_tanks.add(identity)
        tanks.append({"tank_no": tank_no, "oil": oil})
    result["tank_map"] = sorted(tanks, key=lambda item: (item["tank_no"], item["oil"]))

    mapping = {str(key).strip(): str(value).strip() for key, value in dict(result.get("payment_mapping") or {}).items()}
    if any(not key or not value for key, value in mapping.items()):
        raise ValueError("支付方式映射不能包含空键或空值。")
    result["payment_mapping"] = mapping

    thresholds = {str(key): float(value) for key, value in dict(result.get("thresholds") or {}).items()}
    if any(value < 0 for value in thresholds.values()):
        raise ValueError("异常阈值不能小于 0。")
    result["thresholds"] = thresholds

    stations: list[str] = []
    for item in list(result.get("stations") or []):
        name = str(item).strip()
        if name and name not in stations:
            stations.append(name)
    if not stations:
        raise ValueError("站点列表至少需要一个站点。")
    result["stations"] = stations
    active_station = str(result.get("active_station") or "").strip()
    if active_station not in stations:
        raise ValueError("当前站点必须在站点列表中。")
    result["active_station"] = active_station
    return result


def station_settings() -> dict[str, Any]:
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute("SELECT payload_json FROM station_settings WHERE id = 1").fetchone()
    if not row:
        return _merged_settings()
    try:
        return _validate_station_settings(json.loads(str(row["payload_json"])))
    except (json.JSONDecodeError, TypeError, ValueError):
        return _merged_settings()


def save_station_settings(payload: dict[str, Any]) -> dict[str, Any]:
    ensure_runtime_dirs()
    normalized = _validate_station_settings(payload)
    current = now_text()
    with connect() as connection:
        # Settings are global generation inputs; changing the active station or
        # station list alone is navigation/administration, not a report revision.
        connection.execute('BEGIN IMMEDIATE')
        row = connection.execute('SELECT payload_json FROM station_settings WHERE id=1').fetchone()
        try:
            previous = _validate_station_settings(json.loads(row['payload_json'])) if row else _merged_settings()
        except (json.JSONDecodeError, TypeError, ValueError):
            previous = _merged_settings()
        generation_keys = ('business_day_boundary', 'density', 'gun_map', 'tank_map', 'payment_mapping', 'thresholds')
        if any(previous.get(key) != normalized.get(key) for key in generation_keys):
            connection.execute('UPDATE report_batches SET needs_regeneration=1 WHERE needs_regeneration=0')
            connection.execute('UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1')
        connection.execute(
            """
            INSERT INTO station_settings(id, payload_json, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json, updated_at = excluded.updated_at
            """,
            (json.dumps(normalized, ensure_ascii=False), current),
        )
    log_operation("station_settings_saved", "站点配置已保存")
    return normalized


def _rel(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(project_root().resolve()))
    except ValueError:
        return str(path)


def upload_record(upload_id: str) -> dict[str, Any] | None:
    with connect() as connection:
        row = connection.execute(
            "SELECT upload_id, filename, stored_path, business_date, validation_json, summary_json, created_at FROM upload_batches WHERE upload_id = ?",
            (upload_id,),
        ).fetchone()
    if not row:
        return None
    data = dict(row)
    for key in ["validation_json", "summary_json"]:
        try:
            data[key.replace("_json", "")] = json.loads(str(data.get(key) or "{}"))
        except json.JSONDecodeError:
            data[key.replace("_json", "")] = {}
    return data


def latest_upload_record() -> dict[str, Any] | None:
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT upload_id
            FROM upload_batches
            ORDER BY business_date DESC, created_at DESC
            LIMIT 1
            """
        ).fetchone()
    return upload_record(str(row["upload_id"])) if row else None


def upload_record_for_date(business_date: str) -> dict[str, Any] | None:
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT upload_id
            FROM upload_batches
            WHERE business_date = ?
            ORDER BY created_at DESC
            LIMIT 1
            """,
            (business_date_text(business_date),),
        ).fetchone()
    return upload_record(str(row["upload_id"])) if row else None


def upload_days(limit: int = 120) -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT business_date, upload_id, filename, created_at
            FROM upload_batches
            WHERE rowid IN (
                SELECT MAX(rowid)
                FROM upload_batches
                GROUP BY business_date
            )
            ORDER BY business_date DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            "business_date": str(row["business_date"]),
            "upload_id": str(row["upload_id"]),
            "filename": str(row["filename"]),
            "time": str(row["created_at"]),
        }
        for row in rows
    ]


def dashboard_history(limit: int = 30) -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    records: list[dict[str, Any]] = []
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT upload_id, business_date, summary_json
            FROM upload_batches
            ORDER BY business_date DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    for row in rows:
        try:
            summary = json.loads(str(row["summary_json"] or "{}"))
        except json.JSONDecodeError:
            summary = {}
        records.append({"upload_id": str(row["upload_id"]), "business_date": str(row["business_date"]), "summary": summary})
    return list(reversed(records))


def upload_history_records(limit: int = 120) -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT upload_id
            FROM upload_batches
            WHERE rowid IN (
                SELECT MAX(rowid)
                FROM upload_batches
                GROUP BY business_date
            )
            ORDER BY business_date DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    records = [upload_record(str(row["upload_id"])) for row in rows]
    return [record for record in records if record]


def log_operation(action: str, detail: str, level: str = "info") -> dict[str, Any]:
    ensure_runtime_dirs()
    created_at = now_text()
    with connect() as connection:
        connection.execute(
            "INSERT INTO operation_logs(created_at, action, detail, level) VALUES (?, ?, ?, ?)",
            (created_at, action, detail, level),
        )
    return {"time": created_at, "action": action, "detail": detail, "level": level}


def record_upload(
    upload_id: str,
    filename: str | None,
    validation: dict[str, Any],
    stored_path: Path,
    business_date: str | date | datetime | None,
    summary: dict[str, Any] | None = None,
) -> None:
    ensure_runtime_dirs()
    created_at = now_text()
    with connect() as connection:
        connection.execute(
            """
            INSERT OR REPLACE INTO upload_batches(
                upload_id, filename, stored_path, business_date, validation_json, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                upload_id,
                filename or "",
                _rel(stored_path),
                business_date_text(business_date),
                json.dumps(validation, ensure_ascii=False),
                json.dumps(summary or {}, ensure_ascii=False),
                created_at,
            ),
        )
    log_operation("order_upload_validated", f"订单明细已校验通过：{filename or upload_id}")


def _json_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    return json.loads(frame.to_json(orient="records", force_ascii=False, date_format="iso"))


def _customer_metric_token(value: Any) -> str:
    """Normalize identifiers stored in an order payload without exposing pandas.

    These are deliberately the same "missing" values used by the analytics
    reader.  Keeping the rule here means the incremental cache and the
    workbook-based fallback cannot silently count different customers.
    """
    if value is None:
        return ""
    text = re.sub(r"\.0$", "", str(value).strip())
    return "" if text in {"", "-", "nan", "NaN", "None", "0", "0.0"} else text


def _customer_metric_number(value: Any) -> float:
    try:
        return 0.0 if value in (None, "") else float(value)
    except (TypeError, ValueError):
        return 0.0


def _is_effective_fuel_payload(payload: dict[str, Any]) -> bool:
    """Apply the order-status rule used by the dashboard to archived payloads."""
    if "订单状态" not in payload or "消单状态" not in payload:
        return True
    return str(payload.get("订单状态", "")).strip() == "已支付" and str(payload.get("消单状态", "")).strip() == "已消单"


def _customer_metrics_source_signature(connection: sqlite3.Connection, station_name: str) -> str:
    row = connection.execute(
        """
        SELECT COUNT(*) AS count, COALESCE(MAX(r.id), 0) AS max_id,
               COALESCE(MAX(d.updated_at), '') AS latest_day_update
        FROM order_records r
        JOIN business_days d ON d.id = r.business_day_id
        WHERE d.station_name = ?
        """,
        (station_name,),
    ).fetchone()
    return f"{int(row['count'])}:{int(row['max_id'])}:{str(row['latest_day_update'])}"


def _refresh_customer_daily_metrics(
    connection: sqlite3.Connection,
    station_name: str,
    business_dates: list[str] | None = None,
) -> None:
    """Rebuild the small customer aggregate only for affected business days."""
    dates = sorted({str(value) for value in business_dates or [] if str(value)})
    if dates:
        placeholders = ",".join("?" for _ in dates)
        connection.execute(
            f"DELETE FROM customer_daily_metrics WHERE station_name = ? AND business_date IN ({placeholders})",
            (station_name, *dates),
        )
        rows = connection.execute(
            f"""
            SELECT d.business_date, r.payment_time, r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.order_type = 'fuel'
              AND d.business_date IN ({placeholders})
            ORDER BY d.business_date, r.id
            """,
            (station_name, *dates),
        ).fetchall()
    else:
        connection.execute("DELETE FROM customer_daily_metrics WHERE station_name = ?", (station_name,))
        rows = connection.execute(
            """
            SELECT d.business_date, r.payment_time, r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.order_type = 'fuel'
            ORDER BY d.business_date, r.id
            """,
            (station_name,),
        ).fetchall()

    metrics: dict[tuple[str, str], dict[str, Any]] = {}
    for row in rows:
        try:
            payload = json.loads(str(row["payload_json"]))
        except (TypeError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(payload, dict) or not _is_effective_fuel_payload(payload):
            continue
        customer_id = _customer_metric_token(payload.get("客户子编号"))
        if not customer_id:
            continue
        business_date = str(row["business_date"])
        key = (business_date, customer_id)
        item = metrics.setdefault(
            key,
            {
                "orders": 0,
                "paid": 0.0,
                "volume": 0.0,
                "max_order": 0.0,
                "first_time": "",
                "last_time": "",
                "phone": "",
                "card": "",
                "plate": "",
            },
        )
        paid = _customer_metric_number(payload.get("实付金额"))
        payment_time = str(row["payment_time"] or payload.get("支付时间") or "")
        item["orders"] += 1
        item["paid"] += paid
        item["volume"] += _customer_metric_number(payload.get("油量(升)"))
        item["max_order"] = max(item["max_order"], paid)
        if payment_time and (not item["first_time"] or payment_time < item["first_time"]):
            item["first_time"] = payment_time
        if payment_time and payment_time >= item["last_time"]:
            item["last_time"] = payment_time
            item["phone"] = _customer_metric_token(payload.get("手机号")) or item["phone"]
            item["card"] = _customer_metric_token(payload.get("加油卡号")) or item["card"]
            item["plate"] = _customer_metric_token(payload.get("客户车牌号")) or item["plate"]

    connection.executemany(
        """
        INSERT INTO customer_daily_metrics(
            station_name, business_date, customer_id, order_count, paid_amount,
            volume_liters, max_order_amount, first_payment_time, last_payment_time,
            latest_phone, latest_card, latest_plate
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                station_name, business_date, customer_id, item["orders"], item["paid"],
                item["volume"], item["max_order"], item["first_time"], item["last_time"],
                item["phone"], item["card"], item["plate"],
            )
            for (business_date, customer_id), item in metrics.items()
        ],
    )
    signature = _customer_metrics_source_signature(connection, station_name)
    connection.execute(
        """
        INSERT INTO customer_intelligence_state(station_name, source_signature, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(station_name) DO UPDATE SET
            source_signature = excluded.source_signature, updated_at = excluded.updated_at
        """,
        (station_name, signature, now_text()),
    )


def refresh_customer_daily_metrics(station_name: str, business_dates: list[str] | None = None) -> None:
    """Public incremental refresh used after an import, deletion or reclassification."""
    ensure_runtime_dirs()
    with connect() as connection:
        _refresh_customer_daily_metrics(connection, station_name, business_dates)


def customer_daily_metrics(station_name: str, cutoff: str | None = None) -> list[dict[str, Any]]:
    """Return the compact, self-healing customer fact table for the model."""
    ensure_runtime_dirs()
    with connect() as connection:
        signature = _customer_metrics_source_signature(connection, station_name)
        state = connection.execute(
            "SELECT source_signature FROM customer_intelligence_state WHERE station_name = ?",
            (station_name,),
        ).fetchone()
        if not state or str(state["source_signature"]) != signature:
            _refresh_customer_daily_metrics(connection, station_name)
        sql = "SELECT * FROM customer_daily_metrics WHERE station_name = ?"
        params: list[Any] = [station_name]
        if cutoff:
            sql += " AND business_date <= ?"
            params.append(cutoff)
        sql += " ORDER BY business_date, customer_id"
        return [dict(row) for row in connection.execute(sql, params).fetchall()]


def _business_day_id(connection: sqlite3.Connection, business_date: str, station_name: str) -> int:
    current = now_text()
    connection.execute(
        """
        INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)
        VALUES (?, ?, 'open', ?, ?)
        ON CONFLICT(station_name, business_date) DO UPDATE SET updated_at = excluded.updated_at
        """,
        (station_name, business_date, current, current),
    )
    row = connection.execute(
        "SELECT id FROM business_days WHERE station_name = ? AND business_date = ?",
        (station_name, business_date),
    ).fetchone()
    return int(row["id"])


def rebuild_order_business_days(station_name: str, boundary: str) -> dict[str, Any]:
    """Reassign archived *orders* using a newly saved business-day boundary.

    This deliberately does not change shifts, imported shift reports, manual
    supplements, customer references, or generated reports.  A preflight check
    catches any destination uniqueness collision before the transaction writes.
    """
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT r.id, r.import_batch_id, r.order_type, r.order_no, r.payment_time,
                   d.business_date AS current_date, b.filename AS import_filename
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            JOIN order_import_batches b ON b.id = r.import_batch_id
            WHERE d.station_name = ?
            ORDER BY r.import_batch_id, r.id
            """,
            (station_name,),
        ).fetchall()

        batches: dict[str, list[sqlite3.Row]] = {}
        for row in rows:
            batches.setdefault(str(row["import_batch_id"]), []).append(row)

        plans: list[dict[str, Any]] = []
        target_keys: dict[tuple[str, str, str], list[int]] = {}
        for batch_rows in batches.values():
            counts = Counter(
                business_date_for(str(row["payment_time"]), boundary)
                for row in batch_rows
            )
            highest = max(counts.values())
            winners = sorted(date_text for date_text, count in counts.items() if count == highest)
            if len(winners) != 1:
                filename = str(batch_rows[0]["import_filename"])
                choices = "、".join(f"{date_text}（{counts[date_text]} 条）" for date_text in winners)
                raise ValueError(
                    f"文件“{filename}”的候选业务日数量并列：{choices}。"
                    "为防止归错，本次未做任何修改；请删除该来源文件后重新上传并选择业务日。"
                )
            target_date = winners[0]
            for row in batch_rows:
                plan = {
                    "id": int(row["id"]),
                    "from": str(row["current_date"]),
                    "to": target_date,
                    "order_type": str(row["order_type"]),
                    "order_no": str(row["order_no"]),
                }
                plans.append(plan)
                target_keys.setdefault((target_date, plan["order_type"], plan["order_no"]), []).append(plan["id"])

        collisions = [key for key, ids in target_keys.items() if len(ids) > 1]
        if collisions:
            date_text, order_type, order_no = collisions[0]
            raise ValueError(
                f"重算会在 {date_text} 产生重复订单（{order_type}：{order_no}），未做任何修改。"
            )

        moved = [plan for plan in plans if plan["from"] != plan["to"]]
        affected_dates = sorted({date for plan in moved for date in (plan["from"], plan["to"])})
        moves: dict[tuple[str, str], int] = {}
        for plan in moved:
            key = (plan["from"], plan["to"])
            moves[key] = moves.get(key, 0) + 1

        # All writes happen only after the full collision preflight above.
        day_ids = {
            business_date: _business_day_id(connection, business_date, station_name)
            for business_date in {plan["to"] for plan in plans}
        }
        for plan in moved:
            connection.execute(
                "UPDATE order_records SET business_day_id = ? WHERE id = ?",
                (day_ids[plan["to"]], plan["id"]),
            )

        non_order_tables = {
            "shift_sessions": "shift_sessions s",
            "shift_report_imports": "shift_report_imports s",
            "manual_supplements": "manual_supplements s",
            "customer_references": "customer_references s",
        }
        non_order_data: dict[str, dict[str, int]] = {name: {} for name in non_order_tables}
        if affected_dates:
            placeholders = ",".join("?" for _ in affected_dates)
            for name, table in non_order_tables.items():
                counts = connection.execute(
                    f"""
                    SELECT d.business_date, COUNT(*) AS count
                    FROM {table}
                    JOIN business_days d ON d.id = s.business_day_id
                    WHERE d.station_name = ? AND d.business_date IN ({placeholders})
                    GROUP BY d.business_date
                    """,
                    (station_name, *affected_dates),
                ).fetchall()
                non_order_data[name] = {str(row["business_date"]): int(row["count"]) for row in counts}
            report_counts = connection.execute(
                f"""
                SELECT business_date, COUNT(*) AS count
                FROM report_batches
                WHERE station_name = ? AND business_date IN ({placeholders})
                GROUP BY business_date
                """,
                (station_name, *affected_dates),
            ).fetchall()
            non_order_data["report_batches"] = {str(row["business_date"]): int(row["count"]) for row in report_counts}
        else:
            non_order_data["report_batches"] = {}

    if affected_dates:
        refresh_customer_daily_metrics(station_name, affected_dates)

    warnings = [
        "本次重算只调整订单明细；班次交接、综合班报、手工补录、客户参考表和已生成报表不会自动迁移。请逐日核对相关数据。"
    ]
    remaining_count = sum(sum(counts.values()) for counts in non_order_data.values())
    if remaining_count:
        warnings.append(f"受影响业务日仍保留 {remaining_count} 条非订单数据，已在 non_order_data 中列出。")
    log_operation(
        "order_business_days_rebuilt",
        f"按 {boundary} 重算订单业务日：移动 {len(moved)} 条，未变 {len(plans) - len(moved)} 条。",
        level="warning",
    )
    return {
        "station_name": station_name,
        "boundary": boundary,
        "moved_orders": len(moved),
        "unchanged_orders": len(plans) - len(moved),
        "affected_dates": affected_dates,
        "moves": [
            {"from": source, "to": target, "orders": count}
            for (source, target), count in sorted(moves.items())
        ],
        "non_order_data": non_order_data,
        "warnings": warnings,
    }


def _repair_reference_business_day_links(connection: sqlite3.Connection) -> None:
    """Correct legacy reference imports created from non-padded date form values."""
    rows = connection.execute(
        """
        SELECT r.id, r.stored_path, r.report_type, r.file_hash, d.station_name, d.business_date
        FROM customer_references r
        JOIN business_days d ON d.id = r.business_day_id
        """
    ).fetchall()
    for row in rows:
        match = re.search(r"(?<!\d)(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?!\d)", str(row["stored_path"]))
        if not match:
            continue
        inferred_date = f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"
        if inferred_date == str(row["business_date"]):
            continue
        target_id = _business_day_id(connection, inferred_date, str(row["station_name"]))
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


def record_order_import(
    filename: str,
    file_hash: str,
    stored_path: Path,
    business_workbooks: dict[str, OrderWorkbook],
    station_name: str = "盈曦建北加油站",
) -> list[dict[str, Any]]:
    """Persist imported records once and return per-business-day import results."""
    ensure_runtime_dirs()
    import_batch_id = f"import_{file_hash[:16]}_{uuid4().hex[:8]}"
    created_at = now_text()
    results: list[dict[str, Any]] = []
    with connect() as connection:
        existing = connection.execute(
            "SELECT id FROM order_import_batches WHERE station_name = ? AND file_hash = ? ORDER BY created_at LIMIT 1",
            (station_name, file_hash),
        ).fetchone()
        if existing:
            persisted = connection.execute(
                "SELECT d.business_date, COUNT(*) AS count FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE r.import_batch_id=? AND d.station_name=? GROUP BY d.business_date ORDER BY d.business_date",
                (str(existing['id']), station_name),
            ).fetchall()
            for persisted_day in persisted:
                business_date = str(persisted_day['business_date'])
                duplicate_count = int(persisted_day['count'])
                results.append(
                    {
                        "business_date": business_date,
                        "inserted_orders": 0,
                        "duplicate_orders": duplicate_count,
                        "import_batch_id": str(existing["id"]),
                        "file_duplicate": True,
                    }
                )
            log_operation("orders_import_duplicate", f"订单文件已导入：{filename}")
            return results
        connection.execute(
            "INSERT INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (import_batch_id, filename, file_hash, station_name, _rel(stored_path), created_at),
        )
        for business_date, workbook in sorted(business_workbooks.items()):
            day_id = _business_day_id(connection, business_date, station_name)
            records: list[tuple[Any, ...]] = []
            for order_type, frame in (("fuel", workbook.fuel), ("recharge", workbook.recharge), ("store", workbook.store)):
                for payload in _json_records(frame):
                    order_no = str(payload.get("订单号", "")).strip()
                    if not order_no:
                        continue
                    records.append((
                        day_id,
                        import_batch_id,
                        order_type,
                        order_no,
                        str(payload.get("支付时间", "")),
                        json.dumps(payload, ensure_ascii=False),
                        created_at,
                    ))
            insert_cursor = connection.executemany(
                """
                INSERT OR IGNORE INTO order_records(
                    business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                records,
            )
            inserted = insert_cursor.rowcount
            duplicates = len(records) - inserted
            results.append(
                {
                    "business_date": business_date,
                    "inserted_orders": inserted,
                    "duplicate_orders": duplicates,
                    "import_batch_id": import_batch_id,
                    "file_duplicate": False,
                }
            )
        _refresh_customer_daily_metrics(connection, station_name, list(business_workbooks))
    log_operation("orders_imported", f"订单导入完成：{filename}，覆盖 {len(results)} 个业务日")
    return results


def existing_import_hashes(file_hashes: set[str], station_name: str = "盈曦建北加油站") -> set[str]:
    """Return duplicate hashes with one connection and one query per source table."""
    hashes = {str(value) for value in file_hashes if str(value)}
    if len(hashes) > 400:
        ordered = sorted(hashes)
        return set().union(*(existing_import_hashes(set(ordered[start:start + 400]), station_name) for start in range(0, len(ordered), 400)))
    if not hashes:
        return set()
    ensure_runtime_dirs()
    placeholders = ",".join("?" for _ in hashes)
    params = (station_name, *sorted(hashes))
    found: set[str] = set()
    with connect() as connection:
        for table in ("order_import_batches", "shift_report_imports"):
            rows = connection.execute(
                f"SELECT file_hash FROM {table} WHERE station_name = ? AND file_hash IN ({placeholders})",
                params,
            ).fetchall()
            found.update(str(row["file_hash"]) for row in rows)
        rows = connection.execute(
            f"""
            SELECT r.file_hash FROM customer_references r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.file_hash IN ({placeholders})
            """,
            params,
        ).fetchall()
        found.update(str(row["file_hash"]) for row in rows)
    return found


def import_hash_exists(file_hash: str, station_name: str = "盈曦建北加油站") -> bool:
    """Read-only duplicate check used outside batch smart-import preview."""
    return file_hash in existing_import_hashes({file_hash}, station_name)


def list_import_batches(station_name: str = "盈曦建北加油站") -> list[dict[str, Any]]:
    """List order import batches with the business days and order counts they still contribute."""
    ensure_runtime_dirs()
    with connect() as connection:
        batches = connection.execute(
            """
            SELECT id, filename, created_at
            FROM order_import_batches
            WHERE station_name = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (station_name,),
        ).fetchall()
        rows = connection.execute(
            """
            SELECT r.import_batch_id, d.business_date, r.order_type, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ?
            GROUP BY r.import_batch_id, d.business_date, r.order_type
            """,
            (station_name,),
        ).fetchall()
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        batch = grouped.setdefault(
            str(row["import_batch_id"]),
            {"business_dates": set(), "order_counts": {"fuel": 0, "recharge": 0, "store": 0}},
        )
        batch["business_dates"].add(str(row["business_date"]))
        batch["order_counts"][str(row["order_type"])] += int(row["count"])
    result = []
    for row in batches:
        aggregate = grouped.get(str(row["id"]), {"business_dates": set(), "order_counts": {"fuel": 0, "recharge": 0, "store": 0}})
        order_counts = aggregate["order_counts"]
        result.append(
            {
                "id": str(row["id"]),
                "filename": str(row["filename"]),
                "created_at": str(row["created_at"]),
                "business_dates": sorted(aggregate["business_dates"]),
                "order_counts": {**order_counts, "total": sum(order_counts.values())},
            }
        )
    return result


def source_batches_for_business_day(business_date: str, station_name: str = "盈曦建北加油站") -> list[dict[str, Any]]:
    """List the import batches (orders and shift report) that still contribute to one business day."""
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT b.id, b.filename, b.created_at, r.order_type, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            JOIN order_import_batches b ON b.id = r.import_batch_id
            WHERE d.station_name = ? AND d.business_date = ?
            GROUP BY b.id, r.order_type
            ORDER BY b.created_at, b.rowid
            """,
            (station_name, business_date_text(business_date)),
        ).fetchall()
        shift_rows = connection.execute(
            """
            SELECT r.id, r.filename, r.shift_date, r.gun_payload_json, r.created_at
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.station_name = ? AND d.business_date = ?
            ORDER BY r.created_at, r.rowid
            """,
            (station_name, business_date_text(business_date)),
        ).fetchall()
    grouped: dict[str, dict[str, Any]] = {}
    for row in rows:
        batch = grouped.setdefault(
            str(row["id"]),
            {
                "kind": "order",
                "id": str(row["id"]),
                "filename": str(row["filename"]),
                "created_at": str(row["created_at"]),
                "order_counts": {"fuel": 0, "recharge": 0, "store": 0},
            },
        )
        batch["order_counts"][str(row["order_type"])] += int(row["count"])
    batches = [
        {**batch, "order_counts": {**batch["order_counts"], "total": sum(batch["order_counts"].values())}}
        for batch in grouped.values()
    ]
    for row in shift_rows:
        try:
            gun_count = len(json.loads(str(row["gun_payload_json"] or "{}")).get("guns") or [])
        except json.JSONDecodeError:
            gun_count = 0
        batches.append(
            {
                "kind": "shift_report",
                "id": str(row["id"]),
                "filename": str(row["filename"]),
                "created_at": str(row["created_at"]),
                "shift_date": str(row["shift_date"]),
                "gun_count": gun_count,
            }
        )
    return sorted(batches, key=lambda item: str(item["created_at"]))


def list_stations_with_counts() -> list[dict[str, Any]]:
    """List configured stations with their business-day counts for station management.

    Only business days that still have order records are counted, matching the
    business_days() day-list semantics: deleting every import batch empties the
    count even though the bare business_days rows are kept on purpose.
    """
    ensure_runtime_dirs()
    settings = station_settings()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT d.station_name, COUNT(*) AS count
            FROM business_days d
            WHERE EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            GROUP BY d.station_name
            """
        ).fetchall()
    counts = {str(row["station_name"]): int(row["count"]) for row in rows}
    return [
        {
            "station_name": name,
            "business_day_count": counts.get(name, 0),
            "active": name == settings["active_station"],
        }
        for name in settings["stations"]
    ]


def purge_business_day_reports(station_name: str, business_dates: list[str]) -> dict[str, Any]:
    """删除业务日已生成的报表：数据库登记 + 磁盘文件。原始上传文件始终保留。

    报表是来源数据的派生物；来源被删除后旧报表即失效文件，随删除一并清理，
    用户修正数据后重新生成即可。数据库行先删，磁盘清理失败（如文件被 Excel
    占用）只留文件、不影响删除流程。
    """
    ensure_runtime_dirs()
    dates = [business_date_text(value) for value in business_dates]
    if not dates:
        return {"batches": 0, "files": 0, "dirs_removed": 0}
    placeholders = ",".join("?" for _ in dates)
    with connect() as connection:
        file_rows = connection.execute(
            f"""
            SELECT f.file_path
            FROM report_files f
            JOIN report_batches b ON b.id = f.batch_id
            WHERE b.station_name = ? AND b.business_date IN ({placeholders})
            """,
            (station_name, *dates),
        ).fetchall()
        batch_count = int(
            connection.execute(
                f"SELECT COUNT(*) AS count FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders})",
                (station_name, *dates),
            ).fetchone()["count"]
        )
        connection.execute(
            f"DELETE FROM report_files WHERE batch_id IN (SELECT id FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders}))",
            (station_name, *dates),
        )
        connection.execute(
            f"DELETE FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders})",
            (station_name, *dates),
        )
    root = reports_dir().resolve()
    batch_dirs: set[Path] = set()
    for row in file_rows:
        path = (project_root() / str(row['file_path'])).resolve()
        if root not in path.parents:
            continue
        try:
            path.unlink(missing_ok=True)
            batch_dirs.add(path.parent)
        except OSError:
            pass
    dirs_removed = 0
    for directory in sorted(batch_dirs):
        if directory == root:
            continue
        try:
            directory.rmdir()  # Never recursively remove unregistered/shared files.
            dirs_removed += 1
        except OSError:
            continue
    for date in dates:
        try:
            (root / safe_dirname(station_name, "加油站") / date).rmdir()
        except OSError:
            pass
    if batch_count:
        log_operation(
            "business_day_reports_purged",
            f"{'、'.join(dates)} 随来源删除一并清理 {batch_count} 个报表批次（{len(file_rows)} 个文件）",
            level="warning",
        )
    return {"batches": batch_count, "files": len(file_rows), "dirs_removed": dirs_removed}


def delete_import_batch(batch_id: str, station_name: str = "盈曦建北加油站") -> dict[str, Any] | None:
    """Remove the order records contributed by one import batch, keeping the stored file copy.

    Duplicate order numbers were attributed to the earliest batch at import time
    (INSERT OR IGNORE), so deleting a later batch never touches earlier orders.
    Shift reports, sessions, customer references and manual supplements are
    intentionally left in place. A shift-report-only day remains visible in
    history so the user can delete or replace that source independently.
    """
    ensure_runtime_dirs()
    with connect() as connection:
        batch = connection.execute(
            "SELECT id, filename FROM order_import_batches WHERE id = ? AND station_name = ?",
            (batch_id, station_name),
        ).fetchone()
        if not batch:
            return None
        affected = connection.execute(
            """
            SELECT d.business_date, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.import_batch_id = ? AND d.station_name = ?
            GROUP BY d.business_date
            ORDER BY d.business_date
            """,
            (batch_id, station_name),
        ).fetchall()
        connection.execute(
            """
            DELETE FROM order_records
            WHERE import_batch_id = ?
              AND business_day_id IN (SELECT id FROM business_days WHERE station_name = ?)
            """,
            (batch_id, station_name),
        )
        connection.execute(
            "DELETE FROM order_import_batches WHERE id = ? AND station_name = ?",
            (batch_id, station_name),
        )
        remaining_by_date: dict[str, int] = {}
        if affected:
            placeholders = ",".join("?" for _ in affected)
            remaining = connection.execute(
                f"""
                SELECT d.business_date, COUNT(*) AS count
                FROM order_records r
                JOIN business_days d ON d.id = r.business_day_id
                WHERE d.station_name = ? AND d.business_date IN ({placeholders})
                GROUP BY d.business_date
                """,
                (station_name, *[str(row["business_date"]) for row in affected]),
            ).fetchall()
            remaining_by_date = {str(row["business_date"]): int(row["count"]) for row in remaining}
        _refresh_customer_daily_metrics(connection, station_name, [str(row["business_date"]) for row in affected])
    purged = purge_business_day_reports(station_name, [str(row["business_date"]) for row in affected])
    business_dates = [
        {
            "business_date": str(row["business_date"]),
            "deleted_orders": int(row["count"]),
            "remaining_orders": remaining_by_date.get(str(row["business_date"]), 0),
        }
        for row in affected
    ]
    deleted_orders = sum(item["deleted_orders"] for item in business_dates)
    dates_text = "、".join(item["business_date"] for item in business_dates) or "无"
    log_operation(
        "orders_import_deleted",
        f"删除上传批次：{batch['filename']}，移除 {deleted_orders} 条订单，涉及业务日 {dates_text}，清理 {purged['batches']} 个报表批次",
        level="warning",
    )
    return {
        "batch_id": str(batch["id"]),
        "filename": str(batch["filename"]),
        "deleted_orders": deleted_orders,
        "business_dates": business_dates,
        "remaining_days": [item["business_date"] for item in business_dates if item["remaining_orders"] > 0],
        "reports_invalidated": purged["batches"],
        "report_files_removed": purged["files"],
    }


def record_shift_report_import(
    filename: str,
    file_hash: str,
    stored_path: Path,
    report: ShiftReport,
    business_date: str | None = None,
    station_name: str = "盈曦建北加油站",
) -> dict[str, Any]:
    """Persist one parsed shift report as the single effective report of its business day.

    The business day comes from the shift date printed on the report unless the
    user overrides it; re-importing for the same day replaces the previous
    report (the old row is removed and the replacement is logged).
    """
    ensure_runtime_dirs()
    target_date = business_date_text(business_date) if business_date else business_date_text(report.shift_date)
    created_at = now_text()
    with connect() as connection:
        duplicate = connection.execute(
            "SELECT id, business_day_id FROM shift_report_imports WHERE station_name = ? AND file_hash = ? ORDER BY created_at LIMIT 1",
            (station_name, file_hash),
        ).fetchone()
        if duplicate:
            row = connection.execute(
                "SELECT business_date FROM business_days WHERE id = ?",
                (int(duplicate["business_day_id"]),),
            ).fetchone()
            log_operation("shift_report_import_duplicate", f"综合班报表已导入：{filename}")
            return {
                "import_id": str(duplicate["id"]),
                "business_date": str(row["business_date"]) if row else target_date,
                "shift_date": report.shift_date,
                "gun_count": len(report.guns),
                "file_duplicate": True,
                "replaced": False,
                "warnings": list(report.warnings),
            }
        day_id = _business_day_id(connection, target_date, station_name)
        replaced = connection.execute(
            "SELECT id, filename FROM shift_report_imports WHERE business_day_id = ?",
            (day_id,),
        ).fetchone()
        if replaced:
            connection.execute("DELETE FROM shift_report_imports WHERE id = ?", (str(replaced["id"]),))
        import_id = f"shiftreport_{file_hash[:16]}_{uuid4().hex[:8]}"
        connection.execute(
            """
            INSERT INTO shift_report_imports(
                id, business_day_id, station_name, filename, file_hash, stored_path,
                shift_label, shift_date, shift_start, shift_end, report_station_name,
                gun_payload_json, oil_payload_json, tank_payload_json, finance_payload_json,
                warnings_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                import_id,
                day_id,
                station_name,
                filename,
                file_hash,
                _rel(stored_path),
                report.shift_label,
                report.shift_date,
                report.shift_start,
                report.shift_end,
                report.station_name,
                json.dumps({"guns": report.guns, "total": report.gun_total}, ensure_ascii=False),
                json.dumps({"oils": report.oils, "total": report.oil_total}, ensure_ascii=False),
                json.dumps({"tanks": report.tanks, "total": report.tank_total}, ensure_ascii=False),
                json.dumps({"rows": report.finance, "total": report.finance_total}, ensure_ascii=False),
                json.dumps(list(report.warnings), ensure_ascii=False),
                created_at,
            ),
        )
        connection.execute(
            "UPDATE business_days SET shift_report_mode = 'available', status = 'open', updated_at = ? WHERE id = ?",
            (created_at, day_id),
        )
        connection.execute(
            """
            UPDATE report_batches
            SET needs_regeneration = 1
            WHERE station_name = ? AND business_date = ? AND needs_regeneration = 0
            """,
            (station_name, target_date),
        )
    if replaced:
        log_operation(
            "shift_report_import_replaced",
            f"{target_date} 综合班报表重传替换：{replaced['filename']} → {filename}",
            level="warning",
        )
    else:
        log_operation("shift_report_imported", f"{target_date} 导入综合班报表：{filename}")
    return {
        "import_id": import_id,
        "business_date": target_date,
        "shift_date": report.shift_date,
        "gun_count": len(report.guns),
        "file_duplicate": False,
        "replaced": bool(replaced),
        "warnings": list(report.warnings),
    }


def _shift_report_from_row(row: sqlite3.Row, business_date: str) -> dict[str, Any]:
    gun_payload = json.loads(str(row["gun_payload_json"] or "{}"))
    oil_payload = json.loads(str(row["oil_payload_json"] or "{}"))
    tank_payload = json.loads(str(row["tank_payload_json"] or "{}"))
    finance_payload = json.loads(str(row["finance_payload_json"] or "{}"))
    return {
        "id": str(row["id"]),
        "business_date": business_date,
        "station_name": str(row["station_name"]),
        "filename": str(row["filename"]),
        "file_hash": str(row["file_hash"]),
        "stored_path": str(row["stored_path"]),
        "shift_label": str(row["shift_label"]),
        "shift_date": str(row["shift_date"]),
        "shift_start": str(row["shift_start"]),
        "shift_end": str(row["shift_end"]),
        "report_station_name": str(row["report_station_name"]),
        "guns": gun_payload.get("guns") or [],
        "gun_total": gun_payload.get("total") or {},
        "oils": oil_payload.get("oils") or [],
        "oil_total": oil_payload.get("total") or {},
        "tanks": tank_payload.get("tanks") or [],
        "tank_total": tank_payload.get("total") or {},
        "finance": finance_payload.get("rows") or [],
        "finance_total": finance_payload.get("total") or {},
        "warnings": json.loads(str(row["warnings_json"] or "[]")),
        "created_at": str(row["created_at"]),
    }


def shift_report_for_business_day(business_date: str, station_name: str = "盈曦建北加油站") -> dict[str, Any] | None:
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT r.*, d.business_date
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            """,
            (station_name, business_date_text(business_date)),
        ).fetchone()
    return _shift_report_from_row(row, str(row["business_date"])) if row else None


def shift_reports_for_business_days(business_dates: list[str], station_name: str = "盈曦建北加油站") -> dict[str, dict[str, Any]]:
    dates = sorted({business_date_text(day) for day in business_dates})
    if len(dates) > 400:
        return {day: value for start in range(0, len(dates), 400) for day, value in shift_reports_for_business_days(dates[start:start + 400], station_name).items()}
    if not dates:
        return {}
    ensure_runtime_dirs()
    placeholders = ','.join('?' for _ in dates)
    with connect() as connection:
        rows = connection.execute(f"SELECT r.*, d.business_date FROM shift_report_imports r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.station_name=? AND d.business_date IN ({placeholders})", (station_name, station_name, *dates)).fetchall()
    return {row['business_date']: _shift_report_from_row(row, row['business_date']) for row in rows}


def list_shift_report_imports(station_name: str = "盈曦建北加油站") -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT r.id, r.filename, r.shift_label, r.shift_date, r.gun_payload_json, r.created_at, d.business_date
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.station_name = ?
            ORDER BY r.created_at DESC, r.rowid DESC
            """,
            (station_name,),
        ).fetchall()
    result = []
    for row in rows:
        try:
            gun_count = len(json.loads(str(row["gun_payload_json"] or "{}")).get("guns") or [])
        except json.JSONDecodeError:
            gun_count = 0
        result.append(
            {
                "id": str(row["id"]),
                "filename": str(row["filename"]),
                "business_date": str(row["business_date"]),
                "shift_date": str(row["shift_date"]),
                "shift_label": str(row["shift_label"]),
                "gun_count": gun_count,
                "created_at": str(row["created_at"]),
            }
        )
    return result


def delete_shift_report_import(import_id: str, station_name: str = "盈曦建北加油站") -> dict[str, Any] | None:
    """Remove one shift report import and invalidate reports derived from its business day."""
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT r.id, r.filename, d.business_date
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.id = ? AND r.station_name = ?
            """,
            (import_id, station_name),
        ).fetchone()
        if not row:
            return None
        business_date = str(row["business_date"])
        connection.execute("DELETE FROM shift_report_imports WHERE id = ?", (import_id,))
        connection.execute(
            "UPDATE business_days SET shift_report_mode = 'pending', status = 'open', updated_at = ? WHERE station_name = ? AND business_date = ?",
            (now_text(), station_name, business_date),
        )
    purged = purge_business_day_reports(station_name, [business_date])
    log_operation(
        "shift_report_import_deleted",
        f"删除综合班报表：{row['filename']}（业务日 {business_date}），清理 {purged['batches']} 个报表批次",
        level="warning",
    )
    return {
        "import_id": str(row["id"]),
        "filename": str(row["filename"]),
        "business_date": business_date,
        "reports_invalidated": purged["batches"],
        "report_files_removed": purged["files"],
    }


def confirm_shift_report(business_date: str, confirmed_by: str = "", station_name: str = "盈曦建北加油站") -> dict[str, Any]:
    """Mark the business day confirmed once its shift report is in place."""
    report = shift_report_for_business_day(business_date, station_name)
    if report is None:
        raise ValueError("该业务日尚未导入综合班报表，无法确认班报。")
    current = now_text()
    with connect() as connection:
        day_id = _business_day_id(connection, business_date_text(business_date), station_name)
        connection.execute(
            "UPDATE business_days SET status = 'confirmed', shift_report_mode = 'available', updated_at = ? WHERE id = ?",
            (current, day_id),
        )
    confirmer = str(confirmed_by).strip()
    log_operation("shift_report_confirmed", f"{business_date_text(business_date)} 班报已确认" + (f"（确认人：{confirmer}）" if confirmer else ""))
    return {
        "business_date": business_date_text(business_date),
        "business_day_status": "confirmed",
        "confirmed_by": confirmer,
        "confirmed_at": current,
        "shift_report": report,
    }


def business_day_data_flags(business_dates: list[str], station_name: str = "盈曦建北加油站") -> dict[str, dict[str, bool]]:
    """Flag whether each business day has shift sessions or archived report batches."""
    flags = {business_date_text(day): {"has_shift": False, "has_reports": False} for day in business_dates}
    if len(flags) > 400:
        dates = sorted(flags)
        return {day: value for start in range(0, len(dates), 400) for day, value in business_day_data_flags(dates[start:start + 400], station_name).items()}
    if not flags:
        return flags
    placeholders = ",".join("?" for _ in flags)
    with connect() as connection:
        shift_rows = connection.execute(
            f"""
            SELECT DISTINCT d.business_date
            FROM shift_sessions s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date IN ({placeholders})
            """,
            (station_name, *flags),
        ).fetchall()
        # Business-day report batches store a synthetic "business-day:{date}:{folder}"
        # upload_id (see record_business_day_report_batch); match on the business_date
        # and station_name columns, which both report batch writers always populate.
        report_rows = connection.execute(
            f"SELECT DISTINCT business_date FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders})",
            (station_name, *flags),
        ).fetchall()
    for row in shift_rows:
        flags[str(row["business_date"])]["has_shift"] = True
    for row in report_rows:
        flags[str(row["business_date"])]["has_reports"] = True
    return flags


def load_business_day_workbook(business_date: str, station_name: str = "盈曦建北加油站") -> OrderWorkbook | None:
    ensure_runtime_dirs()
    frames: dict[str, list[dict[str, Any]]] = {"fuel": [], "recharge": [], "store": []}
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT r.order_type, r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY r.id
            """,
            (station_name, business_date_text(business_date)),
        ).fetchall()
    if not rows:
        return None
    for row in rows:
        frames[str(row["order_type"])].append(json.loads(str(row["payload_json"])))
    return OrderWorkbook(
        path=f"sqlite://{station_name}/{business_date_text(business_date)}",
        fuel=pd.DataFrame(frames["fuel"]),
        recharge=pd.DataFrame(frames["recharge"]),
        store=pd.DataFrame(frames["store"]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def fuel_price_tier_history(station_name: str) -> list[dict[str, Any]]:
    """返回本站全部已导入油品订单的档位聚合字段，用于快报明细的前日对比与累计。

    只做轻量字段抽取（业务日、油品、油量、优惠价、状态），价位档位聚合由报表层完成。
    """
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT d.business_date AS business_date, r.payload_json AS payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.order_type = 'fuel' AND d.station_name = ?
            ORDER BY d.business_date, r.id
            """,
            (station_name,),
        ).fetchall()
    history: list[dict[str, Any]] = []
    for row in rows:
        try:
            payload = json.loads(str(row["payload_json"]))
        except (TypeError, ValueError):
            continue
        history.append(
            {
                "business_date": str(row["business_date"]),
                "oil": payload.get("油号", ""),
                "volume": payload.get("油量(升)", ""),
                "tier_price": payload.get("本次优惠价(元/升)") or payload.get("挂牌价(元/升)"),
                "order_status": payload.get("订单状态", ""),
                "cancel_status": payload.get("消单状态", ""),
            }
        )
    return history


def business_day_state(business_date: str, station_name: str = "盈曦建北加油站") -> dict[str, str]:
    """Return the persisted workflow state for one business day."""
    ensure_runtime_dirs()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT status, shift_report_mode
            FROM business_days
            WHERE station_name = ? AND business_date = ?
            """,
            (station_name, business_date_text(business_date)),
        ).fetchone()
    return {
        "status": str(row["status"]) if row else "open",
        "shift_report_mode": str(row["shift_report_mode"]) if row else "pending",
    }


def skip_shift_report(business_date: str, station_name: str = "盈曦建北加油站") -> dict[str, str]:
    """Persist an explicit decision to generate this business day from orders only."""
    ensure_runtime_dirs()
    report_date = business_date_text(business_date)
    current = now_text()
    with connect() as connection:
        row = connection.execute(
            """
            SELECT d.id
            FROM business_days d
            WHERE d.station_name = ? AND d.business_date = ?
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            """,
            (station_name, report_date),
        ).fetchone()
        if not row:
            raise ValueError("该业务日没有可用订单数据，不能跳过班报。")
        shift_exists = connection.execute(
            "SELECT 1 FROM shift_report_imports WHERE business_day_id = ?",
            (int(row["id"]),),
        ).fetchone()
        if shift_exists:
            raise ValueError("该业务日已导入综合班报，无需跳过。")
        connection.execute(
            "UPDATE business_days SET shift_report_mode = 'skipped', updated_at = ? WHERE id = ?",
            (current, int(row["id"])),
        )
    log_operation("shift_report_skipped", f"{report_date} 确认暂不上传综合班报，报表将仅使用订单数据。", level="warning")
    return {"business_date": report_date, "shift_report_mode": "skipped"}


def business_days(station_name: str = "盈曦建北加油站", limit: int = 120) -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT business_date, status, updated_at
            FROM business_days d
            WHERE station_name = ?
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (station_name, limit),
        ).fetchall()
    return [dict(row) for row in rows]


def analytics_business_days(station_name: str = "盈曦建北加油站", cutoff: str | None = None) -> list[dict[str, Any]]:
    """经营分析用：当前站点所有有订单的业务日，升序，不受 120 条上限约束。"""
    ensure_runtime_dirs()
    query = """
        SELECT business_date, status
        FROM business_days d
        WHERE station_name = ?
          AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
    """
    params: list[Any] = [station_name]
    if cutoff:
        query += " AND business_date <= ?"
        params.append(business_date_text(cutoff))
    query += " ORDER BY business_date ASC"
    with connect() as connection:
        rows = connection.execute(query, params).fetchall()
    return [{"business_date": str(row["business_date"]), "status": str(row["status"])} for row in rows]


def business_day_history_metadata(
    station_name: str = "盈曦建北加油站", limit: int = 120
) -> list[dict[str, Any]]:
    """Return history rows that still have orders or an independently stored shift report."""
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT
                d.business_date,
                d.status,
                d.shift_report_mode,
                d.updated_at,
                (SELECT COUNT(*) FROM order_records r WHERE r.business_day_id = d.id) AS order_count,
                (SELECT MIN(r.payment_time) FROM order_records r WHERE r.business_day_id = d.id) AS first_payment_time,
                (SELECT MAX(r.payment_time) FROM order_records r WHERE r.business_day_id = d.id) AS last_payment_time,
                CASE WHEN EXISTS (
                    SELECT 1 FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?
                ) THEN 1 ELSE 0 END AS has_shift_report,
                (SELECT COUNT(DISTINCT r.import_batch_id) FROM order_records r WHERE r.business_day_id = d.id)
                + (SELECT COUNT(*) FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?)
                AS source_count
            FROM business_days d
            WHERE d.station_name = ?
              AND (
                EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
                OR EXISTS (SELECT 1 FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?)
              )
            ORDER BY d.business_date DESC
            LIMIT ?
            """,
            (station_name, station_name, station_name, station_name, limit),
        ).fetchall()
    return [
        {
            **dict(row),
            "order_count": int(row["order_count"]),
            "has_shift_report": bool(row["has_shift_report"]),
            "source_count": int(row["source_count"]),
        }
        for row in rows
    ]


def latest_business_day(station_name: str = "盈曦建北加油站") -> str | None:
    days = business_days(station_name, limit=1)
    return str(days[0]["business_date"]) if days else None


def _nullable_number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def record_reference_import(
    business_date: str,
    filename: str,
    file_hash: str,
    stored_path: Path,
    reference: dict[str, Any],
    station_name: str = "盈曦建北加油站",
) -> None:
    """Store customer-supplied daily reports as immutable comparison baselines."""
    ensure_runtime_dirs()
    report_type = str(reference["report_type"])
    summary = dict(reference["summary"])
    with connect() as connection:
        day_id = _business_day_id(connection, business_date_text(business_date), station_name)
        connection.execute(
            """
            INSERT INTO customer_references(
                business_day_id, report_type, filename, file_hash, stored_path, summary_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(business_day_id, report_type, file_hash) DO UPDATE SET
                filename = excluded.filename,
                stored_path = excluded.stored_path,
                summary_json = excluded.summary_json,
                imported_at = excluded.imported_at
            """,
            (day_id, report_type, filename, file_hash, _rel(stored_path), json.dumps(summary, ensure_ascii=False), now_text()),
        )
    log_operation("customer_reference_imported", f"{business_date_text(business_date)} 导入只读{report_type}对照表")


def references_for_business_day(
    business_date: str,
    station_name: str = "盈曦建北加油站",
) -> dict[str, dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT r.report_type, r.filename, r.stored_path, r.summary_json, r.imported_at
            FROM customer_references r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY r.id DESC
            """,
            (station_name, business_date_text(business_date)),
        ).fetchall()
    result: dict[str, dict[str, Any]] = {}
    for row in rows:
        report_type = str(row["report_type"])
        if report_type in result:
            continue
        result[report_type] = {
            "filename": str(row["filename"]),
            "stored_path": str(row["stored_path"]),
            "imported_at": str(row["imported_at"]),
            "summary": json.loads(str(row["summary_json"])),
            "read_only": True,
        }
    return result


def manual_supplements_for_business_day(
    business_date: str,
    station_name: str = "盈曦建北加油站",
) -> dict[str, dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT s.category, s.payload_json, s.recorded_by, s.reason, s.created_at, s.updated_at
            FROM manual_supplements s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY s.category
            """,
            (station_name, business_date_text(business_date)),
        ).fetchall()
    return {
        str(row["category"]): {
            "category": str(row["category"]),
            "data": json.loads(str(row["payload_json"])),
            "recorded_by": str(row["recorded_by"]),
            "reason": str(row["reason"]),
            "created_at": str(row["created_at"]),
            "updated_at": str(row["updated_at"]),
        }
        for row in rows
    }


def save_manual_supplement(
    business_date: str,
    category: str,
    data: dict[str, Any],
    *,
    recorded_by: str = "",
    reason: str = "",
    station_name: str = "盈曦建北加油站",
) -> dict[str, Any]:
    ensure_runtime_dirs()
    category_text = str(category).strip()
    if not category_text:
        raise ValueError("补录分类不能为空")
    current = now_text()
    with connect() as connection:
        day_id = _business_day_id(connection, business_date_text(business_date), station_name)
        connection.execute(
            """
            INSERT INTO manual_supplements(
                business_day_id, category, payload_json, recorded_by, reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(business_day_id, category) DO UPDATE SET
                payload_json = excluded.payload_json,
                recorded_by = excluded.recorded_by,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (
                day_id,
                category_text,
                json.dumps(data, ensure_ascii=False),
                str(recorded_by).strip(),
                str(reason).strip(),
                current,
                current,
            ),
        )
    log_operation("manual_supplement_saved", f"{business_date_text(business_date)} 保存{category_text}补录")
    return manual_supplements_for_business_day(business_date, station_name)[category_text]


def delete_manual_supplement(
    business_date: str,
    category: str,
    station_name: str = "盈曦建北加油站",
) -> bool:
    """删除某业务日的一条人工补录；返回是否真的删除了记录。

    用于“清除已保存明细，恢复系统推导/订单推导预填”。删除后该业务日
    恢复为未补录状态，预览与报表重新走默认推导路径。
    """
    ensure_runtime_dirs()
    category_text = str(category).strip()
    with connect() as connection:
        cursor = connection.execute(
            """
            DELETE FROM manual_supplements
            WHERE business_day_id = (
                SELECT id FROM business_days WHERE station_name = ? AND business_date = ?
            )
              AND category = ?
            """,
            (station_name, business_date_text(business_date), category_text),
        )
        deleted = cursor.rowcount > 0
    if deleted:
        log_operation(
            "manual_supplement_deleted",
            f"{business_date_text(business_date)} 删除{category_text}补录",
            level="warning",
        )
    return deleted


def _shift_session_id(connection: sqlite3.Connection, business_date: str, station_name: str) -> int:
    day_id = _business_day_id(connection, business_date_text(business_date), station_name)
    current = now_text()
    connection.execute(
        """
        INSERT INTO shift_sessions(business_day_id, status, created_at, updated_at)
        VALUES (?, 'draft', ?, ?)
        ON CONFLICT(business_day_id) DO NOTHING
        """,
        (day_id, current, current),
    )
    row = connection.execute("SELECT id FROM shift_sessions WHERE business_day_id = ?", (day_id,)).fetchone()
    return int(row["id"])


def shift_for_business_day(business_date: str, station_name: str = "盈曦建北加油站") -> dict[str, Any] | None:
    ensure_runtime_dirs()
    with connect() as connection:
        session = connection.execute(
            """
            SELECT s.*, d.status AS business_day_status FROM shift_sessions s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            """,
            (station_name, business_date_text(business_date)),
        ).fetchone()
        if not session:
            return None
        guns = connection.execute(
            "SELECT gun_no, oil, start_meter, end_meter, returned_liters, note, handover_status, takeover_status FROM shift_gun_readings WHERE session_id = ? ORDER BY gun_no",
            (session["id"],),
        ).fetchall()
        tanks = connection.execute(
            """
            SELECT tank_no, oil, opening_total_height, opening_water_height, opening_liters, incoming_liters,
                   transfer_liters, closing_total_height, closing_liters
            FROM shift_tank_readings WHERE session_id = ? ORDER BY tank_no, oil
            """,
            (session["id"],),
        ).fetchall()
    return {
        "business_date": business_date_text(business_date),
        "status": str(session["status"]),
        "business_day_status": str(session["business_day_status"]),
        "shift_start": session["shift_start"] or "",
        "shift_end": session["shift_end"] or "",
        "handover_leader": session["handover_leader"] or "",
        "handover_employee_id": session["handover_employee_id"] or "",
        "takeover_leader": session["takeover_leader"] or "",
        "takeover_employee_id": session["takeover_employee_id"] or "",
        "cash_actual": session["cash_actual"],
        "return_reason": session["return_reason"] or "",
        "gun_rows": [dict(row) for row in guns],
        "tank_rows": [dict(row) for row in tanks],
    }


def save_shift_draft(business_date: str, payload: dict[str, Any], station_name: str = "盈曦建北加油站") -> dict[str, Any]:
    """Persist partial per-gun handover input without promoting it to a submitted shift."""
    ensure_runtime_dirs()
    with connect() as connection:
        session_id = _shift_session_id(connection, business_date, station_name)
        session = connection.execute("SELECT status FROM shift_sessions WHERE id = ?", (session_id,)).fetchone()
        if session and session["status"] == "confirmed":
            raise ValueError("已确认接班的班次已锁定；请先退回修改。")
        current = now_text()
        connection.execute(
            """
            UPDATE shift_sessions
            SET status = CASE WHEN status = 'handover_pending_takeover' THEN status ELSE 'draft' END,
                shift_start = ?, shift_end = ?, cash_actual = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.get("shift_start") or "",
                payload.get("shift_end") or "",
                _nullable_number(payload.get("cash_actual")),
                current,
                session_id,
            ),
        )
        connection.execute(
            """
            UPDATE business_days
            SET status = CASE WHEN status = 'handover_pending_takeover' THEN status ELSE 'open' END,
                updated_at = ?
            WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)
            """,
            (current, session_id),
        )
        for row in payload.get("gun_rows", []):
            connection.execute(
                """
                INSERT INTO shift_gun_readings(
                    session_id, gun_no, oil, start_meter, end_meter, returned_liters, note, handover_status, takeover_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', 'pending')
                ON CONFLICT(session_id, gun_no) DO UPDATE SET
                    oil = excluded.oil, start_meter = excluded.start_meter, end_meter = excluded.end_meter,
                    returned_liters = excluded.returned_liters, note = excluded.note,
                    handover_status = CASE
                        WHEN shift_gun_readings.handover_status = 'submitted' THEN 'submitted'
                        ELSE 'draft'
                    END
                """,
                (
                    session_id,
                    int(row["gun_no"]),
                    row.get("oil") or row.get("product") or "未知油品",
                    _nullable_number(row.get("start_meter")),
                    _nullable_number(row.get("end_meter")),
                    _nullable_number(row.get("returned_liters")),
                    row.get("note") or "",
                ),
            )
        tank_rows = payload.get("tank_rows")
        if tank_rows is not None:
            normalized_tanks = []
            seen_tanks: set[tuple[int, str]] = set()
            for row in tank_rows:
                tank_no = int(row["tank_no"])
                oil = str(row.get("oil") or row.get("product") or "").strip()
                if tank_no <= 0:
                    raise ValueError("实体油罐罐号需为正整数。")
                if oil not in {"92#", "95#", "0#"}:
                    raise ValueError("实体油罐品种需为 92#、95# 或 0#。")
                key = (tank_no, oil)
                if key in seen_tanks:
                    raise ValueError(f"实体油罐 {tank_no}号罐·{oil} 重复。")
                seen_tanks.add(key)
                normalized_tanks.append({**row, "tank_no": tank_no, "oil": oil})
            connection.execute("DELETE FROM shift_tank_readings WHERE session_id = ?", (session_id,))
            for row in normalized_tanks:
                connection.execute(
                    """
                    INSERT INTO shift_tank_readings(
                        session_id, tank_no, oil, opening_total_height, opening_water_height, opening_liters,
                        incoming_liters, transfer_liters, closing_total_height, closing_liters
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        session_id, row["tank_no"], row["oil"],
                        _nullable_number(row.get("opening_total_height")), _nullable_number(row.get("opening_water_height")),
                        _nullable_number(row.get("opening_liters", row.get("opening_net_liters"))),
                        _nullable_number(row.get("incoming_liters", row.get("delivery_liters"))), _nullable_number(row.get("transfer_liters")),
                        _nullable_number(row.get("closing_total_height")), _nullable_number(row.get("closing_liters", row.get("closing_net_liters"))),
                    ),
                )
    log_operation("shift_draft_saved", f"{business_date_text(business_date)} 交班草稿已保存")
    return shift_for_business_day(business_date, station_name) or {}


def save_shift_handover(business_date: str, payload: dict[str, Any], station_name: str = "盈曦建北加油站") -> dict[str, Any]:
    ensure_runtime_dirs()
    with connect() as connection:
        session_id = _shift_session_id(connection, business_date, station_name)
        current = now_text()
        connection.execute(
            """
            UPDATE shift_sessions
            SET status = 'handover_pending_takeover', shift_start = ?, shift_end = ?, handover_leader = ?,
                handover_employee_id = ?, cash_actual = ?, return_reason = NULL, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.get("shift_start") or "",
                payload.get("shift_end") or "",
                payload.get("handover_leader") or "",
                payload.get("handover_employee_id") or "",
                _nullable_number(payload.get("cash_actual")),
                current,
                session_id,
            ),
        )
        connection.execute(
            "UPDATE business_days SET status = 'handover_pending_takeover', updated_at = ? WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)",
            (current, session_id),
        )
        for row in payload.get("gun_rows", []):
            connection.execute(
                """
                INSERT INTO shift_gun_readings(
                    session_id, gun_no, oil, start_meter, end_meter, returned_liters, note, handover_status, takeover_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 'submitted', 'pending')
                ON CONFLICT(session_id, gun_no) DO UPDATE SET
                    oil = excluded.oil, start_meter = excluded.start_meter, end_meter = excluded.end_meter,
                    returned_liters = excluded.returned_liters, note = excluded.note,
                    handover_status = 'submitted', takeover_status = 'pending'
                """,
                (
                    session_id,
                    int(row["gun_no"]),
                    row.get("oil") or row.get("product") or "未知油品",
                    _nullable_number(row.get("start_meter")),
                    _nullable_number(row.get("end_meter")),
                    _nullable_number(row.get("returned_liters")),
                    row.get("note") or "",
                ),
            )
        for row in payload.get("tank_rows", []):
            connection.execute(
                """
                INSERT INTO shift_tank_readings(
                    session_id, tank_no, oil, opening_total_height, opening_water_height, opening_liters,
                    incoming_liters, transfer_liters, closing_total_height, closing_liters
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, tank_no, oil) DO UPDATE SET
                    opening_total_height = excluded.opening_total_height, opening_water_height = excluded.opening_water_height,
                    opening_liters = excluded.opening_liters, incoming_liters = excluded.incoming_liters,
                    transfer_liters = excluded.transfer_liters, closing_total_height = excluded.closing_total_height,
                    closing_liters = excluded.closing_liters
                """,
                (
                    session_id, int(row["tank_no"]), row.get("oil") or row.get("product") or "未知油品",
                    _nullable_number(row.get("opening_total_height")), _nullable_number(row.get("opening_water_height")),
                    _nullable_number(row.get("opening_liters", row.get("opening_net_liters"))),
                    _nullable_number(row.get("incoming_liters", row.get("delivery_liters"))), _nullable_number(row.get("transfer_liters")),
                    _nullable_number(row.get("closing_total_height")), _nullable_number(row.get("closing_liters", row.get("closing_net_liters"))),
                ),
            )
    log_operation("shift_handover_submitted", f"{business_date_text(business_date)} 交班已提交")
    return shift_for_business_day(business_date, station_name) or {}


def confirm_shift_takeover(business_date: str, payload: dict[str, Any], station_name: str = "盈曦建北加油站") -> dict[str, Any]:
    takeover_leader = str(payload.get("takeover_leader") or "").strip()
    takeover_employee_id = str(payload.get("takeover_employee_id") or "").strip()
    if not takeover_leader or not takeover_employee_id:
        raise ValueError("请填写接班人和工号。")

    ensure_runtime_dirs()
    with connect() as connection:
        session_id = _shift_session_id(connection, business_date, station_name)
        gun_numbers = sorted({int(value) for value in payload.get("gun_numbers", [])})
        if gun_numbers:
            placeholders = ",".join("?" for _ in gun_numbers)
            eligible = connection.execute(
                f"""
                SELECT gun_no FROM shift_gun_readings
                WHERE session_id = ? AND gun_no IN ({placeholders})
                  AND handover_status = 'submitted' AND takeover_status = 'pending'
                """,
                (session_id, *gun_numbers),
            ).fetchall()
            if len(eligible) != len(gun_numbers):
                raise ValueError("所选油枪尚未提交交班或已经完成接班确认。")
            connection.execute(
                f"""
                UPDATE shift_gun_readings SET takeover_status = 'confirmed'
                WHERE session_id = ? AND gun_no IN ({placeholders})
                  AND handover_status = 'submitted' AND takeover_status = 'pending'
                """,
                (session_id, *gun_numbers),
            )
        gun_count = connection.execute(
            "SELECT COUNT(*) AS count FROM shift_gun_readings WHERE session_id = ?",
            (session_id,),
        ).fetchone()["count"]
        remaining = connection.execute(
            "SELECT COUNT(*) AS count FROM shift_gun_readings WHERE session_id = ? AND takeover_status != 'confirmed'",
            (session_id,),
        ).fetchone()["count"]
        if gun_count == 0:
            next_status = "draft"
        elif remaining == 0:
            next_status = "confirmed"
        else:
            next_status = "handover_pending_takeover"
        current = now_text()
        connection.execute(
            """
            UPDATE shift_sessions
            SET takeover_leader = ?, takeover_employee_id = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                takeover_leader, takeover_employee_id,
                next_status,
                current,
                session_id,
            ),
        )
        connection.execute(
            "UPDATE business_days SET status = ?, updated_at = ? WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)",
            (next_status, current, session_id),
        )
    log_operation("shift_takeover_confirmed", f"{business_date_text(business_date)} 接班复核已保存")
    return shift_for_business_day(business_date, station_name) or {}


def return_shift_handover(business_date: str, payload: dict[str, Any], station_name: str = "盈曦建北加油站") -> dict[str, Any]:
    """Return selected guns to the handover draft without discarding their entered readings."""
    gun_numbers = sorted({int(value) for value in payload.get("gun_numbers", []) if str(value).strip()})
    reason = str(payload.get("return_reason") or "").strip()
    if not gun_numbers:
        raise ValueError("请选择需要退回修改的油枪。")
    if not reason:
        raise ValueError("请填写退回修改原因。")

    ensure_runtime_dirs()
    with connect() as connection:
        session_id = _shift_session_id(connection, business_date, station_name)
        placeholders = ",".join("?" for _ in gun_numbers)
        existing = connection.execute(
            f"SELECT gun_no FROM shift_gun_readings WHERE session_id = ? AND gun_no IN ({placeholders})",
            (session_id, *gun_numbers),
        ).fetchall()
        if len(existing) != len(gun_numbers):
            raise ValueError("所选油枪尚未提交交班，不能退回修改。")
        current = now_text()
        connection.execute(
            f"""
            UPDATE shift_gun_readings
            SET handover_status = 'draft', takeover_status = 'returned'
            WHERE session_id = ? AND gun_no IN ({placeholders})
            """,
            (session_id, *gun_numbers),
        )
        connection.execute(
            """
            UPDATE shift_sessions
            SET status = 'draft', takeover_leader = ?, takeover_employee_id = ?,
                return_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (
                payload.get("takeover_leader") or "",
                payload.get("takeover_employee_id") or "",
                reason,
                current,
                session_id,
            ),
        )
        connection.execute(
            "UPDATE business_days SET status = 'open', updated_at = ? WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)",
            (current, session_id),
        )
    log_operation(
        "shift_handover_returned",
        f"{business_date_text(business_date)} {','.join(str(number) for number in gun_numbers)}号枪退回交班修改：{reason}",
    )
    return shift_for_business_day(business_date, station_name) or {}


def record_report_batch(upload_id: str, reports: dict[str, Path], station_name: str = "盈曦建北加油站") -> None:
    ensure_runtime_dirs()
    upload = upload_record(upload_id) or {}
    filename = str(upload.get("filename") or "")
    business_date = str(upload.get("business_date") or business_date_text(None))
    created_at = now_text()
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO report_batches(upload_id, filename, business_date, station_name, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (upload_id, filename, business_date, station_name, created_at),
        )
        batch_id = cursor.lastrowid
        connection.executemany(
            """
            INSERT INTO report_files(batch_id, report_type, filename, file_path, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (batch_id, report_type, path.name, _rel(path), created_at)
                for report_type, path in reports.items()
            ],
        )
    log_operation("reports_generated", f"已生成三张报表：{filename or upload_id}")


def record_business_day_report_batch(
    business_date: str,
    reports: dict[str, Path],
    station_name: str = "盈曦建北加油站",
    report_basis: str = "orders_and_shift",
) -> int:
    """Record a report batch generated from persisted business-day orders."""
    ensure_runtime_dirs()
    created_at = now_text()
    report_date = business_date_text(business_date)
    filename = f"业务日订单-{report_date}"
    batch_key = f"business-day:{report_date}:{next(iter(reports.values())).parent.name}"
    with connect() as connection:
        cursor = connection.execute(
            """
            INSERT INTO report_batches(upload_id, filename, business_date, station_name, report_basis, needs_regeneration, created_at)
            VALUES (?, ?, ?, ?, ?, 0, ?)
            """,
            (batch_key, filename, report_date, station_name, report_basis, created_at),
        )
        batch_id = int(cursor.lastrowid)
        connection.executemany(
            """
            INSERT INTO report_files(batch_id, report_type, filename, file_path, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            [
                (batch_id, report_type, path.name, _rel(path), created_at)
                for report_type, path in reports.items()
            ],
        )
    log_operation("business_day_reports_generated", f"{report_date} 业务日报表已归档")
    return batch_id


def report_history(station_name: str = "盈曦建北加油站") -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        batches = connection.execute(
            """
            SELECT id, upload_id, filename, business_date, report_basis, needs_regeneration, created_at
            FROM report_batches
            WHERE station_name = ?
            ORDER BY id DESC
            LIMIT 100
            """,
            (station_name,),
        ).fetchall()
        files = connection.execute(
            """
            SELECT batch_id, report_type, filename, file_path
            FROM report_files
            WHERE batch_id IN (SELECT id FROM report_batches WHERE station_name = ? ORDER BY id DESC LIMIT 100)
            ORDER BY id
            """,
            (station_name,),
        ).fetchall()
    grouped: dict[int, dict[str, str]] = {}
    grouped_paths: dict[int, dict[str, str]] = {}
    for row in files:
        grouped.setdefault(int(row["batch_id"]), {})[str(row["report_type"])] = str(row["filename"])
        grouped_paths.setdefault(int(row["batch_id"]), {})[str(row["report_type"])] = str(row["file_path"])
    return [
        {
            "upload_id": str(row["upload_id"]),
            "filename": str(row["filename"]),
            "business_date": str(row["business_date"]),
            "report_basis": str(row["report_basis"]),
            "needs_regeneration": bool(row["needs_regeneration"]),
            "time": str(row["created_at"]),
            "reports": grouped.get(int(row["id"]), {}),
            "report_paths": grouped_paths.get(int(row["id"]), {}),
            "folder": str((project_root() / next(iter(grouped_paths.get(int(row["id"]), {}).values()), "")).parent) if grouped_paths.get(int(row["id"])) else "",
        }
        for row in batches
    ]


def registered_report_file(filename: str, station_name: str, batch_id: str | int | None = None, upload_id: str | None = None) -> Path | None:
    """Resolve registered report downloads; a stale match is an explicit conflict.

    batch_id is the output folder basename used by existing download URLs (or
    the numeric database batch id). No filesystem glob or cross-station fallback.
    """
    ensure_runtime_dirs()
    clauses = ['b.station_name = ?', 'f.filename = ?']
    params: list[Any] = [station_name, filename]
    if upload_id is not None:
        clauses.append('b.upload_id = ?')
        params.append(upload_id)
    with connect() as connection:
        rows = connection.execute(f"SELECT b.id, b.business_date, b.needs_regeneration, f.file_path FROM report_batches b JOIN report_files f ON f.batch_id=b.id WHERE {' AND '.join(clauses)} ORDER BY b.id DESC, f.id DESC", params).fetchall()
        if batch_id is not None:
            rows = [row for row in rows if (row['id'] == batch_id if isinstance(batch_id, int) else Path(row['file_path']).parent.name == str(batch_id))]
        if not rows:
            return None
        row = rows[0]  # Never filter stale rows before selecting the latest match.
        latest = connection.execute('SELECT MAX(id) FROM report_batches WHERE station_name=? AND business_date=?', (station_name, row['business_date'])).fetchone()[0]
    if row['needs_regeneration'] or row['id'] != latest:
        raise ValueError('报表来源已变更或已有新版本，请重新生成后下载。')
    return resolve_registered_file(str(row['file_path']), station_name)


def latest_report_file(upload_id: str, filename: str, station_name: str = "盈曦建北加油站") -> Path | None:
    return registered_report_file(filename, station_name, upload_id=upload_id)


def latest_reports_for_business_days(business_dates: list[str], station_name: str = "盈曦建北加油站") -> dict[str, dict[str, Any]]:
    """Fetch the latest batch per exact station/day without the history display cap."""
    dates = sorted({business_date_text(day) for day in business_dates})
    if len(dates) > 400:
        return {day: value for start in range(0, len(dates), 400) for day, value in latest_reports_for_business_days(dates[start:start + 400], station_name).items()}
    if not dates:
        return {}
    ensure_runtime_dirs()
    placeholders = ','.join('?' for _ in dates)
    with connect() as connection:
        rows = connection.execute(f"SELECT * FROM report_batches WHERE id IN (SELECT MAX(id) FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders}) GROUP BY business_date)", (station_name, *dates)).fetchall()
        files = connection.execute(f"SELECT f.* FROM report_files f JOIN report_batches b ON b.id=f.batch_id WHERE b.id IN (SELECT MAX(id) FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders}) GROUP BY business_date)", (station_name, *dates)).fetchall()
    grouped: dict[int, list] = {}
    for item in files:
        grouped.setdefault(item['batch_id'], []).append(item)
    result = {}
    for row in rows:
        batch_files = grouped.get(row['id'], [])
        paths = {item['report_type']: item['file_path'] for item in batch_files}
        result[row['business_date']] = {
            'upload_id': row['upload_id'], 'filename': row['filename'], 'business_date': row['business_date'],
            'report_basis': row['report_basis'], 'needs_regeneration': bool(row['needs_regeneration']),
            'time': row['created_at'], 'reports': {item['report_type']: item['filename'] for item in batch_files},
            'report_paths': paths, 'folder': str((project_root() / next(iter(paths.values()))).parent) if paths else '',
        }
    return result


def latest_report_for_business_day(business_date: str, station_name: str = "盈曦建北加油站") -> dict[str, Any] | None:
    return latest_reports_for_business_days([business_date], station_name).get(business_date_text(business_date))


def station_has_data(station_name: str) -> bool:
    """Guard persisted data, not empty business-day shells left by deletion."""
    ensure_runtime_dirs()
    with connect() as connection:
        for table in ('order_import_batches', 'shift_report_imports', 'report_batches'):
            if connection.execute(f"SELECT 1 FROM {table} WHERE station_name = ? LIMIT 1", (station_name,)).fetchone():
                return True
        for table in ('order_records', 'shift_sessions', 'customer_references', 'manual_supplements'):
            if connection.execute(f"SELECT 1 FROM {table} r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? LIMIT 1", (station_name,)).fetchone():
                return True
    return False


def existing_import_metadata(file_hashes: set[str], station_name: str = "盈曦建北加油站") -> dict[str, dict[str, Any]]:
    """Return effective persisted dates, never re-infer dates from a duplicate file."""
    if len(file_hashes) > 400:
        hashes = sorted(file_hashes)
        return {key: value for start in range(0, len(hashes), 400) for key, value in existing_import_metadata(set(hashes[start:start + 400]), station_name).items()}
    if not file_hashes:
        return {}
    ensure_runtime_dirs()
    result: dict[str, dict[str, Any]] = {}
    placeholders = ','.join('?' for _ in file_hashes)
    params = (station_name, *sorted(file_hashes))
    queries = {
        'order': f"SELECT b.file_hash, d.business_date FROM order_import_batches b LEFT JOIN order_records r ON r.import_batch_id=b.id LEFT JOIN business_days d ON d.id=r.business_day_id AND d.station_name=b.station_name WHERE b.station_name=? AND b.file_hash IN ({placeholders})",
        'shift_report': f"SELECT r.file_hash, d.business_date FROM shift_report_imports r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.file_hash IN ({placeholders})",
        'reference': f"SELECT r.file_hash, d.business_date FROM customer_references r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.file_hash IN ({placeholders})",
    }
    with connect() as connection:
        for kind, query in queries.items():
            for row in connection.execute(query, params):
                item = result.setdefault(row['file_hash'], {'kind': kind, 'business_dates': []})
                if row['business_date'] and row['business_date'] not in item['business_dates']:
                    item['business_dates'].append(row['business_date'])
    for item in result.values():
        item['business_dates'].sort()
    return result


def resolve_registered_file(file_path: str | Path, station_name: str = "盈曦建北加油站") -> Path | None:
    """Only registered station sources and current, non-stale report files are public."""
    ensure_runtime_dirs()
    candidate = (project_root() / file_path).resolve()
    roots = (uploads_dir().resolve(), reports_dir().resolve())
    if not any(root in candidate.parents for root in roots) or not candidate.is_file():
        return None
    with connect() as connection:
        rows = connection.execute("""
            SELECT stored_path AS path FROM order_import_batches WHERE station_name = ?
            UNION SELECT r.stored_path FROM shift_report_imports r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name = ?
            UNION SELECT r.stored_path FROM customer_references r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name = ?
            UNION SELECT f.file_path FROM report_files f JOIN report_batches b ON b.id=f.batch_id
              WHERE b.station_name = ? AND b.needs_regeneration=0
                AND b.id=(SELECT MAX(b2.id) FROM report_batches b2 WHERE b2.station_name=b.station_name AND b2.business_date=b.business_date)
        """, (station_name,) * 4).fetchall()
    return candidate if any((project_root() / row['path']).resolve() == candidate for row in rows) else None


def operation_history() -> list[dict[str, Any]]:
    ensure_runtime_dirs()
    with connect() as connection:
        rows = connection.execute(
            """
            SELECT created_at, action, detail, level
            FROM operation_logs
            ORDER BY id DESC
            LIMIT 200
            """
        ).fetchall()
    return [
        {
            "time": str(row["created_at"]),
            "action": str(row["action"]),
            "detail": str(row["detail"]),
            "level": str(row["level"]),
        }
        for row in rows
    ]
