import sqlite3
from datetime import date

from petrol_station_app.business_date_policy import BusinessDatePolicy

import pytest

from petrol_station_app.manual_supplement_query_service import (
    ManualSupplementQueryRepository,
    ManualSupplementQueryService,
    ManualSupplementWriteService,
)


@pytest.fixture(autouse=True)
def isolated_business_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,9,15))))


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def fetchall(self):
        return []

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_manual_supplement_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = ManualSupplementQueryRepository(connection)

    assert repository.supplements_for_business_day("站点甲", "2026-09-15") == ([], [])
    assert len(connection.statements) == 2


def test_manual_supplement_query_service_preserves_data_and_revision_shape(tmp_path):
    database = tmp_path / "supplements.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(id INTEGER PRIMARY KEY, station_name TEXT NOT NULL, business_date TEXT NOT NULL);
        CREATE TABLE manual_supplements(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            recorded_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE object_revisions(
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            object_key TEXT NOT NULL,
            revision INTEGER NOT NULL
        );
        INSERT INTO business_days VALUES (1, '站点甲', '2026-09-15');
        INSERT INTO manual_supplements VALUES (1, 1, 'non_oil', '{"cash_amount":10}', '财务', '核对单据', '2026-09-15 09:00:00', '2026-09-15 10:00:00');
        INSERT INTO object_revisions VALUES ('站点甲', '2026-09-15', 'supplement:non_oil', 3);
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = ManualSupplementQueryService(connect)

    assert service.supplements_for_business_day("站点甲", "2026-09-15") == {
        "non_oil": {
            "category": "non_oil",
            "data": {"cash_amount": 10},
            "recorded_by": "财务",
            "reason": "核对单据",
            "created_at": "2026-09-15 09:00:00",
            "updated_at": "2026-09-15 10:00:00",
            "revision": 3,
        }
    }


def _write_service(database):
    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    return ManualSupplementWriteService(connect, lambda: "2026-09-15 12:00:00")


def _create_write_schema(database):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT '',
            UNIQUE(station_name, business_date)
        );
        CREATE TABLE manual_supplements(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            category TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            recorded_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(business_day_id, category)
        );
        CREATE TABLE object_revisions(
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            object_key TEXT NOT NULL,
            revision INTEGER NOT NULL,
            updated_at TEXT NOT NULL DEFAULT '',
            UNIQUE(station_name, business_date, object_key)
        );
        CREATE TABLE business_fact_revisions(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            object_type TEXT NOT NULL,
            object_key TEXT NOT NULL,
            revision INTEGER NOT NULL,
            action TEXT NOT NULL,
            source_id TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL,
            actor TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT ''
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


def test_manual_supplement_write_service_coordinates_save_update_and_delete(tmp_path):
    database = tmp_path / "write-supplements.db"
    _create_write_schema(database)
    service = _write_service(database)

    created = service.save(
        "2026-09-15",
        "non_oil",
        {"amount": 10},
        "财务",
        "核对单据",
        "站点甲",
        expected_revision=0,
    )
    updated = service.save(
        "2026-09-15",
        "non_oil",
        {"amount": 20},
        "财务B",
        "更正金额",
        "站点甲",
        expected_revision=1,
    )

    assert created["revision"] == 1
    assert updated["data"] == {"amount": 20}
    assert updated["recorded_by"] == "财务B"
    assert updated["revision"] == 2
    assert service.delete("2026-09-15", "non_oil", "站点甲", "撤销本次错录", 2) is True
    assert service.delete("2026-09-15", "non_oil", "站点甲") is False

    connection = sqlite3.connect(database)
    revisions = connection.execute(
        "SELECT revision FROM object_revisions WHERE object_key = 'supplement:non_oil'"
    ).fetchone()
    facts = connection.execute("SELECT action, revision FROM business_fact_revisions ORDER BY id").fetchall()
    logs = connection.execute("SELECT action, level FROM operation_logs ORDER BY id").fetchall()
    connection.close()
    assert revisions == (3,)
    assert facts == [("created", 1), ("updated", 2), ("deleted", 3)]
    assert logs == [
        ("manual_supplement_saved", "info"),
        ("manual_supplement_saved", "info"),
        ("manual_supplement_deleted", "warning"),
    ]


def test_manual_supplement_write_service_rolls_back_when_audit_logging_fails(tmp_path):
    database = tmp_path / "write-supplements-rollback.db"
    _create_write_schema(database)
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

    service = _write_service(database)
    try:
        service.save(
            "2026-09-15",
            "non_oil",
            {"amount": 10},
            "财务",
            "核对单据",
            "站点甲",
            expected_revision=0,
        )
    except sqlite3.IntegrityError as exc:
        assert "injected operation-log failure" in str(exc)
    else:
        raise AssertionError("Audit failure must abort the entire manual-supplement transaction")

    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("business_days", "manual_supplements", "object_revisions", "business_fact_revisions", "operation_logs")
    ]
    connection.close()
    assert counts == [0, 0, 0, 0, 0]
