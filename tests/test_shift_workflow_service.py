import sqlite3
from datetime import date

import pytest

from petrol_station_app.shift_workflow_service import ShiftWorkflowService, SHIFT_OBJECT_KEY


@pytest.fixture(autouse=True)
def fixed_business_day(monkeypatch):
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None:
                        setattr(self, "today", today or (lambda: date(2026, 9, 15))))


def _create_schema(database):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL,
            UNIQUE(station_name, business_date)
        );
        CREATE TABLE shift_sessions(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL UNIQUE,
            status TEXT NOT NULL,
            shift_start TEXT,
            shift_end TEXT,
            handover_leader TEXT,
            handover_employee_id TEXT,
            takeover_leader TEXT,
            takeover_employee_id TEXT,
            cash_actual REAL,
            return_reason TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE shift_gun_readings(
            session_id INTEGER NOT NULL,
            gun_no INTEGER NOT NULL,
            oil TEXT NOT NULL,
            start_meter REAL,
            end_meter REAL,
            returned_liters REAL,
            note TEXT,
            handover_status TEXT NOT NULL,
            takeover_status TEXT NOT NULL,
            UNIQUE(session_id, gun_no)
        );
        CREATE TABLE shift_tank_readings(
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
            UNIQUE(session_id, tank_no, oil)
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
            id INTEGER PRIMARY KEY, station_name TEXT, business_date TEXT, object_type TEXT,
            object_key TEXT, revision INTEGER, action TEXT, source_id TEXT, payload_json TEXT,
            actor TEXT, reason TEXT, created_at TEXT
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

    return ShiftWorkflowService(connect, lambda: "2026-09-15 12:00:00")


def test_shift_draft_rolls_back_when_audit_logging_fails(tmp_path):
    database = tmp_path / "shift-workflow.db"
    _create_schema(database)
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
        _service(database).save_draft(
            "2026-09-15",
            {
                "shift_start": "08:00",
                "gun_rows": [{"gun_no": 1, "oil": "92#", "start_meter": 100, "end_meter": 120}],
                "tank_rows": [{"tank_no": 1, "oil": "92#", "opening_liters": 100, "closing_liters": 80}],
            },
            "站点甲",
            expected_revision=0,
        )

    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in (
            "business_days",
            "shift_sessions",
            "shift_gun_readings",
            "shift_tank_readings",
            "object_revisions",
            "operation_logs",
        )
    ]
    connection.close()
    assert counts == [0, 0, 0, 0, 0, 0]


@pytest.mark.parametrize("tank_no", [None, "", " ", "abc", 0, -1, 1.5, True, "NaN", "Infinity", 2**63])
def test_invalid_tank_identity_keeps_existing_draft_and_revision(tmp_path, tank_no):
    database = tmp_path / "shift-workflow.db"
    _create_schema(database)
    service = _service(database)
    original = service.save_draft("2026-09-15", {
        "gun_rows": [{"gun_no": 1, "oil": "92#", "start_meter": 100, "end_meter": 120}],
        "tank_rows": [{"tank_no": 1, "oil": "92#", "closing_liters": 80}],
    }, "站点甲", 0)
    with pytest.raises(ValueError, match="第 2 行实体油罐编号需填写正整数"):
        service.save_draft("2026-09-15", {
            "gun_rows": [{"gun_no": 1, "oil": "92#", "end_meter": 130}],
            "tank_rows": [original["tank_rows"][0], {"tank_no": tank_no, "oil": "92#", "closing_liters": 15}],
        }, "站点甲", original["revision"], reason="新增行尚未完成")
    restored = service.shift_queries.for_business_day("2026-09-15", "站点甲", SHIFT_OBJECT_KEY)
    assert restored["revision"] == original["revision"]
    # Read using the service's public write path as well, with the original CAS
    # token: the rejected draft must not have consumed a revision.
    saved = service.save_draft("2026-09-15", {
        "tank_rows": [original["tank_rows"][0], {"tank_no": 2, "oil": "92#", "closing_liters": 15}],
    }, "站点甲", original["revision"], reason="补全编号后重试")
    assert restored["gun_rows"] == original["gun_rows"]
    assert restored["tank_rows"] == original["tank_rows"]
    assert saved["revision"] == original["revision"] + 1
    assert [row["tank_no"] for row in saved["tank_rows"]] == [1, 2]
