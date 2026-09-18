import sqlite3

from petrol_station_app.order_record_query_service import OrderRecordQueryRepository, OrderRecordQueryService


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


def test_order_record_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = OrderRecordQueryRepository(connection)

    assert repository.records_for_business_day("站点甲", "2026-09-15") == []
    assert len(connection.statements) == 1


def test_order_record_query_service_restores_workbook_categories(tmp_path):
    database = tmp_path / "orders.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL
        );
        CREATE TABLE order_records(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            order_type TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        INSERT INTO business_days VALUES (1, '站点甲', '2026-09-15');
        INSERT INTO order_records VALUES (1, 1, 'fuel', '{"订单号":"F-1","油号":"92#"}');
        INSERT INTO order_records VALUES (2, 1, 'recharge', '{"订单号":"R-1","实付金额":100}');
        INSERT INTO order_records VALUES (3, 1, 'store', '{"订单号":"S-1","商品名称":"纸抽"}');
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = OrderRecordQueryService(connect)
    workbook = service.load_business_day_workbook("站点甲", "2026-09-15")

    assert workbook is not None
    assert workbook.path == "sqlite://站点甲/2026-09-15"
    assert workbook.fuel["订单号"].tolist() == ["F-1"]
    assert workbook.recharge["订单号"].tolist() == ["R-1"]
    assert workbook.store["订单号"].tolist() == ["S-1"]
    assert service.load_business_day_workbook("站点甲", "2026-09-16") is None
