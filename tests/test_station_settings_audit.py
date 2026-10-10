from __future__ import annotations

import json
import sqlite3

import pytest

from petrol_station_app.operation_log_repository import (
    OperationLogRepository,
    OperationLogService,
)
from petrol_station_app.station_application_service import (
    StationApplicationError,
    StationApplicationService,
)
from petrol_station_app.routers.system import (
    StationSettingsRequest,
    get_station_settings,
    list_operation_logs,
    put_station_settings,
)
from petrol_station_app.station_settings_service import StationSettingsService


@pytest.fixture
def station_home(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "app"))
    return tmp_path / "app"


@pytest.fixture
def station_app(station_home):
    return StationApplicationService()


def test_settings_save_audits_only_changed_fields_with_before_and_after(station_home):
    before = get_station_settings()["settings"]
    updated = {
        **before,
        "business_day_boundary": "07:30",
        "density": {**before["density"], "92#": 0.76},
        "payment_mapping": {**before["payment_mapping"], "微信": "微信收款"},
    }

    response = put_station_settings(StationSettingsRequest(settings=updated), str(get_station_settings()["revision"]))

    assert response["settings"]["business_day_boundary"] == "07:30"
    logs = list_operation_logs()["operations"]
    audit = next(row for row in logs if row["action"] == "station_settings_saved")
    detail = json.loads(audit["detail"])
    assert detail["schema"] == "station-settings-audit/v1"
    assert detail["station"] == before["active_station"]
    assert detail["categories"] == [
        "business_day_boundary",
        "payment_mapping",
        "other_business_settings",
    ]
    assert detail["changes"] == {
        "business_day_boundary": {"before": "08:00", "after": "07:30"},
        "density.92#": {"before": before["density"]["92#"], "after": 0.76},
        "payment_mapping.微信": {"before": before["payment_mapping"]["微信"], "after": "微信收款"},
    }
    assert "density.95#" not in detail["changes"]
    assert "payment_mapping.支付宝" not in detail["changes"]


def test_unchanged_settings_save_does_not_claim_a_configuration_change(station_app):
    settings = station_app.settings()["settings"]

    response = station_app.save_settings(settings)

    assert response["settings"] == settings
    assert OperationLogService().recent() == []


def test_failed_settings_save_does_not_write_a_success_audit(station_app):
    settings = station_app.settings()["settings"]
    settings["business_day_boundary"] = "25:90"

    with pytest.raises(StationApplicationError) as error:
        station_app.save_settings(settings)
    assert error.value.status_code == 422
    assert OperationLogService().recent() == []


def test_database_save_failure_does_not_write_a_success_audit(station_app, monkeypatch):
    settings = station_app.settings()["settings"]

    def fail_save(self, payload, effective_at=None, on_saved=None):
        raise RuntimeError("injected database failure")

    monkeypatch.setattr(StationSettingsService, "save", fail_save)
    with pytest.raises(RuntimeError, match="injected database failure"):
        station_app.save_settings(settings)

    assert OperationLogService().recent() == []


@pytest.mark.parametrize("fail_at", [2, 3])
def test_audit_insert_failure_rolls_back_settings_directory_and_prior_audits(
    station_app, monkeypatch, fail_at
):
    settings_service = StationSettingsService()
    before = settings_service.get()
    prior_log = OperationLogService().add("prior_action", "existing record")
    logs_before = OperationLogService().recent()
    target_station = "审计事务回滚测试站"
    payload = {
        **before,
        "stations": [*before["stations"], target_station],
        "active_station": target_station,
        "business_day_boundary": "07:15",
    }
    original_add = OperationLogRepository.add
    inserted = 0
    attempted_actions = []

    def fail_selected_insert(self, action, detail, level, created_at):
        nonlocal inserted
        inserted += 1
        attempted_actions.append(action)
        if inserted == fail_at:
            raise sqlite3.IntegrityError("injected audit insert failure")
        original_add(self, action, detail, level, created_at)

    monkeypatch.setattr(OperationLogRepository, "add", fail_selected_insert)
    with pytest.raises(sqlite3.IntegrityError, match="injected audit insert failure"):
        station_app.save_settings(payload)

    after = settings_service.get()
    assert after["active_station"] == before["active_station"]
    assert after["stations"] == before["stations"]
    assert after["business_day_boundary"] == before["business_day_boundary"]
    assert target_station not in after["stations"]
    assert OperationLogService().recent() == logs_before
    assert logs_before[0]["action"] == prior_log["action"]
    assert inserted == fail_at
    assert attempted_actions == [
        "station_settings_saved",
        "station_switched",
        "station_directory_changed",
    ][:fail_at]


def test_switch_to_station_with_different_config_is_a_switch_not_a_config_change(station_app):
    settings_service = StationSettingsService()
    initial = settings_service.get()
    station_a = initial["active_station"]
    station_b = "设置审计切站测试站"
    stations = [*initial["stations"], station_b]

    # Provision B with its own business configuration, then restore A as active.
    settings_service.save({**initial, "stations": stations, "active_station": station_a})
    settings_service.save({
        **initial,
        "stations": stations,
        "active_station": station_b,
        "business_day_boundary": "06:00",
    })
    settings_service.save({**initial, "stations": stations, "active_station": station_a})
    assert settings_service.get()["active_station"] == station_a

    response = station_app.save_settings(
        {**initial, "stations": stations, "active_station": station_b}
    )

    assert response["settings"]["active_station"] == station_b
    logs = OperationLogService().recent()
    assert [row["action"] for row in logs] == ["station_switched"]
    assert json.loads(logs[0]["detail"]) == {
        "schema": "station-switch-audit/v1",
        "from_station": station_a,
        "to_station": station_b,
    }

    stations_response = station_app.stations()
    current = [row["station_name"] for row in stations_response["stations"] if row["active"]]
    assert current == [station_b]
