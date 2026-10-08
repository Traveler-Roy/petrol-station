from pathlib import Path
from datetime import date
import sqlite3

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import backup_service, database, file_utils, paths
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "app"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 8, 1))),
    )
    database.ensure_runtime_dirs()


def _seed() -> tuple[Path, Path]:
    day = "2026-08-01"
    source = paths.uploads_dir() / "orders" / "source.xlsx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"source workbook")
    workbook = OrderWorkbook(
        path=str(source),
        fuel=pd.DataFrame([{
            "订单号": "001", "支付时间": f"{day} 10:00:00", "订单状态": "已支付",
            "油号": "92#", "油量(升)": 10, "实付金额": 70,
            "客户子编号": "001", "手机号": "13800000001",
        }]),
        recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=["油品"],
    )
    OrderImportWorkflowService().record("source.xlsx", "source-hash", source, {day: workbook}, "盈曦建北加油站")
    report_dir = file_utils.report_output_dir(day)
    report_dir.mkdir(parents=True)
    report = report_dir / "report.xlsx"
    report.write_bytes(b"generated report")
    ReportBatchWorkflowService().record(day, {"sales_daily": report}, "盈曦建北加油站", "orders_and_shift")
    return source, report


def test_full_backup_contains_database_registered_files_and_valid_manifest(tmp_path):
    source, report = _seed()

    backup = backup_service.create_full_backup(tmp_path / "exports")
    result = backup_service.validate_full_backup(backup)

    assert result["valid"] is True
    assert result["schema_version"] >= 7
    assert (backup / source.relative_to(paths.application_root())).read_bytes() == source.read_bytes()
    assert (backup / report.relative_to(paths.application_root())).read_bytes() == report.read_bytes()
    assert (backup / "runtime/data/petrol_station.db").is_file()
    assert not list((tmp_path / "exports").glob(".*.creating"))


def test_full_backup_validation_rejects_same_size_tampering(tmp_path):
    source, _ = _seed()
    backup = backup_service.create_full_backup(tmp_path / "exports")
    copied = backup / source.relative_to(paths.application_root())
    copied.write_bytes(b"tampered source")  # same length as "source workbook"

    with pytest.raises(backup_service.BackupError, match="身份校验失败"):
        backup_service.validate_full_backup(backup)


def test_full_backup_retries_when_source_revision_changes(tmp_path, monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2026, 8, 1))))
    _seed()
    real_backup = backup_service._database_backup
    calls = 0

    def mutate_once(target):
        nonlocal calls
        real_backup(target)
        calls += 1
        if calls == 1:
            ManualSupplementWriteService().save(
                "2026-08-01", "non_oil", {"cash_amount": 1},
                recorded_by="", reason="模拟备份期间来源变化", station_name="盈曦建北加油站", expected_revision=0,
            )

    monkeypatch.setattr(backup_service, "_database_backup", mutate_once)

    backup = backup_service.create_full_backup(tmp_path / "exports")

    assert calls == 2
    assert backup_service.validate_full_backup(backup)["valid"] is True
    assert len(list((tmp_path / "exports").glob("recovery_*"))) == 1


def test_full_backup_endpoint_creates_a_valid_default_recovery_point():
    from petrol_station_app.app import app

    _seed()
    response = TestClient(app).post("/api/system/create-full-backup")

    assert response.status_code == 200
    payload = response.json()
    backup = Path(payload["path"])
    assert payload["created"] is True
    assert payload["file_count"] >= 3
    assert backup.parent == paths.backups_dir() / "full"
    assert backup_service.validate_full_backup(backup)["valid"] is True


def _downgrade_marker():
    from petrol_station_app.migrations import CURRENT_SCHEMA_VERSION
    with sqlite3.connect(paths.database_path()) as connection:
        connection.execute("DELETE FROM schema_migrations WHERE version = ?", (CURRENT_SCHEMA_VERSION,))
    database.invalidate_database_initialization()


