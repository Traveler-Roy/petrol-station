import sqlite3
from datetime import date

from petrol_station_app.business_date_policy import BusinessDatePolicy
from mutation_schema import add_mutation_schema

import pytest

from petrol_station_app.business_day_workflow_service import BusinessDayWorkflowRepository, BusinessDayWorkflowService


@pytest.fixture(autouse=True)
def isolated_business_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,9,15))))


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


def _connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def _initialize(database, reject_log=False, with_shift_report=False):
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE business_days(
            id INTEGER PRIMARY KEY,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            shift_report_mode TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE order_records(id INTEGER PRIMARY KEY, business_day_id INTEGER NOT NULL);
        CREATE TABLE shift_report_imports(id INTEGER PRIMARY KEY, business_day_id INTEGER NOT NULL);
        CREATE TABLE operation_logs(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            action TEXT NOT NULL,
            detail TEXT NOT NULL,
            level TEXT NOT NULL
        );
        INSERT INTO business_days VALUES (1, '站点甲', '2026-09-15', 'pending', '2026-09-15 08:00:00');
        INSERT INTO order_records VALUES (1, 1);
        """
    )
    add_mutation_schema(connection)
    connection.execute("ALTER TABLE business_days ADD COLUMN status TEXT NOT NULL DEFAULT 'open'")
    if with_shift_report:
        connection.execute("INSERT INTO shift_report_imports VALUES (1, 1)")
    if reject_log:
        connection.executescript(
            """
            CREATE TRIGGER reject_skip_log BEFORE INSERT ON operation_logs
            BEGIN
                SELECT RAISE(ABORT, 'injected failure');
            END;
            """
        )
    connection.commit()
    connection.close()


def test_business_day_workflow_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = BusinessDayWorkflowRepository(connection)

    assert repository.day_id_with_orders("站点甲", "2026-09-15") is None
    assert len(connection.statements) == 1


def test_skip_shift_report_records_workflow_and_audit_log_in_one_transaction(tmp_path):
    database = tmp_path / "workflow.db"
    _initialize(database)
    service = BusinessDayWorkflowService(lambda: _connect(database), lambda: "2026-09-15 12:00:00")

    assert service.skip_shift_report("站点甲", "2026-09-15", "缺少班报来源", 0) == {
        "business_date": "2026-09-15",
        "shift_report_mode": "skipped",
    }

    verification = _connect(database)
    try:
        state = verification.execute("SELECT shift_report_mode FROM business_days WHERE id = 1").fetchone()
        log = verification.execute("SELECT action, level FROM operation_logs").fetchone()
    finally:
        verification.close()

    assert state["shift_report_mode"] == "skipped"
    assert dict(log) == {"action": "shift_report_skipped", "level": "warning"}


def test_skip_shift_report_rolls_back_state_when_audit_log_fails(tmp_path):
    database = tmp_path / "workflow.db"
    _initialize(database, reject_log=True)
    service = BusinessDayWorkflowService(lambda: _connect(database), lambda: "2026-09-15 12:00:00")

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        service.skip_shift_report("站点甲", "2026-09-15", "缺少班报来源", 0)

    verification = _connect(database)
    try:
        state = verification.execute("SELECT shift_report_mode FROM business_days WHERE id = 1").fetchone()
        logs = verification.execute("SELECT COUNT(*) AS count FROM operation_logs").fetchone()
    finally:
        verification.close()

    assert state["shift_report_mode"] == "pending"
    assert logs["count"] == 0


def test_skip_shift_report_rejects_existing_shift_report(tmp_path):
    database = tmp_path / "workflow.db"
    _initialize(database, with_shift_report=True)
    service = BusinessDayWorkflowService(lambda: _connect(database), lambda: "2026-09-15 12:00:00")

    with pytest.raises(ValueError, match="已导入综合班报"):
        service.skip_shift_report("站点甲", "2026-09-15", "缺少班报来源", 0)
