import sqlite3
from pathlib import Path
from datetime import date


import pytest

from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.reference_import_service import ReferenceImportRepository, ReferenceImportService


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 9, 15))
        ),
    )


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def _connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def _initialize(database, reject_log=False):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            UNIQUE(station_name, business_date)
        );
        CREATE TABLE customer_references(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_day_id INTEGER NOT NULL,
            report_type TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            summary_json TEXT NOT NULL,
            imported_at TEXT NOT NULL,
            UNIQUE(business_day_id, report_type, file_hash)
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
    if reject_log:
        connection.executescript(
            """
            CREATE TRIGGER reject_reference_log BEFORE INSERT ON operation_logs
            BEGIN
                SELECT RAISE(ABORT, 'injected failure');
            END;
            """
        )
    connection.commit()
    connection.close()


def test_reference_import_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = ReferenceImportRepository(connection)

    repository.upsert(1, "sales_daily", "sales.xls", "hash", "sales.xls", {"total": 1}, "2026-09-15 12:00:00")

    assert len(connection.statements) == 1


def test_reference_import_service_returns_compatibility_shape(tmp_path):
    database = tmp_path / "references.db"
    _initialize(database)
    service = ReferenceImportService(
        lambda: _connect(database),
        lambda: "2026-09-15 12:00:00",
    )

    service.record(
        "2026-09-15",
        "sales.xls",
        "hash-1",
        Path("runtime/references/sales.xls"),
        {"report_type": "sales_daily", "summary": {"total_volume_liters": 1}},
        "站点甲",
    )

    assert service.for_business_day("2026-09-15", "站点甲") == {
        "sales_daily": {
            "filename": "sales.xls",
            "stored_path": "runtime/references/sales.xls",
            "imported_at": "2026-09-15 12:00:00",
            "summary": {"total_volume_liters": 1},
            "read_only": True,
        }
    }


def test_reference_import_service_rolls_back_business_day_and_reference_when_log_fails(tmp_path):
    database = tmp_path / "references.db"
    _initialize(database, reject_log=True)
    service = ReferenceImportService(
        lambda: _connect(database),
        lambda: "2026-09-15 12:00:00",
    )

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        service.record(
            "2026-09-15",
            "sales.xls",
            "hash-1",
            Path("runtime/references/sales.xls"),
            {"report_type": "sales_daily", "summary": {}},
            "站点甲",
        )

    verification = _connect(database)
    try:
        day_count = verification.execute("SELECT COUNT(*) AS count FROM business_days").fetchone()["count"]
        reference_count = verification.execute("SELECT COUNT(*) AS count FROM customer_references").fetchone()["count"]
        log_count = verification.execute("SELECT COUNT(*) AS count FROM operation_logs").fetchone()["count"]
    finally:
        verification.close()

    assert day_count == 0
    assert reference_count == 0
    assert log_count == 0
