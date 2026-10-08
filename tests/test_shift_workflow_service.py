import sqlite3
from datetime import date

from petrol_station_app.business_date_policy import BusinessDatePolicy
from mutation_schema import add_mutation_schema

import pytest

from petrol_station_app.shift_workflow_service import ShiftWorkflowService


@pytest.fixture(autouse=True)
def isolated_business_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,9,15))))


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
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        """
    )
    add_mutation_schema(connection)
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
