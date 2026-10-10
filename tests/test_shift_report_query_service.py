import sqlite3

from petrol_station_app.shift_report_query_service import ShiftReportQueryRepository, ShiftReportQueryService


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


def test_shift_report_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = ShiftReportQueryRepository(connection)

    assert repository.for_business_day("站点甲", "2026-09-15") is None
    assert repository.for_business_days("站点甲", ["2026-09-15"]) == []
    assert repository.import_rows("站点甲") == []
    assert len(connection.statements) == 3


def test_shift_report_query_service_preserves_detail_and_list_shapes(tmp_path):
    database = tmp_path / "shift-reports.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(id INTEGER PRIMARY KEY, station_name TEXT NOT NULL, business_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open', shift_report_mode TEXT NOT NULL DEFAULT 'available');
        CREATE TABLE object_revisions(station_name TEXT NOT NULL,business_date TEXT NOT NULL,
            object_key TEXT NOT NULL, revision INTEGER NOT NULL);
        CREATE TABLE shift_report_imports(
            id TEXT PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            station_name TEXT NOT NULL,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            shift_label TEXT NOT NULL,
            shift_date TEXT NOT NULL,
            shift_start TEXT NOT NULL,
            shift_end TEXT NOT NULL,
            report_station_name TEXT NOT NULL,
            gun_payload_json TEXT NOT NULL,
            oil_payload_json TEXT NOT NULL,
            tank_payload_json TEXT NOT NULL,
            finance_payload_json TEXT NOT NULL,
            warnings_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO business_days(id,station_name,business_date) VALUES (1, '站点甲', '2026-09-15');
        INSERT INTO business_days(id,station_name,business_date) VALUES (2, '站点甲', '2026-09-16');
        INSERT INTO shift_report_imports VALUES (
            'report-1', 1, '站点甲', 'report.xlsx', 'hash-1', 'uploads/report.xlsx',
            '白班', '2026-09-15', '08:00', '20:00', '站内名称',
            '{"guns":[{"gun_no":1}],"total":{"volume":12}}',
            '{"oils":[{"oil":"92#"}],"total":{"volume":12}}',
            '{"tanks":[{"tank_no":1}],"total":{"liters":100}}',
            '{"rows":[{"支付类型":"现金"}],"total":{"amount":10}}',
            '["核对金额"]', '2026-09-15 21:00:00'
        );
        INSERT INTO shift_report_imports VALUES (
            'report-2', 2, '站点甲', 'broken.xlsx', 'hash-2', 'uploads/broken.xlsx',
            '夜班', '2026-09-16', '20:00', '08:00', '站内名称',
            '{bad', '{}', '{}', '{}', '[]', '2026-09-16 21:00:00'
        );
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = ShiftReportQueryService(connect)

    assert service.for_business_day("2026-09-14", "站点甲") is None
    report = service.for_business_day("2026-09-15", "站点甲")
    assert report == {
        "confirmation_revision": 0,
        "id": "report-1",
        "business_date": "2026-09-15",
        "station_name": "站点甲",
        "filename": "report.xlsx",
        "file_hash": "hash-1",
        "stored_path": "uploads/report.xlsx",
        "shift_label": "白班",
        "shift_date": "2026-09-15",
        "shift_start": "08:00",
        "shift_end": "20:00",
        "report_station_name": "站内名称",
        "guns": [{"gun_no": 1}],
        "gun_total": {"volume": 12},
        "oils": [{"oil": "92#"}],
        "oil_total": {"volume": 12},
        "tanks": [{"tank_no": 1}],
        "tank_total": {"liters": 100},
        "finance": [{"支付类型": "现金"}],
        "finance_total": {"amount": 10},
        "warnings": ["核对金额"],
        "created_at": "2026-09-15 21:00:00",
    }
    assert service.for_business_days(["2026-09-15"], "站点甲") == {"2026-09-15": report}
    imports = service.list_imports('站点甲')
    for item in imports:
        assert len(item.pop('revision')) == 64
    assert imports == [
        {
            "id": "report-2",
            "filename": "broken.xlsx",
            "business_date": "2026-09-16",
            "shift_date": "2026-09-16",
            "shift_label": "夜班",
            "gun_count": 0,
            "created_at": "2026-09-16 21:00:00",
        },
        {
            "id": "report-1",
            "filename": "report.xlsx",
            "business_date": "2026-09-15",
            "shift_date": "2026-09-15",
            "shift_label": "白班",
            "gun_count": 1,
            "created_at": "2026-09-15 21:00:00",
        },
    ]
