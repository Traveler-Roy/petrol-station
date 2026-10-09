import sqlite3

from petrol_station_app.order_import_query_service import OrderImportQueryRepository, OrderImportQueryService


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


def test_order_import_query_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = OrderImportQueryRepository(connection)

    assert repository.hashes("站点甲", ["hash-1"]) == set()
    assert repository.batches("站点甲") == ([], [])
    assert repository.source_batches("站点甲", "2026-09-15") == ([], [])
    assert repository.station_counts() == []
    assert repository.metadata("站点甲", ["hash-1"]) == {"order": [], "shift_report": [], "reference": []}
    assert len(connection.statements) == 11


def test_order_import_query_service_preserves_empty_read_shapes(tmp_path):
    database = tmp_path / "imports.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(id INTEGER PRIMARY KEY, station_name TEXT NOT NULL, business_date TEXT NOT NULL);
        CREATE TABLE order_import_batches(id TEXT PRIMARY KEY, station_name TEXT NOT NULL, filename TEXT NOT NULL, file_hash TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE order_records(business_day_id INTEGER NOT NULL, import_batch_id TEXT NOT NULL, order_type TEXT NOT NULL);
        CREATE TABLE shift_report_imports(id TEXT PRIMARY KEY, business_day_id INTEGER NOT NULL, station_name TEXT NOT NULL, filename TEXT NOT NULL, file_hash TEXT NOT NULL, shift_date TEXT NOT NULL, gun_payload_json TEXT NOT NULL, created_at TEXT NOT NULL);
        CREATE TABLE customer_references(business_day_id INTEGER NOT NULL, file_hash TEXT NOT NULL);
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = OrderImportQueryService(connect)
    assert service.existing_hashes(["missing"], "站点甲") == set()
    assert service.list_batches("站点甲") == []
    assert service.source_batches("2026-09-15", "站点甲") == []
    assert service.station_counts() == {}
    assert service.existing_metadata(["missing"], "站点甲") == {}
