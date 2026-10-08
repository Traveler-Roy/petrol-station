"""Unit coverage for the public report calculation boundary."""
from pathlib import Path

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app import report_service
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.report_calculations import (
    HISTORY_PENDING, auto_price_tier_rows, classified_customer_rows, classified_price_detail_rows,
    payment_columns_from_orders, price_detail_totals,
    recharge_totals, resolved_returns, sales_history_values,
    shift_price_detail_rows, shift_volume_comparison,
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


def test_system_shift_basis_confirms_zero_return_for_all_reports():
    returns, resolved, source = resolved_returns({"system_shift_report_basis": True})
    assert (returns, resolved, source) == ({}, True, "系统班报口径，无额外回罐修订")


def test_manual_price_detail_ignores_legacy_row_cumulative_values():
    shift_input = {
        "price_detail_rows": [
            {"oil": "92#", "unit_price": 7.5, "today_volume": 10, "cumulative_tons": 100},
            {"oil": "92#", "unit_price": 7.4, "today_volume": 20, "cumulative_tons": 120},
        ],
        "sales_history": {"previous_cumulative_tons_by_oil": {"92#": 2.0}},
    }
    rows = shift_price_detail_rows(shift_input, {"92#": .75})
    assert {row["cumulative_tons"] for row in rows} == {2.0225}


def test_first_local_business_day_starts_manual_cumulative_tons_from_zero():
    shift_input = {
        "price_detail_rows": [
            {"oil": "92#", "unit_price": 7.5, "today_volume": 10},
            {"oil": "92#", "unit_price": 7.4, "today_volume": 20},
        ],
    }

    rows = shift_price_detail_rows(shift_input, {"92#": .75})

    assert {row["cumulative_tons"] for row in rows} == {.0225}


def test_first_local_business_day_starts_classified_cumulative_tons_from_zero():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["classified_sales_supplement"] = {
        "confirmed": True,
        "rows": [{"oil": "92#", "unit_price": 7.5, "net_volume": 30}],
    }

    row = classified_price_detail_rows(workbook, shift_input, {"92#": .75})[0]

    assert row["cumulative_tons"] == .0225


def test_incomplete_order_history_blocks_all_cumulative_tons_paths():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    history = {
        "history_available": True,
        "history_incomplete": True,
        "previous_cumulative_tons_by_oil": {"92#": 2.0},
    }
    manual_input = {
        "sales_history": history,
        "price_detail_rows": [{"oil": "92#", "unit_price": 7.5, "today_volume": 30}],
    }
    classified_input = default_shift_input()
    classified_input["sales_history"] = history
    classified_input["classified_sales_supplement"] = {
        "confirmed": True,
        "rows": [{"oil": "92#", "unit_price": 7.5, "net_volume": 30}],
    }
    automatic_input = {"business_date": "2026-06-25", "sales_history": history}

    assert shift_price_detail_rows(manual_input, {"92#": .75})[0]["cumulative_tons"] == HISTORY_PENDING
    assert classified_price_detail_rows(workbook, classified_input, {"92#": .75})[0]["cumulative_tons"] == HISTORY_PENDING
    assert all(
        row["cumulative_tons"] == HISTORY_PENDING
        for row in auto_price_tier_rows(workbook, automatic_input, {"92#": .75, "95#": .75, "0#": .84})
    )
    assert sales_history_values(
        {"sales_history": history}, "92#", 30, .0225
    )[2] == HISTORY_PENDING


def test_price_detail_totals_never_silently_choose_conflicting_cumulative_value():
    rows = [
        {"oil": "92#", "today_volume": 10, "tons": .0075, "previous_volume": 0, "change": 10, "cumulative_tons": 100},
        {"oil": "92#", "today_volume": 20, "tons": .015, "previous_volume": 0, "change": 20, "cumulative_tons": 120},
    ]
    assert price_detail_totals(rows, {"92#": 2})["cumulative_tons"] == HISTORY_PENDING


def test_manual_quick_missing_cumulative_stays_missing_in_aggregate():
    rows = shift_price_detail_rows({'price_detail_rows':[
        {'oil':'92#','today_volume':800.35,'cumulative_tons':None},
        {'oil':'95#','today_volume':100,'cumulative_tons':''},
    ]}, {'92#':.75,'95#':.75})
    assert all(row['cumulative_tons'] is None for row in rows)
    assert price_detail_totals(rows, {})['cumulative_tons'] == HISTORY_PENDING


def test_public_history_calculation_keeps_missing_history_explicit():
    assert sales_history_values({}, "92#", 120, 0.09) == (HISTORY_PENDING, HISTORY_PENDING, HISTORY_PENDING)
    assert sales_history_values(
        {"sales_history": {"history_available": False, "history_incomplete": False}},
        "92#", 120, 0.09,
    ) == (HISTORY_PENDING, HISTORY_PENDING, 0.09)
    history = {"previous_by_oil": {"92#": 100}, "previous_cumulative_tons_by_oil": {"92#": 1.2}}
    assert sales_history_values({"sales_history": history}, "92#", 120, 0.09) == (100, 20.0, 1.29)


def test_classified_customer_rows_prefer_manual_walk_volume_and_keep_legacy_net_rows():
    shift_input = default_shift_input()
    # 客户实际表按“总走字+回罐”录入；旧记录只有净销量时按 回罐+净销量 反推总走字。
    shift_input["classified_sales_supplement"] = {"rows": [
        {"oil": "92#", "unit_price": 6.03, "walk_volume": 1507.88, "returned": 707.53, "cash": 800.35},
        {"oil": "95#", "unit_price": 6.57, "net_volume": 785.56, "returned": 300.0, "cash": 785.56},
    ]}

    rows, totals, confirmed = classified_customer_rows(shift_input, meter_volume=2600.0)

    assert confirmed is True
    assert rows[0]["walk_volume"] == 1507.88
    assert rows[0]["net_volume"] == 800.35
    assert rows[0]["channel_volume_delta"] == 0.0
    assert rows[1]["net_volume"] == 785.56
    assert rows[1]["walk_volume"] == 1085.56
    assert totals["net_volume"] == 1585.91
    assert totals["returned"] == 1007.53
    assert totals["walk_volume"] == 2593.44
    assert totals["meter_delta"] == round(2600.0 - 1585.91 - 1007.53, 2)


def test_classified_customer_rows_treat_saved_walk_volume_as_authoritative():
    # 新格式同时存 walk/net 时以总走字为准（净销量=总走字-回罐），旧数据两者一致不受影响。
    shift_input = default_shift_input()
    shift_input["classified_sales_supplement"] = {"rows": [
        {"oil": "92#", "unit_price": 6.03, "walk_volume": 1507.88, "net_volume": 800.35, "returned": 707.53, "cash": 800.35},
    ]}

    rows, totals, _ = classified_customer_rows(shift_input)

    assert rows[0]["net_volume"] == 800.35
    assert rows[0]["walk_volume"] == 1507.88
    assert totals["net_volume"] == 800.35


def test_classified_customer_rows_degrade_unrecoverable_records_without_fabricating_zero():
    # 总走字与净销量同时缺失的行无法恢复口径：任一行异常则整份记录降级——
    # 返回空行、不伪造零净销量、未确认，调用方回退订单推导预填。
    shift_input = default_shift_input()
    shift_input["classified_sales_supplement"] = {"rows": [
        {"oil": "92#", "unit_price": 6.03, "returned": 100.0},
    ]}

    rows, totals, confirmed = classified_customer_rows(shift_input)

    assert rows == []
    assert totals["net_volume"] == 0.0
    assert totals["walk_volume"] == 0.0
    assert confirmed is False

    shift_input["classified_sales_supplement"]["rows"].append(
        {"oil": "95#", "unit_price": 6.57, "walk_volume": 500.0, "returned": 20.0, "cash": 480.0}
    )
    rows, totals, confirmed = classified_customer_rows(shift_input)

    assert rows == []  # 混合异常记录不部分采用人工行
    assert totals["net_volume"] == 0.0
    assert confirmed is False


def test_classified_customer_rows_degrade_negative_net_volume_records():
    # 读取端执行与保存接口相同的规则：回罐大于总走字（净销量为负）不可恢复。
    shift_input = default_shift_input()
    shift_input["classified_sales_supplement"] = {"rows": [
        {"oil": "92#", "unit_price": 6.03, "walk_volume": 100.0, "returned": 150.0},
        {"oil": "95#", "unit_price": 6.57, "walk_volume": 500.0, "returned": 20.0, "cash": 480.0},
    ]}

    rows, totals, confirmed = classified_customer_rows(shift_input)

    assert rows == []
    assert confirmed is False
