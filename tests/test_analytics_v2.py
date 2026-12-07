from __future__ import annotations

import pandas as pd

from petrol_station_app.analytics import build_analytics_v2, build_dashboard_summary
from petrol_station_app.models import OrderWorkbook


def workbook(
    day: str,
    fuel_rows: list[dict],
    recharge_rows: list[dict] | None = None,
    store_rows: list[dict] | None = None,
) -> OrderWorkbook:
    def fuel_row(index: int, row: dict) -> dict:
        amount = float(row.get("amount", 100))
        return {
            "订单号": row.get("order_no", f"F-{day}-{index}"),
            "支付时间": row.get("paid_at", f"{day} 10:00:00"),
            "支付方式": row.get("payment", "微信"),
            "应付金额": row.get("gross", amount),
            "实付金额": amount,
            "优惠金额": row.get("discount", 0),
            "订单状态": row.get("order_status", "已支付"),
            "消单状态": row.get("settlement_status", "已消单"),
            "油号": row.get("oil", "92#"),
            "油量(升)": row.get("volume", amount / 10),
            "客户子编号": row.get("customer_id"),
            "手机号": row.get("phone"),
            "加油卡号": row.get("card"),
            "客户车牌号": row.get("plate"),
        }

    fuel = pd.DataFrame([fuel_row(index, row) for index, row in enumerate(fuel_rows)])
    recharge = pd.DataFrame(recharge_rows or [])
    return OrderWorkbook(
        path=f"{day}.xlsx",
        fuel=fuel,
        recharge=recharge,
        store=pd.DataFrame(store_rows or []),
        sheet_names=[],
    )


def test_v2_total_paid_matches_today_dashboard_including_recharge_and_store():
    day = workbook(
        "2026-07-01",
        [{"customer_id": "A", "amount": 100, "payment": "微信"}],
        [{"客户子编号": "A", "实付金额": 50, "优惠金额": 5, "支付方式": "现金", "订单状态": "已支付"}],
        [{"实付金额": 20, "支付方式": "支付宝"}],
    )

    result = build_analytics_v2([("2026-07-01", day)], [], "2026-07-01")

    assert result["current_day_summary"]["fuel_paid_amount"] == 100
    assert result["current_day_summary"]["paid_amount"] == 175
    assert result["recent_summary"]["paid_amount"] == 175
    assert result["daily_series"][0]["paid_amount"] == 175
    today = build_dashboard_summary(day)
    assert result["current_day_summary"]["paid_amount"] == today.paid_amount
    assert result["fact_breakdowns"]["payment"] == [
        {"name": row["name"], "paid_amount": row["amount"], "orders": row["orders"]}
        for row in today.payment_breakdown
    ]


def test_v2_separates_confirmed_temporary_and_future_data_and_reports_quality():
    confirmed = [
        ("2026-07-01", workbook("2026-07-01", [{"customer_id": "A", "amount": 100}])),
        ("2026-07-03", workbook("2026-07-03", [{"customer_id": "A", "amount": 200}])),
    ]
    temporary = [("2026-07-02", workbook("2026-07-02", [{"customer_id": "TEMP", "amount": 9000}]))]

    result = build_analytics_v2(confirmed, temporary, "2026-07-03", requested_cutoff="2026-07-10")

    assert result["data_quality"]["requested_cutoff"] == "2026-07-10"
    assert result["data_quality"]["cutoff"] == "2026-07-03"
    assert result["data_quality"]["confirmed_day_count"] == 2
    assert result["data_quality"]["missing_dates"] == ["2026-07-02"]
    assert result["data_quality"]["recent_missing_dates"] == ["2026-07-02"]
    assert result["data_quality"]["recent_natural_span_days"] == 3
    assert result["data_quality"]["sample_sufficient"] is False
    assert result["recent_summary"]["fuel_paid_amount"] == 300
    assert result["temporary_observations"]["unconfirmed_day_count"] == 1
    assert result["temporary_observations"]["fuel_paid_amount"] == 9000
    assert all(customer["business_id"] != "TEMP" for customer in result["_customers"])

    with_future = build_analytics_v2(
        confirmed + [("2026-07-20", workbook("2026-07-20", [{"customer_id": "FUTURE", "amount": 99999}]))],
        temporary,
        "2026-07-03",
    )
    assert with_future["recent_summary"] == result["recent_summary"]
    assert with_future["thresholds"] == result["thresholds"]
    assert all(customer["business_id"] != "FUTURE" for customer in with_future["_customers"])


