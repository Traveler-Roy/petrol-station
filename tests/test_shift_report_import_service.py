import json
import sqlite3
from datetime import date

import pytest

from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.business_date_policy import BusinessDatePolicy


@pytest.fixture(autouse=True)
def fixed_business_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None:
        setattr(self, 'today', today or (lambda: date(2026, 9, 15))))


def _create_schema(database):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL,
            shift_report_mode TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(station_name, business_date)
        );
        CREATE TABLE shift_report_imports(
            id TEXT PRIMARY KEY,
            business_day_id INTEGER NOT NULL UNIQUE,
            station_name TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            stored_path TEXT NOT NULL DEFAULT '',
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
            created_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE report_batches(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL,
            needs_regeneration INTEGER NOT NULL,
            failure_reason TEXT NOT NULL DEFAULT '',
            completed_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE report_files(id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL);
        CREATE TABLE object_revisions(station_name TEXT NOT NULL, business_date TEXT NOT NULL,
            object_key TEXT NOT NULL, revision INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT '',
            UNIQUE(station_name,business_date,object_key));
        CREATE TABLE business_fact_revisions(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            object_type TEXT NOT NULL,
            object_key TEXT NOT NULL,
            revision INTEGER NOT NULL,
            action TEXT NOT NULL,
            source_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        """
    )
    connection.close()


def _service(database):
    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    return ShiftReportImportService(connect, lambda: "2026-09-15 12:00:00")


def _seed_shift_report(database, station_name="站点甲"):
    connection = sqlite3.connect(database)
    connection.executescript(
        f"""
        INSERT INTO business_days VALUES (
            1, '{station_name}', '2026-09-15', 'open', 'available',
            '2026-09-15 08:00:00', '2026-09-15 08:00:00'
        );
        INSERT INTO shift_report_imports(
            id, business_day_id, station_name, filename, file_hash
        ) VALUES ('shiftreport_1', 1, '{station_name}', '班报.xlsx', 'report-hash');
        INSERT INTO report_batches VALUES (1, '{station_name}', '2026-09-15', 'valid', 0, '', '');
        INSERT INTO report_files VALUES (1, 1);
        """
    )
    connection.close()


def deletion_args(database):
    from petrol_station_app.import_revision_repository import ImportRevisionRepository
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        snapshot = ImportRevisionRepository(connection).snapshot('shiftreport_1','站点甲','shift_report')
    return {'expected_revision':ImportRevisionRepository.revision(snapshot),'reason':'用户删除班报来源'}


def test_shift_report_import_service_deletes_source_and_invalidates_reports_in_one_transaction(tmp_path):
    database = tmp_path / "shift-report-import.db"
    _create_schema(database)
    _seed_shift_report(database)

    deleted = _service(database).delete("shiftreport_1", "站点甲", **deletion_args(database))

    assert deleted == {
        "import_id": "shiftreport_1",
        "filename": "班报.xlsx",
        "business_date": "2026-09-15",
        "reports_invalidated": 1,
        "report_files_removed": 0,
        "cleared_business_dates": ["2026-09-15"],
    }
    connection = sqlite3.connect(database)
    source_count = connection.execute("SELECT COUNT(*) FROM shift_report_imports").fetchone()[0]
    day = connection.execute(
        "SELECT status, shift_report_mode FROM business_days WHERE id = 1"
    ).fetchone()
    batch = connection.execute(
        "SELECT status, needs_regeneration, failure_reason FROM report_batches WHERE id = 1"
    ).fetchone()
    facts = connection.execute(
        "SELECT action, source_id, reason FROM business_fact_revisions"
    ).fetchall()
    logs = connection.execute("SELECT action, level FROM operation_logs ORDER BY id").fetchall()
    connection.close()
    assert source_count == 0
    assert day == ("open", "pending")
    assert batch == ("invalidated", 1, "报表来源已删除，原批次仅保留审计记录，必须重新生成。")
    assert facts == [("deleted", "shiftreport_1", "用户删除班报来源"),
                     ("cleared", "", "用户删除班报来源")]
    assert logs == [
        ("business_day_reports_invalidated", "warning"),
        ("shift_report_import_deleted", "warning"),
    ]


def test_shift_report_import_service_confirms_current_source_in_one_transaction(tmp_path):
    database = tmp_path / "shift-report-confirm.db"
    _create_schema(database)
    _seed_shift_report(database)

    confirmed = _service(database).confirm("2026-09-15", "站长", "站点甲", reason='合成班报核对确认', expected_revision=0)

    assert confirmed["business_day_status"] == "confirmed"
    assert confirmed["confirmed_by"] == "站长"
    assert confirmed["shift_report"]["file_hash"] == "report-hash"
    connection = sqlite3.connect(database)
    day = connection.execute(
        "SELECT status, shift_report_mode FROM business_days WHERE id = 1"
    ).fetchone()
    fact = connection.execute(
        "SELECT object_key, action, source_id, actor FROM business_fact_revisions"
    ).fetchone()
    log = connection.execute("SELECT action, level FROM operation_logs").fetchone()
    connection.close()
    assert day == ("confirmed", "available")
    assert fact == ("confirmation", "confirmed", "shiftreport_1", "站长")
    assert log == ("shift_report_confirmed", "info")


def test_shift_report_delete_rolls_back_when_audit_logging_fails(tmp_path):
    database = tmp_path / "shift-report-delete-rollback.db"
    _create_schema(database)
    _seed_shift_report(database)
    connection = sqlite3.connect(database)
    connection.execute(
        """
        CREATE TRIGGER reject_operation_log BEFORE INSERT ON operation_logs
        BEGIN
            SELECT RAISE(ABORT, 'injected operation-log failure');
        END
        """
    )
    connection.close()

    with pytest.raises(sqlite3.IntegrityError, match="injected operation-log failure"):
        _service(database).delete("shiftreport_1", "站点甲", **deletion_args(database))

    connection = sqlite3.connect(database)
    source_count = connection.execute("SELECT COUNT(*) FROM shift_report_imports").fetchone()[0]
    day = connection.execute(
        "SELECT status, shift_report_mode FROM business_days WHERE id = 1"
    ).fetchone()
    batch = connection.execute(
        "SELECT status, needs_regeneration FROM report_batches WHERE id = 1"
    ).fetchone()
    fact_count = connection.execute("SELECT COUNT(*) FROM business_fact_revisions").fetchone()[0]
    log_count = connection.execute("SELECT COUNT(*) FROM operation_logs").fetchone()[0]
    connection.close()
    assert source_count == 1
    assert day == ("open", "available")
    assert batch == ("valid", 0)
    assert fact_count == 0
    assert log_count == 0