def test_startup_upgrade_preserves_original_files_and_old_schema():
    from petrol_station_app import migrations
    source, report = _seed()
    manifest = report.parent / "manifest.json"
    manifest.write_text('{"legacy": true}', encoding="utf-8")
    _downgrade_marker()
    database.init_database()
    backups = list((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert len(backups) == 1
    result = backup_service.validate_full_backup(backups[0])
    assert result["schema_version"] == migrations.CURRENT_SCHEMA_VERSION - 1
    for original in (source, report, manifest):
        assert (backups[0] / original.relative_to(paths.application_root())).read_bytes() == original.read_bytes()
    database.init_database()
    assert len(list((paths.backups_dir() / "full").glob("pre_upgrade_*"))) == 1


def test_missing_source_aborts_upgrade_without_touching_database():
    from petrol_station_app import migrations
    source, _ = _seed()
    source.unlink()
    _downgrade_marker()
    original = paths.database_path().read_bytes()
    with pytest.raises(migrations.MigrationError, match="完整恢复点创建失败"):
        database.init_database()
    assert paths.database_path().read_bytes() == original
    assert not list((paths.backups_dir() / "full").iterdir())


def test_failed_migration_retains_complete_recovery_point(monkeypatch):
    from petrol_station_app import migrations
    source, _ = _seed()
    _downgrade_marker()
    original = paths.database_path().read_bytes()
    monkeypatch.setattr(migrations, "MIGRATIONS", [
        (migrations.CURRENT_SCHEMA_VERSION, "broken", "INSERT INTO missing_table VALUES (1)")
    ])
    with pytest.raises(migrations.MigrationError):
        database.init_database()
    assert paths.database_path().read_bytes() == original
    backup = next((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert backup_service.validate_full_backup(backup)["valid"]
    assert (backup / source.relative_to(paths.application_root())).exists()


def _seed_actual_v15(tmp_path, monkeypatch):
    """Build a genuine v15 database before applying the activation migration."""
    from petrol_station_app import migrations

    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "schema15-app"))
    with monkeypatch.context() as old_program:
        old_program.setattr(migrations, "CURRENT_SCHEMA_VERSION", 15)
        old_program.setattr(migrations, "MIGRATIONS", [item for item in migrations.MIGRATIONS if item[0] <= 15])
        database.ensure_runtime_dirs()
        source, report = _seed()
    manifest = report.parent / "manifest.json"
    manifest.write_text('{"financial_rule_version":"orders-v1","legacy":true}', encoding="utf-8")
    with sqlite3.connect(paths.database_path()) as connection:
        assert migrations.schema_version(connection) == 15
        key = connection.execute("SELECT customer_key FROM customer_identities WHERE customer_id='001'").fetchone()[0]
        connection.execute(
            "UPDATE customer_identities SET manually_excluded=1, exclusion_reason='人工标记平台账户', revision=1 WHERE customer_key=?",
            (key,),
        )
        connection.execute(
            "INSERT INTO customer_followups(station_name, customer_id, action_type, note, created_at, customer_key, identity_status) "
            "VALUES ('盈曦建北加油站','001','call','保留旧跟进','2026-08-01',?,'linked')", (key,),
        )
        connection.execute(
            "INSERT INTO customer_daily_metrics(station_name,business_date,customer_id,order_count,paid_amount) "
            "VALUES ('盈曦建北加油站','2026-08-01','001',1,70)"
        )
        assert connection.execute(
            "UPDATE customer_daily_metrics_v2 SET paid_amount=999 WHERE customer_key=?", (key,),
        ).rowcount == 1
        connection.execute(
            "INSERT OR REPLACE INTO customer_intelligence_state VALUES ('盈曦建北加油站','old-rules-signature','2026-08-01')"
        )
        connection.execute("UPDATE report_batches SET financial_rule_version='orders-v1', needs_regeneration=0")
    database.invalidate_database_initialization()
    return source, report, manifest


def _source_rows(db_path):
    tables = (
        "order_records", "order_import_batches", "business_days", "report_files",
        "customer_identities", "customer_identity_observations", "customer_followups",
        "business_fact_revisions", "object_revisions",
    )
    with sqlite3.connect(db_path) as connection:
        return {table: connection.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall() for table in tables}


def test_real_v15_to_v16_preserves_sources_flags_and_complete_recovery(tmp_path, monkeypatch):
    from petrol_station_app import migrations
    from petrol_station_app.report_batch_query_service import ReportBatchQueryService

    source, report, manifest = _seed_actual_v15(tmp_path, monkeypatch)
    before = _source_rows(paths.database_path())
    files = {path: path.read_bytes() for path in (source, report, manifest)}
    database.init_database()

    assert _source_rows(paths.database_path()) == before
    with sqlite3.connect(paths.database_path()) as connection:
        assert migrations.schema_version(connection) == 16
        for table in ("customer_daily_metrics", "customer_daily_metrics_v2", "customer_intelligence_state"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        assert connection.execute("SELECT financial_rule_version,needs_regeneration FROM report_batches").fetchall() == [("orders-v1", 1)]
    assert {path: path.read_bytes() for path in files} == files
    history = ReportBatchQueryService().history("盈曦建北加油站")
    assert len(history) == 1
    assert history[0]["financial_rule_label"] == "旧口径（订单）"
    assert history[0]["financial_rule_stale"] is True
    assert history[0]["needs_regeneration"] is True
    with pytest.raises(ValueError, match="旧财务口径"):
        ReportBatchQueryService().registered_report_file(
            report.name, "盈曦建北加油站", batch_id=report.parent.name,
        )
    (recovery,) = list((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert backup_service.validate_full_backup(recovery)["schema_version"] == 15
    recovery_db = recovery / "runtime/data/petrol_station.db"
    assert _source_rows(recovery_db) == before
    with sqlite3.connect(recovery_db) as connection:
        for table in ("customer_daily_metrics", "customer_daily_metrics_v2", "customer_intelligence_state"):
            assert connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 1
        assert connection.execute("SELECT needs_regeneration FROM report_batches").fetchone()[0] == 0
    for original, payload in files.items():
        assert (recovery / original.relative_to(paths.application_root())).read_bytes() == payload
    database.init_database()
    assert len(list((paths.backups_dir() / "full").glob("pre_upgrade_*"))) == 1
    from petrol_station_app.customer_metrics_service import CustomerMetricsService
    rebuilt = CustomerMetricsService().daily_metrics("盈曦建北加油站", "2026-08-01")
    assert len(rebuilt) == 1
    assert rebuilt[0]["paid_amount"] == 70
    assert rebuilt[0]["manually_excluded"] == 1
    assert _source_rows(paths.database_path()) == before


def test_failed_v16_activation_retains_v15_database_and_recovery(tmp_path, monkeypatch):
    from petrol_station_app import migrations
    from petrol_station_app.financial_fact_repository import FinancialRuleActivationRepository

    source, report, manifest = _seed_actual_v15(tmp_path, monkeypatch)
    original = paths.database_path().read_bytes()
    original_rows = _source_rows(paths.database_path())
    activate = FinancialRuleActivationRepository.install

    def fail_after_invalidating(self):
        activate(self)
        assert self.connection.execute("SELECT COUNT(*) FROM customer_daily_metrics_v2").fetchone()[0] == 0
        raise RuntimeError("injected activation failure after projection clearing")

    monkeypatch.setattr(FinancialRuleActivationRepository, "install", fail_after_invalidating)
    with pytest.raises(migrations.MigrationError, match="injected activation failure"):
        database.init_database()
    assert paths.database_path().read_bytes() == original
    assert _source_rows(paths.database_path()) == original_rows
    with sqlite3.connect(paths.database_path()) as connection:
        assert migrations.schema_version(connection) == 15
        assert connection.execute("SELECT COUNT(*) FROM customer_daily_metrics_v2").fetchone()[0] == 1
    (recovery,) = list((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert backup_service.validate_full_backup(recovery)["schema_version"] == 15
    assert _source_rows(recovery / "runtime/data/petrol_station.db") == original_rows
    for path in (source, report, manifest):
        assert (recovery / path.relative_to(paths.application_root())).read_bytes() == path.read_bytes()
    assert not list(paths.database_path().parent.glob(".petrol_station.initialize_*.db"))
