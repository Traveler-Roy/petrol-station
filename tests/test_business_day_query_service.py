import sqlite3
from datetime import date

from petrol_station_app.business_date_policy import BusinessDatePolicy

from petrol_station_app.business_day_query_service import BusinessDayQueryRepository, BusinessDayQueryService


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def fetchone(self):
        return None

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_business_day_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = BusinessDayQueryRepository(connection)

    assert repository.state("站点甲", "2026-09-15") is None
    assert len(connection.statements) == 1


def test_business_day_query_service_preserves_read_model_shapes(tmp_path,monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy,"__init__",lambda self,today=None:setattr(self,"today",today or (lambda:date(2026,9,15))))
    database = tmp_path / "business-days.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL,
            shift_report_mode TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE order_records(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            import_batch_id TEXT NOT NULL,
            payment_time TEXT NOT NULL,
            order_type TEXT NOT NULL DEFAULT 'fuel',
            payload_json TEXT NOT NULL DEFAULT '{}'
        );
        CREATE TABLE shift_sessions(id INTEGER PRIMARY KEY, business_day_id INTEGER NOT NULL);
        CREATE TABLE shift_report_imports(id INTEGER PRIMARY KEY, business_day_id INTEGER NOT NULL, station_name TEXT NOT NULL);
        CREATE TABLE report_batches(id INTEGER PRIMARY KEY, business_date TEXT NOT NULL, station_name TEXT NOT NULL);
        INSERT INTO business_days VALUES (1, '站点甲', '2026-09-14', 'confirmed', 'available', '2026-09-15 09:00:00');
        INSERT INTO business_days VALUES (2, '站点甲', '2026-09-15', 'open', 'pending', '2026-09-15 10:00:00');
        INSERT INTO order_records VALUES (1, 1, 'import-1', '2026-09-14 09:00:00', 'fuel', '{"油号":"92#","油量(升)":20,"本次优惠价(元/升)":7.2,"订单状态":"已支付","消单状态":"已消单"}');
        INSERT INTO order_records VALUES (2, 1, 'import-2', '2026-09-14 10:00:00', 'recharge', '{}');
        INSERT INTO shift_sessions VALUES (1, 1);
        INSERT INTO shift_report_imports VALUES (1, 2, '站点甲');
        INSERT INTO report_batches VALUES (1, '2026-09-14', '站点甲');
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = BusinessDayQueryService(connect)

    assert service.state("站点甲", "2026-09-16") == {"status": "open", "shift_report_mode": "pending",
        "mutation_permissions":{"business_date":"2026-09-16","can_modify":False,"allowed_from":"2026-08-17","allowed_to":"2026-09-15","read_only_reason":"future_business_date"}}
    assert service.state("站点甲", "2026-09-14") == {"status": "confirmed", "shift_report_mode": "available",
        "mutation_permissions":{"business_date":"2026-09-14","can_modify":True,"allowed_from":"2026-08-17","allowed_to":"2026-09-15","read_only_reason":""}}
    assert service.days_with_orders("站点甲", 120) == [
        {"business_date": "2026-09-14", "status": "confirmed", "updated_at": "2026-09-15 09:00:00"}
    ]
    assert service.analytics_days("站点甲", "2026-09-14") == [
        {"business_date": "2026-09-14", "status": "confirmed"}
    ]
    assert service.data_flags("站点甲", ["2026-09-14", "2026-09-15"]) == {
        "2026-09-14": {"has_shift": True, "has_reports": True},
        "2026-09-15": {"has_shift": False, "has_reports": False},
    }
    assert service.fuel_price_tier_history("站点甲") == [
        {
            "business_date": "2026-09-14",
            "oil": "92#",
            "volume": 20,
            "tier_price": 7.2,
            "order_status": "已支付",
            "cancel_status": "已消单",
        }
    ]
    assert service.history_metadata("站点甲", 120) == [
        {
            "business_date": "2026-09-15",
            "status": "open",
            "shift_report_mode": "pending",
            "updated_at": "2026-09-15 10:00:00",
            "order_count": 0,
            "first_payment_time": None,
            "last_payment_time": None,
            "has_shift_report": True,
            "source_count": 1,
        },
        {
            "business_date": "2026-09-14",
            "status": "confirmed",
            "shift_report_mode": "available",
            "updated_at": "2026-09-15 09:00:00",
            "order_count": 2,
            "first_payment_time": "2026-09-14 09:00:00",
            "last_payment_time": "2026-09-14 10:00:00",
            "has_shift_report": False,
            "source_count": 2,
        },
    ]