def test_v2_uses_only_clean_customer_subnumber_and_tracks_identification_coverage():
    result = build_analytics_v2([
        ("2026-07-01", workbook("2026-07-01", [
            {"customer_id": " C-1.0 ", "phone": "13800000000", "amount": 100},
            {"customer_id": None, "phone": "13800000000", "card": "CARD", "plate": "冀A1", "amount": 200},
        ])),
        ("2026-07-02", workbook("2026-07-02", [
            {"customer_id": "C-1", "phone": "13900000000", "amount": 300},
        ])),
    ], [], "2026-07-02")

    assert result["data_quality"]["identified_customer_order_count"] == 2
    assert result["data_quality"]["valid_fuel_order_count"] == 3
    assert result["data_quality"]["identified_coverage_rate"] == 2 / 3
    assert len(result["_customers"]) == 1
    assert result["_customers"][0]["business_id"] == "C-1"
    assert result["_customers"][0]["orders"] == 2


def test_v2_classification_uses_ceil_ties_and_nearest_rank_single_order_threshold():
    days: list[tuple[str, OrderWorkbook]] = []
    candidate_amounts = [1000, 900, 900, 800, 700, 600, 500, 400, 300, 200]
    for day_index in range(2):
        day = f"2026-07-{day_index + 1:02d}"
        rows = [
            {"customer_id": f"R{index}", "amount": amount / 2, "order_no": f"R{index}-{day_index}"}
            for index, amount in enumerate(candidate_amounts)
        ]
        if day_index == 1:
            rows.extend(
                {"customer_id": f"S{amount}", "amount": amount, "order_no": f"S-{amount}"}
                for amount in range(1, 21)
            )
        days.append((day, workbook(day, rows)))

    result = build_analytics_v2(days, [], "2026-07-02")
    by_id = {customer["business_id"]: customer for customer in result["_customers"]}

    assert result["thresholds"]["stable_high_value_amount"] == 900
    assert {key for key, value in by_id.items() if "stable_high_value" in value["segments"]} == {"R0", "R1", "R2"}
    assert result["thresholds"]["single_high_spend_amount"] == 19
    assert {key for key, value in by_id.items() if "single_high_spend" in value["segments"]} == {"S19", "S20"}
    assert all("single_high_spend" not in by_id[key]["segments"] for key in ("R0", "R1", "R2"))
    assert "active_repeat" in by_id["R3"]["segments"]


def test_v2_new_customer_uses_full_history_and_churn_requires_fourteen_confirmed_days():
    days = []
    for index in range(14):
        day = f"2026-07-{index + 1:02d}"
        rows = [{"customer_id": f"daily-{index}", "amount": 10}]
        if index == 0:
            rows.append({"customer_id": "OLD", "amount": 50})
            rows.append({"customer_id": "CHURN", "amount": 50})
        if index == 10:
            rows.append({"customer_id": "OLD", "amount": 50})
            rows.append({"customer_id": "NEW", "amount": 50})
        days.append((day, workbook(day, rows)))

    mature = build_analytics_v2(days, [], "2026-07-14")
    by_id = {customer["business_id"]: customer for customer in mature["_customers"]}
    assert mature["customer_segments"]["churn_attention"]["available"] is True
    assert "churn_attention" in by_id["CHURN"]["segments"]
    assert "new_customer" in by_id["NEW"]["segments"]
    assert "new_customer" not in by_id["OLD"]["segments"]
    assert mature["customer_metrics"]["recent_unique"] == 9
    assert mature["customer_metrics"]["recent_new"] == 8
    assert mature["customer_metrics"]["recent_returning"] == 1
    assert mature["customer_metrics"]["recent_repeat"] == 0
    assert mature["customer_metrics"]["historical_unique"] == 17
    assert mature["customer_metrics"]["current_day_identified"] == 1

    immature = build_analytics_v2(days[:13], [], "2026-07-13")
    assert immature["customer_segments"]["churn_attention"]["available"] is False
    assert immature["customer_segments"]["churn_attention"]["count"] == 0
    assert "至少需要 14 个有订单业务日" in immature["customer_segments"]["churn_attention"]["message"]


def test_v2_comparison_zero_baseline_is_null_and_insights_are_evidence_based():
    days = []
    for index in range(14):
        day = f"2026-06-{index + 1:02d}"
        amount = 100 if index >= 7 else 0
        days.append((day, workbook(day, [{"customer_id": f"C{index}", "amount": amount, "volume": amount / 10}])))

    result = build_analytics_v2(days, [], "2026-06-14")
    fuel_change = result["comparison"]["fuel_paid_amount"]
    assert fuel_change == {"recent": 700.0, "previous": 0.0, "absolute_change": 700.0, "relative_change": None}
    assert result["data_quality"]["recent_dates"] == [f"2026-06-{day:02d}" for day in range(8, 15)]
    assert result["data_quality"]["previous_dates"] == [f"2026-06-{day:02d}" for day in range(1, 8)]
    assert result["insights"]
    assert all("metric" in item and "recent" in item and "previous" in item for item in result["insights"])


