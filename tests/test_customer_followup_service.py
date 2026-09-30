import sqlite3

import pytest

from petrol_station_app.customer_followup_service import CustomerFollowupRepository, CustomerFollowupService
from petrol_station_app.operation_log_repository import OperationLogRepository
from petrol_station_app.customer_identity_repository import IDENTITY_SCHEMA, CustomerIdentityRepository


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    @property
    def lastrowid(self):
        return 1

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_customer_followup_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = CustomerFollowupRepository(connection)

    repository.add("站点甲", "C-1", "followup", "已联系", "", "2026-09-15 12:00:00")
    assert len(connection.statements) == 1


def test_operation_log_repository_returns_compatibility_shape(tmp_path):
    database = tmp_path / "operations.db"
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    connection.executescript(
        """
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        """
    )
    repository = OperationLogRepository(connection)
    repository.add("first", "first detail", "info", "2026-09-15 12:00:00")
    repository.add("second", "second detail", "warning", "2026-09-15 12:00:01")
    connection.commit()

    assert repository.recent() == [
        {"time": "2026-09-15 12:00:01", "action": "second", "detail": "second detail", "level": "warning"},
        {"time": "2026-09-15 12:00:00", "action": "first", "detail": "first detail", "level": "info"},
    ]
    connection.close()


def test_customer_followup_service_rolls_back_record_when_operation_log_fails(tmp_path):
    database = tmp_path / "followups.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE customer_followups(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            station_name TEXT NOT NULL,
            customer_id TEXT NOT NULL,
            action_type TEXT NOT NULL,
            note TEXT NOT NULL,
            reminder_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            customer_key TEXT,
            identity_status TEXT
        );
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        CREATE TRIGGER reject_customer_log BEFORE INSERT ON operation_logs
        BEGIN
            SELECT RAISE(ABORT, 'injected failure');
        END;
        """
    )
    connection.executescript(IDENTITY_SCHEMA)
    CustomerIdentityRepository(connection).ensure("站点甲", "001", "C-1")
    connection.commit()
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = CustomerFollowupService(connect, lambda: "2026-09-15 12:00:00")

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        service.record("站点甲", "C-1", "followup", "已联系")

    verification = connect()
    try:
        followup_count = verification.execute("SELECT COUNT(*) AS count FROM customer_followups").fetchone()["count"]
        log_count = verification.execute("SELECT COUNT(*) AS count FROM operation_logs").fetchone()["count"]
    finally:
        verification.close()

    assert followup_count == 0
    assert log_count == 0
