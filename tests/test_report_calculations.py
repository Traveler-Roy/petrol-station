"""Unit coverage for the public report calculation boundary."""
from pathlib import Path

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app import report_service
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.report_calculations import (
    HISTORY_PENDING, classified_customer_rows, payment_columns_from_orders,
    recharge_totals, resolved_returns, sales_history_values,
    shift_volume_comparison,
)
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report
from dataclasses import asdict


FIXTURES = Path(__file__).parent / "fixtures"


def test_report_business_date_uses_configured_business_day_boundary(monkeypatch):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    fuel = workbook.fuel.copy()
    fuel.loc[fuel.index[0], "支付时间"] = "2026-06-25 07:59:00"
    workbook.fuel = fuel
    monkeypatch.setattr(StationSettingsService, "get", lambda self: {"business_day_boundary": "08:00"})
    assert report_service.report_business_date(workbook) == "2026-06-24"
    fuel.loc[fuel.index[0], "支付时间"] = "2026-06-25 08:00:00"
    assert report_service.report_business_date(workbook) == "2026-06-25"


def test_manual_price_detail_assembly_keeps_price_tier_history(monkeypatch):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    calls = []
    monkeypatch.setattr(BusinessDayQueryService, "fuel_price_tier_history", lambda self, station: calls.append(station) or [])
    report_service.assemble_report_input(
        "2026-06-25", "性能回归站", "preview", workbook, None, None,
        {"price_detail": {"data": {"rows": [{"oil": "92#", "unit_price": 8, "today_volume": 1}]}}}, [],
    )
    assert calls == ["性能回归站"]


def test_confirmed_classification_keeps_history_for_previous_and_cumulative(monkeypatch):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    history = [{"business_date": "2026-06-24", "oil": "92#", "tier_price": 8.07, "volume": 100,
                "order_status": "已支付", "cancel_status": "已消单"}]
    monkeypatch.setattr(BusinessDayQueryService, "fuel_price_tier_history", lambda self, station: history)
    data = report_service.assemble_report_input(
        "2026-06-25", "分类历史站", "preview", workbook, None, None,
        {"classified_sales": {"data": {"confirmed": True, "rows": [
            {"oil": "92#", "unit_price": 8.07, "net_volume": 10, "cash": 10}
        ]}}}, [],
    )
    from petrol_station_app.report_calculations import classified_price_detail_rows
    row = classified_price_detail_rows(workbook, data, data["density"])[0]
    assert row["previous_volume"] == 100
    assert row["cumulative_tons"] != HISTORY_PENDING


def test_public_payment_and_recharge_calculations_use_effective_orders():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    columns = payment_columns_from_orders(workbook)

    assert round(sum(columns["油品销售"].values()), 2) == build_dashboard_summary(workbook).fuel_paid_amount
    recharge = recharge_totals(workbook)
    assert recharge["credited"] == round(recharge["principal"] + recharge["rebate"], 2)


def test_public_return_and_volume_comparison_prioritize_confirmed_classification():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    shift_input["classified_sales_supplement"] = {"rows": [{"oil": "92#", "unit_price": 8.07, "net_volume": 100, "returned": 3, "cash": 100}]}
    shift_input["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 1}]}

    rows, _, confirmed = classified_customer_rows(shift_input)
    returns, resolved, source = resolved_returns(shift_input)
    comparison = shift_volume_comparison(shift_input, shift_input["shift_report"], build_dashboard_summary(workbook))

    assert confirmed and rows[0]["walk_volume"] == 103
    assert (returns, resolved, source) == ({"92#": 3.0}, True, "已确认分类收款明细")
    assert comparison[-1][2] == 3.0


def test_public_history_calculation_keeps_missing_history_explicit():
    assert sales_history_values({}, "92#", 120, 0.09) == (HISTORY_PENDING, HISTORY_PENDING, HISTORY_PENDING)
    history = {"previous_by_oil": {"92#": 100}, "previous_cumulative_tons_by_oil": {"92#": 1.2}}
    assert sales_history_values({"sales_history": history}, "92#", 120, 0.09) == (100, 20.0, 1.29)
