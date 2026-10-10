from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.shift import default_shift_input
from petrol_station_app.station_settings_service import DEFAULT_STATION_SETTINGS, StationSettingsService


def _save_station_settings(payload):
    normalized = StationSettingsService().save(payload)
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    return normalized


def test_default_business_day_boundary_is_0800():
    assert DEFAULT_STATION_SETTINGS["business_day_boundary"] == "08:00"


def test_station_settings_persist_and_drive_new_shift_templates():
    original = StationSettingsService().get()
    try:
        updated = _save_station_settings(
            {
                "business_day_boundary": "06:30",
                "density": {"92#": 0.73, "95#": 0.74, "0#": 0.83},
                "gun_map": [{"gun_no": 1, "oil": "92#"}, {"gun_no": 2, "oil": "95#"}],
                "tank_map": [{"tank_no": 8, "oil": "95#"}],
                "thresholds": {"tank_difference_liters": 50},
            }
        )

        assert updated["business_day_boundary"] == "06:30"
        assert StationSettingsService().get()["density"]["92#"] == 0.73
        shift = default_shift_input(updated)
        assert shift["gun_rows"] == [
            {"oil": "92#", "gun_no": 1, "start_meter": None, "end_meter": None, "returned_liters": None},
            {"oil": "95#", "gun_no": 2, "start_meter": None, "end_meter": None, "returned_liters": None},
        ]
        assert shift["tank_rows"][0]["tank_no"] == 8
        assert shift["density"]["0#"] == 0.83
        assert shift["tank_difference_threshold"] == 50
    finally:
        _save_station_settings(original)