def test_v2_recent_operations_use_seven_days_but_customers_reset_by_calendar_year():
    days = [
        ("2025-12-31", workbook("2025-12-31", [{"customer_id": "RETURNING", "amount": 1000}])),
        ("2026-01-01", workbook("2026-01-01", [{"customer_id": "RETURNING", "amount": 100}])),
    ]
    for day in range(2, 9):
        date_text = f"2026-01-{day:02d}"
        days.append((date_text, workbook(date_text, [{"customer_id": f"NEW-{day}", "amount": day * 10}])))

    result = build_analytics_v2(days, [], "2026-01-08")

    assert result["data_quality"]["recent_dates"] == [f"2026-01-{day:02d}" for day in range(2, 9)]
    assert result["recent_summary"]["fuel_paid_amount"] == sum(day * 10 for day in range(2, 9))
    assert result["customer_metrics"]["analysis_year"] == 2026
    assert result["customer_metrics"]["annual_unique"] == 8
    assert result["customer_metrics"]["annual_new"] == 7
    assert result["customer_metrics"]["annual_returning"] == 1
    returning = next(customer for customer in result["_customers"] if customer["business_id"] == "RETURNING")
    assert returning["fuel_paid_amount"] == 100
    assert returning["first_business_date"] == "2025-12-31"


def test_v2_rolling_30_and_previous_30_use_natural_day_windows_and_no_future_leak():
    days = []
    # 当期 2026-08-01 往前 30 个自然日：2026-07-03..2026-08-01
    days.extend([
        ("2026-07-03", workbook("2026-07-03", [{"customer_id": "A", "amount": 100}], [{"客户子编号": "A", "实付金额": 50, "订单状态": "已支付"}], [{"实付金额": 10, "支付方式": "现金"}])),
        ("2026-07-20", workbook("2026-07-20", [{"customer_id": "B", "amount": 200, "volume": 30}])),
        ("2026-08-01", workbook("2026-08-01", [{"customer_id": "C", "amount": 300, "volume": 40}])),
    ])
    # 前期 2026-06-03..2026-07-02
    days.extend([
        ("2026-06-03", workbook("2026-06-03", [{"customer_id": "P", "amount": 50}])),
        ("2026-07-02", workbook("2026-07-02", [{"customer_id": "P2", "amount": 150}])),
        # 跨出当期边界的日期与 cutoff 后的日期都不能进入当期。
        ("2026-07-01", workbook("2026-07-01", [{"customer_id": "PREVIOUS", "amount": 999}])),
        ("2026-08-02", workbook("2026-08-02", [{"customer_id": "FUTURE", "amount": 9999}])),
    ])

    result = build_analytics_v2(days, [], "2026-08-01")

    assert result["rolling_30_business_dates"] == ["2026-07-03", "2026-07-20", "2026-08-01"]
    assert result["rolling_30_summary"]["fuel_paid_amount"] == 600
    assert result["rolling_30_summary"]["paid_amount"] == 660
    assert result["rolling_30_summary"]["volume_liters"] == 80
    assert result["rolling_30_summary"]["fuel_order_count"] == 3
    assert result["previous_30_summary"]["fuel_paid_amount"] == 1199
    assert result["rolling_30_comparison"]["fuel_paid_amount"]["absolute_change"] == -599
    assert [row["business_date"] for row in result["daily_series_30"]] == ["2026-07-03", "2026-07-20", "2026-08-01"]


def test_v2_monthly_series_covers_twelve_months_and_marks_missing_months():
    days = [
        ("2025-09-15", workbook("2025-09-15", [{"customer_id": "A", "amount": 100}])),
        ("2026-02-01", workbook("2026-02-01", [{"customer_id": "B", "amount": 200, "volume": 20}])),
        ("2026-02-10", workbook("2026-02-10", [{"customer_id": "B", "amount": 100, "volume": 10}], [{"客户子编号": "B", "实付金额": 50, "订单状态": "已支付"}], [{"实付金额": 10, "支付方式": "现金"}])),
        ("2026-08-01", workbook("2026-08-01", [{"customer_id": "C", "amount": 300, "volume": 30}])),
    ]

    result = build_analytics_v2(days, [], "2026-08-01")
    monthly = result["monthly_series"]

    assert [row["month"] for row in monthly] == [
        "2025-09", "2025-10", "2025-11", "2025-12", "2026-01", "2026-02",
        "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08",
    ]
    by_month = {row["month"]: row for row in monthly}
    assert by_month["2025-10"] == {
        "month": "2025-10",
        "has_data": False,
        "business_day_count": 0,
        "paid_amount": None,
        "volume_liters": None,
        "fuel_order_count": None,
        "average_paid_per_business_day": None,
        "average_volume_per_business_day": None,
        "average_ticket": None,
    }
    assert by_month["2026-02"]["has_data"] is True
    assert by_month["2026-02"]["business_day_count"] == 2
    assert by_month["2026-02"]["paid_amount"] == 360
    assert by_month["2026-02"]["volume_liters"] == 30
    assert by_month["2026-02"]["fuel_order_count"] == 2
    assert by_month["2026-02"]["average_paid_per_business_day"] == 180
    assert by_month["2026-02"]["average_ticket"] == 150
    assert by_month["2026-08"]["paid_amount"] == 300
