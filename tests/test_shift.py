from petrol_station_app.shift import calculate_gun_rows, calculate_tank_rows, default_shift_input


def test_default_shift_input_covers_sample_guns():
    data = default_shift_input()

    gun_numbers = {row["gun_no"] for row in data["gun_rows"]}
    assert set(range(1, 23)) <= gun_numbers
    assert data["tank_rows"][0]["oil"] == "柴油"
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


def test_tank_without_site_readings_stays_pending_instead_of_using_zero():
    rows, warnings = calculate_tank_rows(
        [{"tank_no": 1, "oil": "92#", "opening_liters": None, "closing_liters": None}],
        {"92#": 250},
    )

    assert rows[0]["difference_liters"] is None
    assert rows[0]["pending"] is True
    assert warnings == []
