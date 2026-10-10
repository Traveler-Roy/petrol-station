from pathlib import Path

from dataclasses import asdict

import pandas as pd

from petrol_station_app.analytics import _member_identifier, build_dashboard_summary, build_operational_analytics
from petrol_station_app.parser import load_order_workbook


FIXTURES = Path(__file__).parent / "fixtures"


def test_dashboard_summary_allows_empty_store_sheet_without_paid_amount_warning():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    workbook.store = pd.DataFrame()

    summary = build_dashboard_summary(workbook)

    assert summary.store_orders == 0
    assert summary.store_amount == 0
    assert not any("便利店缺少实付金额" in warning for warning in summary.warnings)


def test_dashboard_summary_counts_store_orders_when_paid_amount_column_is_missing():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    workbook.store = workbook.store.drop(columns=["实付金额"])

    summary = build_dashboard_summary(workbook)

    assert summary.store_orders == 2
    assert summary.store_amount == 0
    assert "便利店缺少实付金额列，金额按 0 统计，未使用应付金额推断" in summary.warnings


def test_dashboard_summary_from_order_export():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    summary = build_dashboard_summary(workbook)

    assert summary.total_fuel_orders == 517
    assert summary.raw_fuel_orders == 520
    assert summary.excluded_fuel_orders == 3
    assert summary.recharge_orders == 75  # 79 条充值单剔除 4 条已取消/已退款
    assert summary.store_orders == 2
    assert summary.total_volume_liters > 0
    assert summary.gross_amount > 0
    assert summary.paid_amount > 0
    assert summary.discount_amount > 0
    assert summary.recharge_amount > 0

    oil_names = {item["name"] for item in summary.oil_breakdown}
    assert {"92#", "95#", "0#"} <= oil_names

    payment_names = {item["name"] for item in summary.payment_breakdown}
    assert {"微信", "支付宝", "个人储值卡", "抖音", "团油", "滴滴", "交行"} <= payment_names

    category_names = {item["name"] for item in summary.category_breakdown}
    assert {"油品订单", "加油卡充值", "便利店"} == category_names

    assert summary.total_volume_liters == 16115.68
    assert summary.fuel_receivable_amount == 104963.99
    assert summary.fuel_paid_amount == 104963.99
    assert summary.recharge_amount == 62380


def test_operational_analytics_returns_forecast_rfm_and_high_value_members():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = build_dashboard_summary(workbook)
    history = [
        {"business_date": "2026-06-19", "summary": {**asdict(summary), "total_volume_liters": 14000, "paid_amount": 150000}},
        {"business_date": "2026-06-20", "summary": {**asdict(summary), "total_volume_liters": 14200, "paid_amount": 152000}},
        {"business_date": "2026-06-21", "summary": {**asdict(summary), "total_volume_liters": 14400, "paid_amount": 154000}},
        {"business_date": "2026-06-22", "summary": {**asdict(summary), "total_volume_liters": 14600, "paid_amount": 156000}},
        {"business_date": "2026-06-23", "summary": {**asdict(summary), "total_volume_liters": 14800, "paid_amount": 158000}},
        {"business_date": "2026-06-24", "summary": {**asdict(summary), "total_volume_liters": 15000, "paid_amount": 160000}},
        {"business_date": "2026-06-25", "summary": asdict(summary)},
    ]

    analytics = build_operational_analytics(workbook, history, member_workbooks=[workbook])

    assert analytics["forecast"]["status"] == "ready"
    assert len(analytics["forecast"]["days"]) == 7
    assert analytics["forecast"]["days"][0]["predicted_volume_liters"] > 0
    assert analytics["rfm"]["status"] == "short_term"
    assert analytics["rfm"]["basis_days"] < 7
    assert analytics["rfm"]["analysis_mode"] == "short_term"
    assert analytics["rfm"]["member_count"] > 0
    assert analytics["rfm"]["segments"]
    assert analytics["high_value_members"]["status"] == "short_term"
    assert analytics["high_value_members"]["analysis_mode"] == "short_term"
    assert analytics["high_value_members"]["members"]
    assert {"member_id", "amount", "orders", "rfm_score", "last_order_time", "recency_days", "r_score", "f_score", "m_score"} <= set(analytics["high_value_members"]["members"][0])
    assert all(member["member_id"] not in {"0", "0.0"} for member in analytics["high_value_members"]["members"])


def test_operational_analytics_reports_insufficient_history_and_missing_members():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    workbook.fuel = workbook.fuel.drop(columns=["手机号", "客户子编号", "客户车牌号", "订单车牌号", "加油卡号"])

    analytics = build_operational_analytics(workbook, [])

    assert analytics["forecast"]["status"] == "insufficient_history"
    assert analytics["rfm"]["status"] == "missing_member_identifier"
    assert analytics["high_value_members"]["status"] == "missing_member_identifier"


