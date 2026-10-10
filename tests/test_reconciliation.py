import pytest

from petrol_station_app.reconciliation import build_reconciliation


def test_reconciliation_keeps_customer_sales_baseline_separate_from_order_volume():
    result = build_reconciliation(
        {"total_volume_liters": 16115.68, "fuel_receivable_amount": 104963.99, "store_amount": 0},
        {"sales_daily": {"summary": {"total_volume_liters": 16116.56}}},
        None,
    )

    oil_volume = next(item for item in result if item["key"] == "oil_volume")
    assert oil_volume["system_value"] == 16115.68
    assert oil_volume["reference_value"] == 16116.56
    assert oil_volume["difference"] == -0.88
    assert oil_volume["status"] == "difference"


def test_reconciliation_uses_non_oil_manual_supplement_without_overwriting_reference():
    result = build_reconciliation(
        {"total_volume_liters": 0, "fuel_receivable_amount": 0, "store_amount": 0},
        {"payment_detail": {"summary": {"fuel_receivable_amount": 0, "non_oil_receivable_amount": 891.7}}},
        None,
        {"non_oil": {"data": {"cash_amount": 891.7}, "recorded_by": "财务A"}},
    )

    non_oil = next(item for item in result if item["key"] == "non_oil")
    assert non_oil["system_value"] == 891.7
    assert non_oil["reference_value"] == 891.7
    assert non_oil["status"] == "matched"


def test_reconciliation_compares_order_volume_with_shift_report_meter_gross():
    result = build_reconciliation(
        {"total_volume_liters": 17124.09, "fuel_receivable_amount": 0, "store_amount": 0},
        {},
        None,
        None,
        {"gun_total": {"volume": 17124.09}, "guns": [{"gun_no": 1}]},
    )

    item = next(entry for entry in result if entry["key"] == "shift_net_volume")
    assert item["label"] == "订单油量 vs 油机毛走字"
    assert item["system_value"] == 17124.09
    assert item["reference_value"] == 17124.09
    assert item["status"] == "matched"
    assert "毛口径" in item["message"]


def test_reconciliation_flags_difference_between_order_and_meter_gross():
    result = build_reconciliation(
        {"total_volume_liters": 17120.0, "fuel_receivable_amount": 0, "store_amount": 0},
        {},
        None,
        None,
        {"gun_total": {"volume": 17124.09}, "guns": [{"gun_no": 1}]},
    )

    item = next(entry for entry in result if entry["key"] == "shift_net_volume")
    assert item["difference"] == -4.09
    assert item["status"] == "difference"


@pytest.mark.parametrize(
    "delta",
    [
        pytest.param(0.99, id="0.99L"),
        pytest.param(1.00, id="1.00L"),
        pytest.param(1.01, id="1.01L"),
    ],
)
def test_current_order_vs_shift_volume_reconciliation_flags_each_one_liter_boundary(delta):
    result = build_reconciliation(
        {"total_volume_liters": 100.00, "fuel_receivable_amount": 0, "store_amount": 0},
        {},
        None,
        None,
        {"gun_total": {"volume": 100.00 + delta}, "guns": [{"gun_no": 1}]},
    )

    item = next(entry for entry in result if entry["key"] == "shift_net_volume")
    assert item["difference"] == -delta
    assert item["status"] == "difference"


def test_reconciliation_stays_pending_without_shift_report_or_confirmed_shift():
    result = build_reconciliation(
        {"total_volume_liters": 100, "fuel_receivable_amount": 0, "store_amount": 0},
        {},
        None,
    )

    item = next(entry for entry in result if entry["key"] == "shift_net_volume")
    assert item["status"] == "pending_shift"
