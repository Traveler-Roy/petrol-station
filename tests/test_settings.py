from petrol_station_app.shift import default_shift_input
from petrol_station_app.storage import DEFAULT_STATION_SETTINGS, save_station_settings, station_settings


def test_default_business_day_boundary_is_0800():
    assert DEFAULT_STATION_SETTINGS["business_day_boundary"] == "08:00"


def test_station_settings_persist_and_drive_new_shift_templates():
    original = station_settings()
    try:
        updated = save_station_settings(
            {
                "business_day_boundary": "06:30",
                "density": {"92#": 0.73, "95#": 0.74, "0#": 0.83},
                "gun_map": [{"gun_no": 1, "oil": "92#"}, {"gun_no": 2, "oil": "95#"}],
                "tank_map": [{"tank_no": 8, "oil": "95#"}],
                "thresholds": {"tank_difference_liters": 50},
            }
        )

        assert updated["business_day_boundary"] == "06:30"
        assert station_settings()["density"]["92#"] == 0.73
        shift = default_shift_input(updated)
        assert shift["gun_rows"] == [
            {"oil": "92#", "gun_no": 1, "start_meter": None, "end_meter": None, "returned_liters": None},
            {"oil": "95#", "gun_no": 2, "start_meter": None, "end_meter": None, "returned_liters": None},
        ]
        assert shift["tank_rows"][0]["tank_no"] == 8
        assert shift["density"]["0#"] == 0.83
        assert shift["tank_difference_threshold"] == 50
    finally:
        save_station_settings(original)