def test_forecast_does_not_treat_repeated_uploads_for_one_business_day_as_history():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    repeated_uploads = [
        {"business_date": "2026-06-25", "summary": summary},
        {"business_date": "2026-06-25", "summary": summary},
        {"business_date": "2026-06-25", "summary": summary},
    ]

    analytics = build_operational_analytics(workbook, repeated_uploads, member_workbooks=[workbook])

    assert analytics["forecast"]["status"] == "insufficient_history"
    assert analytics["forecast"]["days"] == []


def test_rfm_uses_uploaded_business_days_instead_of_order_natural_dates():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    analytics = build_operational_analytics(
        workbook,
        [],
        member_workbooks=[workbook],
        member_business_days=1,
    )

    assert analytics["rfm"]["status"] == "short_term"
    assert analytics["rfm"]["basis_days"] == 1


def test_rfm_prefers_customer_identifier_over_phone_number():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    fuel = workbook.fuel.copy()
    fuel["客户子编号"] = fuel["客户子编号"].astype("object")
    fuel.loc[fuel.index[0], "客户子编号"] = "customer-001"
    fuel.loc[fuel.index[0], "手机号"] = "13800000000"

    identifiers = _member_identifier(fuel)

    assert identifiers.iloc[0] == "customer-001"


def test_forecast_includes_recent_business_day_actuals():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = build_dashboard_summary(workbook)
    history = [
        {
            "business_date": f"2026-06-{day:02d}",
            "summary": {**asdict(summary), "total_volume_liters": 1000 + day, "paid_amount": 2000 + day},
        }
        for day in range(17, 26)
    ]

    analytics = build_operational_analytics(workbook, history, member_workbooks=[workbook])

    forecast = analytics["forecast"]
    assert forecast["status"] == "ready"
    assert len(forecast["days"]) == 7
    assert [row["date"] for row in forecast["history"]] == [f"2026-06-{day:02d}" for day in range(19, 26)]
    assert forecast["history"][-1]["total_volume_liters"] == 1025
    assert forecast["history"][-1]["paid_amount"] == 2025


def test_forecast_history_is_kept_when_history_is_insufficient():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    history = [
        {"business_date": "2026-06-24", "summary": summary},
        {"business_date": "2026-06-25", "summary": summary},
    ]

    analytics = build_operational_analytics(workbook, history, member_workbooks=[workbook])

    assert analytics["forecast"]["status"] == "insufficient_history"
    assert analytics["forecast"]["days"] == []
    assert [row["date"] for row in analytics["forecast"]["history"]] == ["2026-06-24", "2026-06-25"]


def test_insufficient_forecast_message_reports_sample_count_and_pending_days():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    history = [{"business_date": "2026-06-25", "summary": summary}]

    analytics = build_operational_analytics(
        workbook, history, member_workbooks=[workbook], pending_days=4
    )

    forecast = analytics["forecast"]
    assert forecast["status"] == "insufficient_history"
    assert forecast["days"] == []
    assert "当前仅 1 个有订单数据的业务日" in forecast["message"]
    assert "样本含 4 天未确认接班数据，仅供参考" in forecast["message"]
    assert forecast["pending_days"] == 4
    assert forecast["includes_unconfirmed"] is True


def test_insufficient_forecast_without_pending_days_omits_pending_note():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    history = [{"business_date": "2026-06-25", "summary": summary}]

    analytics = build_operational_analytics(workbook, history, member_workbooks=[workbook])

    forecast = analytics["forecast"]
    assert forecast["status"] == "insufficient_history"
    assert "当前仅 1 个有订单数据的业务日" in forecast["message"]
    assert "未确认接班" not in forecast["message"]
    assert forecast["pending_days"] == 0
    assert forecast["includes_unconfirmed"] is False


def test_ready_forecast_flags_unconfirmed_sample_days():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    history = [
        {"business_date": f"2026-06-{day:02d}", "summary": summary}
        for day in range(23, 26)
    ]

    analytics = build_operational_analytics(
        workbook, history, member_workbooks=[workbook], pending_days=2
    )

    forecast = analytics["forecast"]
    assert forecast["status"] == "ready"
    assert forecast["pending_days"] == 2
    assert forecast["includes_unconfirmed"] is True
    assert "样本含 2 天未确认接班数据，仅供参考" in forecast["message"]


def test_ready_forecast_without_unconfirmed_days_marks_sample_confirmed():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = asdict(build_dashboard_summary(workbook))
    history = [
        {"business_date": f"2026-06-{day:02d}", "summary": summary}
        for day in range(23, 26)
    ]

    analytics = build_operational_analytics(workbook, history, member_workbooks=[workbook])

    forecast = analytics["forecast"]
    assert forecast["status"] == "ready"
    assert forecast["pending_days"] == 0
    assert forecast["includes_unconfirmed"] is False
    assert "未确认接班" not in forecast["message"]
