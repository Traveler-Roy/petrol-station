"""Behavior regressions for the risk-first architecture remediation."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, paths
from petrol_station_app.app import app
from petrol_station_app.business_day_repository import BusinessDayRepository
from petrol_station_app.file_utils import contained_path, strict_business_date
from petrol_station_app.order_import_application_service import OrderImportApplicationService, ImportApplicationError, StagedUpload
from petrol_station_app.station_settings_service import ConfigurationConflict, StationSettingsService
from petrol_station_app.station_write_service import begin_station_write


@pytest.fixture
def stations(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: tmp_path / "runtime")
    service = StationSettingsService()
    settings = service.get()
    service.save({**settings, "stations": ["甲", "乙"], "active_station": "乙"})
    return service


def headers(station="甲", revision=None):
    result = {"X-Station": quote(station, safe="")}
    if revision is not None:
        result["If-Match"] = str(revision)
    return result


def test_rebuild_uses_request_station(stations, monkeypatch):
    calls = []
    from petrol_station_app.business_day_workflow_service import BusinessDayWorkflowService
    monkeypatch.setattr(BusinessDayWorkflowService, "rebuild_order_business_days",
                        lambda self, name, boundary, **kwargs: calls.append((name, boundary, kwargs)) or {})
    with TestClient(app) as client:
        response = client.post("/api/settings/rebuild-order-business-days", headers=headers(), json={"confirm": True,
            'expected_revision': 'a' * 64, 'reason': '隔离站重算'})
    assert response.status_code == 200
    assert calls == [("甲", "08:00", {'expected_revision': 'a' * 64, 'reason': '隔离站重算'})]


@pytest.mark.parametrize("value", ["../2026-09-27", "/tmp/2026-09-27", "2026-02-30", "2026-9-1", "2026-09-27/../../escape", "", "C:\\temp\\2026-09-27"])
def test_reference_date_rejected_before_staging(stations, monkeypatch, value):
    from petrol_station_app.routers import imports
    async def forbidden(*args):
        pytest.fail("invalid date reached staging")
    monkeypatch.setattr(imports, "_stage_upload_batch", forbidden)
    with TestClient(app) as client:
        response = client.post("/api/references/import", headers=headers(), data={"business_date": value}, files={"files": ("a.xlsx", b"test")})
    assert response.status_code == 422


def test_reference_service_rejects_invalid_date_and_cleans_staging(stations, tmp_path):
    source = tmp_path / "staged.xlsx"
    source.write_bytes(b"test")
    with pytest.raises(ImportApplicationError) as error:
        OrderImportApplicationService().import_references("甲", "../escape", [StagedUpload("a.xlsx", source, "abc", 4)])
    assert error.value.status_code == 422
    assert not source.exists()


def test_archive_symlink_cannot_escape(tmp_path):
    root = tmp_path / "uploads"
    outside = tmp_path / "outside"
    root.mkdir(); outside.mkdir()
    (root / "references").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        contained_path(root, "references", "2026-09-27", "abc")
    assert strict_business_date("2024-02-29") == "2024-02-29"


def test_settings_require_revision_and_preserve_other_station(stations):
    with TestClient(app) as client:
        initial = client.get("/api/settings/station", headers=headers()).json()
        settings = {**initial["settings"], "business_day_boundary": "09:00"}
        assert settings["active_station"] == "甲"
        assert client.put("/api/settings/station", headers=headers(), json={"settings": settings}).status_code == 428
        saved = client.put("/api/settings/station", headers=headers(revision=initial["revision"]), json={"settings": settings})
        assert saved.status_code == 200
        conflict = client.put("/api/settings/station", headers=headers(revision=initial["revision"]), json={"settings": settings})
        assert conflict.status_code == 409
        assert conflict.json()["detail"]["code"] == "configuration_conflict"
    assert stations.get_for_station("甲")["business_day_boundary"] == "09:00"
    assert stations.get_for_station("乙")["business_day_boundary"] == "08:00"
    assert stations.get()["active_station"] == "乙"


def test_concurrent_configuration_writes_have_one_winner(stations):
    snapshot = stations.snapshot("甲")
    barrier = Barrier(2)
    def save(boundary):
        barrier.wait(timeout=5)
        try:
            stations.mutate_configuration("save", "甲", snapshot["revision"], {**snapshot["settings"], "business_day_boundary": boundary}, "甲")
            return "saved"
        except ConfigurationConflict:
            return "conflict"
    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(save, value) for value in ("09:00", "10:00")]
        assert sorted(f.result(timeout=15) for f in futures) == ["conflict", "saved"]


def test_deleted_station_cannot_receive_import(stations):
    stations.mutate_configuration("delete", "甲", stations.snapshot()["revision"])
    with database.connect() as connection:
        with pytest.raises(ValueError, match="站点不存在"):
            begin_station_write(connection, "甲")
        assert connection.execute("SELECT COUNT(*) FROM business_days WHERE station_name='甲'").fetchone()[0] == 0


def test_station_with_data_cannot_be_deleted_in_transaction(stations):
    with database.connect() as connection:
        begin_station_write(connection, "甲")
        day_id = BusinessDayRepository(connection).ensure_day("甲", "2026-09-27", database.now_text())
        connection.execute("INSERT INTO manual_supplements(business_day_id, category, payload_json, created_at, updated_at) VALUES (?, 'test', '{}', ?, ?)", (day_id, database.now_text(), database.now_text()))
    with pytest.raises(ValueError, match="已有业务日数据"):
        stations.mutate_configuration("delete", "甲", stations.snapshot()["revision"])


def test_business_writes_do_not_reinitialize_schema(stations, monkeypatch):
    database.ensure_runtime_dirs()
    def forbidden(*args):
        pytest.fail("ordinary write triggered schema initialization")
    monkeypatch.setattr(database.database_schema, "apply_base_schema", forbidden)
    with database.connect() as connection:
        connection.execute("UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1")
    database.ensure_runtime_dirs()


@pytest.mark.parametrize("kind", ["shift", "supplement", "followup"])
def test_deleted_station_cannot_receive_first_business_write(stations, kind):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
    from petrol_station_app.customer_followup_service import CustomerFollowupService
    stations.mutate_configuration("delete", "甲", stations.snapshot()["revision"])
    with pytest.raises(ValueError, match="站点不存在"):
        if kind == "shift":
            ShiftWorkflowService(require_active_station=True).save_draft("2026-09-27", {}, "甲", 0)
        elif kind == "supplement":
            ManualSupplementWriteService(require_active_station=True).save("2026-09-27", "non_oil", {}, "测试", "测试", "甲", 0)
        else:
            CustomerFollowupService(require_active_station=True).record("甲", "客户", "followup", "测试")
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM business_days WHERE station_name = '甲'").fetchone()[0] == 0
        assert connection.execute("SELECT COUNT(*) FROM customer_followups WHERE station_name = '甲'").fetchone()[0] == 0
