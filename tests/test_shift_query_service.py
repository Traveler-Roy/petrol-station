import sqlite3

from petrol_station_app.shift_query_service import ShiftQueryRepository, ShiftQueryService


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def fetchone(self):
        return None

    def fetchall(self):
        return []

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_shift_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = ShiftQueryRepository(connection)

    assert repository.session_for_business_day("站点甲", "2026-09-15") is None
    assert repository.gun_rows(1) == []
    assert repository.tank_rows(1) == []
    assert repository.object_revision("站点甲", "2026-09-15", "shift") == 0
    assert len(connection.statements) == 4


def test_shift_query_service_preserves_shift_shape_and_ordering(tmp_path):
    database = tmp_path / "shift.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(id INTEGER PRIMARY KEY, station_name TEXT NOT NULL, business_date TEXT NOT NULL, status TEXT NOT NULL);
        CREATE TABLE shift_sessions(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            status TEXT NOT NULL,
            shift_start TEXT,
            shift_end TEXT,
            handover_leader TEXT,
            handover_employee_id TEXT,
            takeover_leader TEXT,
            takeover_employee_id TEXT,
            cash_actual REAL,
            return_reason TEXT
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
            takeover_status TEXT NOT NULL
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
            closing_liters REAL
        );
        CREATE TABLE object_revisions(
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            object_key TEXT NOT NULL,
            revision INTEGER NOT NULL
        );
        INSERT INTO business_days VALUES (1, '站点甲', '2026-09-15', 'handover_pending_takeover');
        INSERT INTO shift_sessions VALUES (1, 1, 'handover_pending_takeover', '08:00', '20:00', '交班人', 'H-1', NULL, NULL, 123.4, NULL);
        INSERT INTO shift_gun_readings VALUES (1, 2, '95#', 200, 220, 1, '', 'submitted', 'pending');
        INSERT INTO shift_gun_readings VALUES (1, 1, '92#', 100, 130, 0, '复核', 'submitted', 'confirmed');
        INSERT INTO shift_tank_readings VALUES (1, 2, '95#', 1, 0, 100, 10, 0, 2, 108);
        INSERT INTO shift_tank_readings VALUES (1, 1, '92#', 1, 0, 200, 20, 0, 2, 218);
        INSERT INTO object_revisions VALUES ('站点甲', '2026-09-15', 'shift', 4);
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = ShiftQueryService(connect)

    assert service.for_business_day("2026-09-16", "站点甲", "shift") is None
    assert service.for_business_day("2026-09-15", "站点甲", "shift") == {
        "business_date": "2026-09-15",
        "status": "handover_pending_takeover",
        "business_day_status": "handover_pending_takeover",
        "revision": 4,
        "shift_start": "08:00",
        "shift_end": "20:00",
        "handover_leader": "交班人",
        "handover_employee_id": "H-1",
        "takeover_leader": "",
        "takeover_employee_id": "",
        "cash_actual": 123.4,
        "return_reason": "",
        "gun_rows": [
            {
                "gun_no": 1,
                "oil": "92#",
                "start_meter": 100.0,
                "end_meter": 130.0,
                "returned_liters": 0.0,
                "note": "复核",
                "handover_status": "submitted",
                "takeover_status": "confirmed",
            },
            {
                "gun_no": 2,
                "oil": "95#",
                "start_meter": 200.0,
                "end_meter": 220.0,
                "returned_liters": 1.0,
                "note": "",
                "handover_status": "submitted",
                "takeover_status": "pending",
            },
        ],
        "tank_rows": [
            {
                "tank_no": 2,
                "oil": "95#",
                "opening_total_height": 1.0,
                "opening_water_height": 0.0,
                "opening_liters": 100.0,
                "incoming_liters": 10.0,
                "transfer_liters": 0.0,
                "closing_total_height": 2.0,
                "closing_liters": 108.0,
            },
            {
                "tank_no": 1,
                "oil": "92#",
                "opening_total_height": 1.0,
                "opening_water_height": 0.0,
                "opening_liters": 200.0,
                "incoming_liters": 20.0,
                "transfer_liters": 0.0,
                "closing_total_height": 2.0,
                "closing_liters": 218.0,
            },
        ],
    }
