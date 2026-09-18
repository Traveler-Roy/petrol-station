import sqlite3

import pytest

from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService


def _service(database):
    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    return ReportBatchWorkflowService(connect, lambda: "2026-09-15 12:00:00")


def test_report_batch_record_rolls_back_when_audit_logging_fails(tmp_path):
    database = tmp_path / "report-batch-rollback.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE lifecycle_revision(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
        INSERT INTO lifecycle_revision VALUES (1, 7);
        CREATE TABLE report_batches(
            id INTEGER PRIMARY KEY,
            upload_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            business_date TEXT NOT NULL,
            station_name TEXT NOT NULL,
            report_basis TEXT NOT NULL,
            needs_regeneration INTEGER NOT NULL,
            status TEXT NOT NULL,
            source_revision INTEGER NOT NULL,
            output_dir TEXT NOT NULL,
            failure_reason TEXT NOT NULL,
            completed_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE report_files(
            id INTEGER PRIMARY KEY,
            batch_id INTEGER NOT NULL,
            report_type TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_path TEXT NOT NULL,
            file_size INTEGER NOT NULL,
            file_sha256 TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        CREATE TRIGGER reject_operation_log BEFORE INSERT ON operation_logs
        BEGIN
            SELECT RAISE(ABORT, 'injected operation-log failure');
        END;
        """
    )
    connection.close()
    report = tmp_path / "output" / "sales.xlsx"
    report.parent.mkdir()
    report.write_bytes(b"report")

    with pytest.raises(sqlite3.IntegrityError, match="injected operation-log failure"):
        _service(database).record("2026-09-15", {"sales": report}, "站点甲", "orders_only")

    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("report_batches", "report_files", "operation_logs")
    ]
    connection.close()
    assert counts == [0, 0, 0]
