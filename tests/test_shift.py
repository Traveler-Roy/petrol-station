from petrol_station_app.analytics import normalize_oil_name
from petrol_station_app.shift import calculate_gun_rows, calculate_tank_rows, default_shift_input


def test_normalize_oil_name_keeps_minus_ten_separate_from_zero():
    assert normalize_oil_name("-10#") == "-10#"
    assert normalize_oil_name("0#柴油") == "0#"


def test_default_shift_input_covers_sample_guns():
    data = default_shift_input()

    gun_numbers = {row["gun_no"] for row in data["gun_rows"]}
    assert set(range(1, 23)) <= gun_numbers
    assert data["tank_rows"][0]["oil"] == "0#"
    assert "opening_total_height" in data["tank_rows"][0]
    assert "closing_total_height" in data["tank_rows"][0]


def test_calculates_gun_walk_and_warns_for_negative_values():
    rows, warnings = calculate_gun_rows(
        [
            {"oil": "92#", "gun_no": 1, "start_meter": 100.12, "end_meter": 130.34, "returned_liters": 2},
            {"oil": "95#", "gun_no": 2, "start_meter": 200, "end_meter": 190, "returned_liters": 0},
        ]
    )

    assert rows[0]["walk_liters"] == 30.22
    assert rows[0]["sold_liters"] == 28.22
    assert rows[1]["walk_liters"] == -10
    assert any("2号油枪" in warning for warning in warnings)


def test_gun_missing_meter_or_return_stays_pending_instead_of_using_zero():
    rows, warnings = calculate_gun_rows(
        [
            {"oil": "92#", "gun_no": 1, "start_meter": None, "end_meter": 100, "returned_liters": None},
            {"oil": "95#", "gun_no": 2, "start_meter": 100, "end_meter": 120, "returned_liters": None},
        ]
    )

    assert rows[0]["walk_liters"] is None
    assert rows[0]["sold_liters"] is None
    assert rows[0]["pending"] is True
    assert rows[1]["walk_liters"] == 20
    assert rows[1]["sold_liters"] is None
    assert rows[1]["sold_pending"] is True
    assert warnings == []


def test_calculates_tank_inventory_difference():
    rows, warnings = calculate_tank_rows(
        [
            {
                "tank_no": 1,
                "oil": "92#",
                "opening_liters": 1000,
                "incoming_liters": 500,
                "transfer_liters": 0,
                "closing_liters": 1200,
            }
        ],
        {"92#": 250},
    )

    assert rows[0]["expected_closing_liters"] == 1250
    assert rows[0]["difference_liters"] == 50
    assert warnings == []


def test_negative_system_tank_inventory_is_preserved_and_warned():
    rows, warnings = calculate_tank_rows(
        [{
            "tank_no": 1, "oil": "92#", "opening_liters": -5000,
            "incoming_liters": 0, "transfer_liters": 0, "closing_liters": -5100,
        }],
        {"92#": 100},
    )

    assert rows[0]["closing_liters"] == -5100
    assert rows[0]["difference_liters"] == 0
    assert warnings == ["1号罐库存为负，请核对油罐库存初始化或液位仪数据。"]


def test_calculates_diesel_tank_against_zero_number_oil_sales():
    rows, warnings = calculate_tank_rows(
        [
            {
                "tank_no": 1,
                "oil": "柴油",
                "opening_liters": 1000,
                "incoming_liters": 0,
                "transfer_liters": 0,
                "closing_liters": 800,
            }
        ],
        {"0#": 200},
    )

    assert rows[0]["expected_closing_liters"] == 800
    assert rows[0]["difference_liters"] == 0
    assert warnings == []


def test_same_oil_tanks_deduct_station_sales_only_once():
    rows, warnings = calculate_tank_rows(
        [
            {"tank_no": 1, "oil": "92#", "opening_liters": 1000, "incoming_liters": 0, "transfer_liters": 0, "closing_liters": 900},
            {"tank_no": 2, "oil": "92#", "opening_liters": 2000, "incoming_liters": 500, "transfer_liters": 0, "closing_liters": 2200},
        ],
        {"92#": 400},
    )

    assert rows[0]["difference_liters"] is None
    assert rows[1]["difference_liters"] is None
    assert rows[2]["aggregate"] is True
    assert rows[2]["tank_no"] == "品种合计"
    assert rows[2]["expected_closing_liters"] == 3100
    assert rows[2]["closing_liters"] == 3100
    assert rows[2]["difference_liters"] == 0
    assert warnings == []


def test_tank_without_site_readings_stays_pending_instead_of_using_zero():
    rows, warnings = calculate_tank_rows(
        [{"tank_no": 1, "oil": "92#", "opening_liters": None, "closing_liters": None}],
        {"92#": 250},
    )

    assert rows[0]["difference_liters"] is None
    assert rows[0]["pending"] is True
    assert warnings == []


def test_tank_missing_incoming_or_transfer_stays_pending_instead_of_using_zero():
    rows, warnings = calculate_tank_rows(
        [{
            "tank_no": 1,
            "oil": "92#",
            "opening_liters": 100,
            "incoming_liters": None,
            "transfer_liters": None,
            "closing_liters": 90,
        }],
        {"92#": 10},
    )

    assert rows[0]["expected_closing_liters"] is None
    assert rows[0]["difference_liters"] is None
    assert rows[0]["pending"] is True
    assert warnings == []
