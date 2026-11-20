from datetime import date
from pathlib import Path
import sqlite3

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import backup_service, database, file_utils, paths
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "app"))
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(
        self, "today", today or (lambda: date(2026, 8, 1))))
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


@pytest.mark.parametrize("upgrading", [False, True])
def test_windows_registered_paths_match_portable_backup_manifest(tmp_path, upgrading):
    source, report = _seed()
    with sqlite3.connect(paths.database_path()) as connection:
        for table, column in (("order_import_batches", "stored_path"), ("report_files", "file_path")):
            connection.execute(f"UPDATE {table} SET {column} = replace({column}, '/', char(92))")
        registered = connection.execute("SELECT file_path FROM report_files").fetchone()[0]
    connection.close()
    assert "\\" in registered
    if upgrading:
        _downgrade_marker()
        database.upgrade_database()
        backup = next((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    else:
        backup = backup_service.create_full_backup(tmp_path / "exports")
    assert backup_service.validate_full_backup(backup)["valid"]
    for original in (source, report):
        assert (backup / original.relative_to(paths.application_root())).read_bytes() == original.read_bytes()
    with sqlite3.connect(backup / "runtime/data/petrol_station.db") as connection:
        assert connection.execute("SELECT file_path FROM report_files").fetchone()[0] == registered
    connection.close()


def test_full_backup_validation_rejects_same_size_tampering(tmp_path):
    source, _ = _seed()
    backup = backup_service.create_full_backup(tmp_path / "exports")
    copied = backup / source.relative_to(paths.application_root())
    copied.write_bytes(b"tampered source")  # same length as "source workbook"

    with pytest.raises(backup_service.BackupError, match="身份校验失败"):
        backup_service.validate_full_backup(backup)


def test_full_backup_retries_when_source_revision_changes(tmp_path, monkeypatch):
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
                recorded_by="", reason="", station_name="盈曦建北加油站", expected_revision=None,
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
    database.upgrade_database()
    backups = list((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert len(backups) == 1
    result = backup_service.validate_full_backup(backups[0])
    assert result["schema_version"] == migrations.CURRENT_SCHEMA_VERSION - 1
    for original in (source, report, manifest):
        assert (backups[0] / original.relative_to(paths.application_root())).read_bytes() == original.read_bytes()
    database.upgrade_database()
    assert len(list((paths.backups_dir() / "full").glob("pre_upgrade_*"))) == 1


def test_missing_source_aborts_upgrade_without_touching_database():
    from petrol_station_app import migrations
    source, _ = _seed()
    source.unlink()
    _downgrade_marker()
    original = paths.database_path().read_bytes()
    with pytest.raises(migrations.MigrationError, match="完整恢复点创建失败"):
        database.upgrade_database()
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
        database.upgrade_database()
    assert paths.database_path().read_bytes() == original
    backup = next((paths.backups_dir() / "full").glob("pre_upgrade_*"))
    assert backup_service.validate_full_backup(backup)["valid"]
    assert (backup / source.relative_to(paths.application_root())).exists()
