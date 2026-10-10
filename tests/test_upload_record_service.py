import sqlite3

import pytest

from petrol_station_app.upload_record_service import UploadRecordRepository, UploadRecordService


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_upload_record_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = UploadRecordRepository(connection)

    repository.save(
        "upload-1",
        "orders.xlsx",
        "runtime/uploads/orders.xlsx",
        "2026-09-15",
        {"ok": True},
        {"fuel": 1},
        "2026-09-15 12:00:00",
    )

    assert len(connection.statements) == 1


def test_upload_record_service_rolls_back_record_when_operation_log_fails(tmp_path):
    database = tmp_path / "uploads.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE upload_batches(
            upload_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            business_date TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        CREATE TRIGGER reject_upload_log BEFORE INSERT ON operation_logs
        BEGIN
            SELECT RAISE(ABORT, 'injected failure');
        END;
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = UploadRecordService(connect, lambda: "2026-09-15 12:00:00")

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        service.record("upload-1", "orders.xlsx", "runtime/uploads/orders.xlsx", "2026-09-15", {}, {})

    verification = connect()
    try:
        upload_count = verification.execute("SELECT COUNT(*) AS count FROM upload_batches").fetchone()["count"]
        log_count = verification.execute("SELECT COUNT(*) AS count FROM operation_logs").fetchone()["count"]
    finally:
        verification.close()

    assert upload_count == 0
    assert log_count == 0


def test_upload_record_service_preserves_history_shapes(tmp_path):
    database = tmp_path / "uploads.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE upload_batches(
            upload_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            business_date TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    times = iter(["2026-09-15 12:00:00", "2026-09-15 12:00:01", "2026-09-16 12:00:00", "2026-09-16 12:00:01"])
    service = UploadRecordService(connect, lambda: next(times))
    service.record("upload-1", "first.xlsx", "first.xlsx", "2026-09-15", {"ok": True}, {"amount": 10})
    service.record("upload-2", "second.xlsx", "second.xlsx", "2026-09-15", {"ok": True}, {"amount": 20})

    assert service.get("upload-1")["summary"] == {"amount": 10}
    assert service.for_business_date("2026-09-15")["upload_id"] == "upload-2"
    assert service.days() == [{"business_date": "2026-09-15", "upload_id": "upload-2", "filename": "second.xlsx", "time": "2026-09-16 12:00:00"}]
    assert service.dashboard_history() == [
        {"upload_id": "upload-1", "business_date": "2026-09-15", "summary": {"amount": 10}},
        {"upload_id": "upload-2", "business_date": "2026-09-15", "summary": {"amount": 20}},
    ]


def test_upload_record_service_prefers_later_insert_when_timestamps_tie(tmp_path):
    database = tmp_path / "uploads.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE upload_batches(
            upload_id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            business_date TEXT NOT NULL,
            validation_json TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = UploadRecordService(connect, lambda: "2026-09-15 12:00:00")
    service.record("upload-1", "first.xlsx", "first.xlsx", "2026-09-15", {}, {})
    service.record("upload-2", "second.xlsx", "second.xlsx", "2026-09-15", {}, {})

    assert service.latest()["upload_id"] == "upload-2"
    assert service.for_business_date("2026-09-15")["upload_id"] == "upload-2"
