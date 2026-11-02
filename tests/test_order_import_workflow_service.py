import sqlite3
from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from petrol_station_app.customer_metrics_service import CustomerMetricsService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.import_revision_repository import ImportRevisionRepository
from petrol_station_app.business_date_policy import BusinessDatePolicy


@pytest.fixture(autouse=True)
def fixed_business_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None:
        setattr(self, 'today', today or (lambda: date(2026, 9, 15))))


def _create_schema(database):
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
        CREATE TABLE order_import_batches(
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            station_name TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE order_records(
            id INTEGER PRIMARY KEY,
            business_day_id INTEGER NOT NULL,
            import_batch_id TEXT NOT NULL,
            order_type TEXT NOT NULL,
            order_no TEXT NOT NULL,
            payment_time TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(business_day_id, order_type, order_no)
        );
        CREATE TABLE report_batches(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL,
            needs_regeneration INTEGER NOT NULL,
            failure_reason TEXT NOT NULL DEFAULT '',
            completed_at TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE report_files(id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL);
        CREATE TABLE customer_refreshes(station_name TEXT NOT NULL, business_date TEXT NOT NULL);
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        CREATE TABLE business_fact_revisions(
            id INTEGER PRIMARY KEY, station_name TEXT, business_date TEXT, object_type TEXT,
            object_key TEXT, revision INTEGER, action TEXT, source_id TEXT, payload_json TEXT,
            actor TEXT, reason TEXT, created_at TEXT
        );
        """
    )
    connection.close()


def _seed(database):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        INSERT INTO business_days(id, station_name, business_date) VALUES (1, '站点甲', '2026-09-15');
        INSERT INTO order_import_batches VALUES (
            'import_1', '订单.xlsx', 'hash-1', '站点甲', 'orders/订单.xlsx', '2026-09-15 08:00:00'
        );
        INSERT INTO order_records VALUES (1, 1, 'import_1', 'fuel', 'F-1', '2026-09-15 08:00:00', '{}', '2026-09-15 08:00:00');
        INSERT INTO order_records VALUES (2, 1, 'import_1', 'fuel', 'F-2', '2026-09-15 08:01:00', '{}', '2026-09-15 08:00:00');
        INSERT INTO report_batches VALUES (1, '站点甲', '2026-09-15', 'valid', 0, '', '');
        INSERT INTO report_files VALUES (1, 1);
        """
    )
    connection.close()


def _record_refresh(monkeypatch):
    def record_refresh(service, connection, station_name, business_dates):
        connection.executemany(
            "INSERT INTO customer_refreshes(station_name, business_date) VALUES (?, ?)",
            [(station_name, business_date) for business_date in business_dates],
        )

    monkeypatch.setattr(CustomerMetricsService, "refresh_in_connection", record_refresh)


def _service(database, monkeypatch):
    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    _record_refresh(monkeypatch)
    return OrderImportWorkflowService(connect, lambda: "2026-09-15 12:00:00")


def _record_service(database, monkeypatch):
    def connect():
        connection = sqlite3.connect(database)
        connection.row_factory = sqlite3.Row
        return connection

    _record_refresh(monkeypatch)
    return OrderImportWorkflowService(connect, lambda: "2026-09-15 12:00:00")


def _revision(database):
    with sqlite3.connect(database) as connection:
        connection.row_factory = sqlite3.Row
        return ImportRevisionRepository.revision(ImportRevisionRepository(connection).snapshot('import_1', '站点甲', 'order'))


def test_order_import_workflow_service_deletes_batch_and_invalidates_reports_in_one_transaction(tmp_path, monkeypatch):
    database = tmp_path / "order-import-delete.db"
    _create_schema(database)
    _seed(database)

    deleted = _service(database, monkeypatch).delete("import_1", "站点甲", expected_revision=_revision(database), reason='移除错误来源')

    assert deleted == {
        "batch_id": "import_1",
        "filename": "订单.xlsx",
        "deleted_orders": 2,
        "business_dates": [{"business_date": "2026-09-15", "deleted_orders": 2, "remaining_orders": 0}],
        "remaining_days": [],
        "reports_invalidated": 1,
        "report_files_removed": 0,
        "cleared_business_dates": ["2026-09-15"],
    }
    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("order_import_batches", "order_records", "customer_refreshes")
    ]
    report = connection.execute(
        "SELECT status, needs_regeneration FROM report_batches WHERE id = 1"
    ).fetchone()
    logs = connection.execute("SELECT action, level FROM operation_logs ORDER BY id").fetchall()
    connection.close()
    assert counts == [0, 0, 1]
    assert report == ("invalidated", 1)
    assert logs == [
        ("business_day_reports_invalidated", "warning"),
        ("orders_import_deleted", "warning"),
    ]


def test_order_import_delete_rolls_back_when_audit_logging_fails(tmp_path, monkeypatch):
    database = tmp_path / "order-import-delete-rollback.db"
    _create_schema(database)
    _seed(database)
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
        _service(database, monkeypatch).delete("import_1", "站点甲", expected_revision=_revision(database), reason='移除错误来源')

    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("order_import_batches", "order_records", "customer_refreshes", "operation_logs")
    ]
    report = connection.execute(
        "SELECT status, needs_regeneration FROM report_batches WHERE id = 1"
    ).fetchone()
    connection.close()
    assert counts == [1, 2, 0, 0]
    assert report == ("valid", 0)


def test_order_import_record_rolls_back_when_audit_logging_fails(tmp_path, monkeypatch):
    database = tmp_path / "order-import-record-rollback.db"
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
    workbook = SimpleNamespace(
        fuel=pd.DataFrame([{"订单号": "F-1", "支付时间": "2026-09-15 08:00:00"}]),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
    )

    with pytest.raises(sqlite3.IntegrityError, match="injected operation-log failure"):
        _record_service(database, monkeypatch).record(
            "订单.xlsx", "record-hash", "orders/订单.xlsx", {"2026-09-15": workbook}, "站点甲"
        )

    connection = sqlite3.connect(database)
    counts = [
        connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        for table in ("business_days", "order_import_batches", "order_records", "customer_refreshes", "operation_logs")
    ]
    connection.close()
    assert counts == [0, 0, 0, 0, 0]
