from __future__ import annotations

from datetime import date, timedelta
import math
import re
from typing import Any

import pandas as pd

from .store_orders import store_order_frame
from .models import DashboardSummary, OrderWorkbook
from .order_status import effective_fuel_frame, recharge_status_warning


def _number(series: pd.Series) -> pd.Series:
    return pd.to_numeric(series, errors="coerce").fillna(0)


def _round(value: float) -> float:
    return round(float(value), 2)


def _num(value: Any) -> float:
    try:
        if value in ("", None):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def normalize_oil_name(value: Any) -> str:
    text = str(value)
    if "92#" in text:
        return "92#"
    if "95#" in text:
        return "95#"
    if "-10#" in text:
        return "-10#"
    if "0#" in text or "柴油" in text:
        return "0#"
    return text.strip() or "未知油品"


def normalize_payment_name(value: Any) -> str:
    text = str(value)
    if "微信" in text:
        return "微信"
    if "支付宝" in text:
        return "支付宝"
    if "个人储值卡" in text:
        return "个人储值卡"
    if "车队储值卡" in text:
        return "车队储值卡"
    if "现金" in text:
        return "现金"
    if "抖音" in text:
        return "抖音"
    if "团油" in text:
        return "团油"
    if "滴滴" in text:
        return "滴滴"
    if "交行" in text:
        return "交行"
    if text.strip() in {"", "-"}:
        return "未标记"
    return text.strip()


def _records_from_group(frame: pd.DataFrame, name_column: str, amount_column: str, volume_column: str | None = None) -> list[dict[str, Any]]:
    if frame.empty:
        return []
    records: list[dict[str, Any]] = []
    for name, group in frame.groupby(name_column, dropna=False):
        record: dict[str, Any] = {
            "name": str(name),
            "orders": int(len(group)),
            "amount": _round(_number(group[amount_column]).sum()),
        }
        if volume_column:
            record["volume"] = _round(_number(group[volume_column]).sum())
        records.append(record)
    return sorted(records, key=lambda item: item.get("amount", 0), reverse=True)


def _payment_rows(frame: pd.DataFrame, label: str, warnings: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame({"payment": pd.Series(dtype=str), "实付金额": pd.Series(dtype=float)})

    payment = frame["__payment"] if "__payment" in frame else pd.Series("未标记", index=frame.index, dtype=str)
    if "实付金额" in frame:
        amount = frame["实付金额"]
    else:
        amount = pd.Series(0, index=frame.index, dtype=float)
        warnings.append(f"{label}缺少实付金额列，金额按 0 统计，未使用应付金额推断")
    return pd.DataFrame({"payment": payment, "实付金额": amount})


def effective_recharge(frame: pd.DataFrame) -> pd.DataFrame:
    """成功充值订单仅统计已支付；实际退款另列资金事件。"""
    return effective_fuel_frame(frame)


def build_dashboard_summary(order_workbook: OrderWorkbook) -> DashboardSummary:
    raw_fuel = order_workbook.fuel.copy()
    # 按订单状态独立过滤，只统计已支付。
    fuel = effective_fuel_frame(raw_fuel)
    recharge = effective_recharge(order_workbook.recharge)
    store = store_order_frame(order_workbook.store)
    warnings: list[str] = []

    status_warning = recharge_status_warning(order_workbook.recharge)
    if status_warning:
        warnings.append(status_warning)
    if fuel.empty:
        warnings.append("油品订单为空，请确认订单明细是否导出完整。")
    excluded_fuel_orders = len(raw_fuel) - len(fuel)
    if excluded_fuel_orders:
        warnings.append(f"已排除 {excluded_fuel_orders} 条非已支付状态油品订单。")

    fuel["__oil"] = fuel["油号"].map(normalize_oil_name) if "油号" in fuel else "未知油品"
    fuel["__payment"] = fuel["支付方式"].map(normalize_payment_name) if "支付方式" in fuel else "未标记"
    recharge["__payment"] = recharge["支付方式"].map(normalize_payment_name) if "支付方式" in recharge else "未标记"
    store["__payment"] = store["支付方式"].map(normalize_payment_name) if "支付方式" in store else "未标记"

    fuel_paid = _number(fuel.get("实付金额", pd.Series(dtype=float)))
    # The accountant report uses paid transaction value as receivable for fuel sales.
    # The source "应付金额" is nominal before discounts and includes canceled rows.
    fuel_gross = fuel_paid.copy()
    fuel_discount = _number(fuel.get("优惠金额", pd.Series(dtype=float)))
    recharge_paid = _number(recharge.get("实付金额", pd.Series(dtype=float)))
    recharge_rebate = _number(recharge.get("优惠金额", pd.Series(dtype=float)))
    store_paid = _number(store.get("实付金额", pd.Series(dtype=float)))

    if (fuel_paid < 0).any() or (fuel_gross < 0).any():
        warnings.append("发现负数金额，请检查退款或异常订单。")
    if _round(fuel_paid.sum()) <= 0:
        warnings.append("油品实付金额为 0，请检查订单状态和支付字段。")

    oil_breakdown = _records_from_group(fuel, "__oil", "实付金额", "油量(升)")
    payment_frame = pd.concat(
        [
            _payment_rows(fuel, "油品订单", warnings),
            _payment_rows(recharge, "加油卡充值", warnings),
            _payment_rows(store, "便利店", warnings),
        ],
        ignore_index=True,
    )
    payment_breakdown = _records_from_group(payment_frame, "payment", "实付金额")
    recharge_amount = _round(recharge_paid.sum() + recharge_rebate.sum())

    return DashboardSummary(
        raw_fuel_orders=int(len(raw_fuel)),
        total_fuel_orders=int(len(fuel)),
        excluded_fuel_orders=int(excluded_fuel_orders),
        recharge_orders=int(len(recharge)),
        store_orders=int(len(store)),
        total_volume_liters=_round(_number(fuel.get("油量(升)", pd.Series(dtype=float))).sum()),
        gross_amount=_round(fuel_gross.sum()),
        paid_amount=_round(fuel_paid.sum() + recharge_amount + store_paid.sum()),
        fuel_receivable_amount=_round(fuel_gross.sum()),
        fuel_paid_amount=_round(fuel_paid.sum()),
        discount_amount=_round(fuel_discount.sum()),
        recharge_amount=recharge_amount,
        store_amount=_round(store_paid.sum()),
        oil_breakdown=oil_breakdown,
        payment_breakdown=payment_breakdown,
        category_breakdown=[
            {"name": "油品订单", "orders": int(len(fuel)), "amount": _round(fuel_paid.sum())},
            {"name": "加油卡充值", "orders": int(len(recharge)), "amount": recharge_amount},
            {"name": "便利店", "orders": int(len(store)), "amount": _round(store_paid.sum())},
        ],
        warnings=warnings,
    )


def _safe_date(value: Any) -> pd.Timestamp | None:
    parsed = pd.to_datetime(value, errors="coerce")
    if pd.isna(parsed):
        return None
    return parsed


def _member_identifier(frame: pd.DataFrame) -> pd.Series | None:
    # Customer number/card is more stable across business days than a phone
    # number. Phone and vehicle fields are only fallbacks for older exports.
    candidates = ["客户子编号", "加油卡号", "手机号", "客户车牌号", "订单车牌号"]
    existing = [column for column in candidates if column in frame.columns]
    if not existing:
        return None

    def clean(series: pd.Series) -> pd.Series:
        text = series.astype(str).str.strip()
        text = text.str.replace(r"\.0$", "", regex=True)
        return text.mask(text.isin(["", "-", "nan", "None", "0", "0.0"]))

    identifier = clean(frame[existing[0]])
    for column in existing[1:]:
        fallback = clean(frame[column])
        identifier = identifier.where(identifier.notna(), fallback)
    return identifier


def _history_forecast(history: list[dict[str, Any]], pending_days: int = 0) -> dict[str, Any]:
    # 样本口径：所有有订单数据的业务日（含未确认接班）都计入移动平均，
    # 未确认天数只通过 pending_days/includes_unconfirmed 做提示，不做排除。
    usable = [
        row
        for row in history
        if row.get("business_date") and isinstance(row.get("summary"), dict)
    ]
    # Re-uploading the same order export is common. Forecasting must count each
    # business day once, otherwise duplicate uploads masquerade as history.
    latest_by_date = {str(row["business_date"]): row for row in usable}
    usable = sorted(latest_by_date.values(), key=lambda row: str(row["business_date"]))
    history_days = [
        {
            "date": str(row["business_date"]),
            "total_volume_liters": _round(_num(row["summary"].get("total_volume_liters"))),
            "paid_amount": _round(_num(row["summary"].get("paid_amount"))),
        }
        for row in usable[-7:]
    ]
    if len(usable) < 3:
        message = f"当前仅 {len(usable)} 个有订单数据的业务日，至少需要 3 个才能生成移动平均预测。"
        if pending_days > 0:
            message += f"样本含 {pending_days} 天未确认接班数据，仅供参考。"
        return {
            "status": "insufficient_history",
            "message": message,
            "days": [],
            "history": history_days,
            "pending_days": pending_days,
            "includes_unconfirmed": pending_days > 0,
        }

    window = usable[-7:]
    avg_volume = _round(sum(_num(row["summary"].get("total_volume_liters")) for row in window) / len(window))
    avg_amount = _round(sum(_num(row["summary"].get("paid_amount")) for row in window) / len(window))
    last_date = _safe_date(usable[-1]["business_date"]) or pd.Timestamp.today()
    days = []
    for offset in range(1, 8):
        forecast_date = (last_date + timedelta(days=offset)).date().isoformat()
        days.append(
            {
                "date": forecast_date,
                "predicted_volume_liters": avg_volume,
                "predicted_paid_amount": avg_amount,
                "basis_days": len(window),
            }
        )
    message = f"基于最近 {len(window)} 个业务日移动平均。"
    if pending_days > 0:
        message += f"样本含 {pending_days} 天未确认接班数据，仅供参考。"
    return {
        "status": "ready",
        "message": message,
        "days": days,
        "history": history_days,
        "pending_days": pending_days,
        "includes_unconfirmed": pending_days > 0,
    }


def _rfm_source_frame(order_workbooks: list[OrderWorkbook]) -> pd.DataFrame:
    frames: list[pd.DataFrame] = []
    for workbook in order_workbooks:
        fuel = workbook.fuel.copy()
        if fuel.empty:
            continue
        frames.append(fuel)
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def _rfm_analysis(
    order_workbooks: list[OrderWorkbook],
    business_day_count: int | None = None,
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    fuel = _rfm_source_frame(order_workbooks)
    fuel = effective_fuel_frame(fuel)
    if fuel.empty:
        empty = {"status": "no_orders", "message": "本地历史中没有有效油品订单。", "member_count": 0, "basis_days": 0, "segments": []}
        return empty, []

    identifier = _member_identifier(fuel)
    if identifier is None or identifier.dropna().empty:
        missing = {
            "status": "missing_member_identifier",
            "message": "订单明细缺少手机号、客户编号、车牌或加油卡号，无法做会员 RFM。",
            "member_count": 0,
            "basis_days": 0,
            "segments": [],
        }
        return missing, []

    fuel = fuel.assign(__member_id=identifier)
    fuel = fuel.dropna(subset=["__member_id"]).copy()
    if fuel.empty:
        missing = {
            "status": "missing_member_identifier",
            "message": "订单明细会员标识为空，无法做会员 RFM。",
            "member_count": 0,
            "basis_days": 0,
            "segments": [],
        }
        return missing, []

    fuel["__paid"] = _number(fuel.get("实付金额", pd.Series(dtype=float)))
    fuel["__paid_time"] = pd.to_datetime(fuel.get("支付时间", pd.Series(dtype=str)), errors="coerce")
    anchor = fuel["__paid_time"].max()
    if pd.isna(anchor):
        anchor = pd.Timestamp.today()

    grouped = fuel.groupby("__member_id", dropna=False).agg(
        last_time=("__paid_time", "max"),
        orders=("订单号", "count"),
        amount=("__paid", "sum"),
    )
    if "油量(升)" in fuel.columns:
        grouped["volume_liters"] = fuel.groupby("__member_id")["油量(升)"].apply(lambda series: _number(series).sum())
    else:
        grouped["volume_liters"] = 0
    grouped["recency_days"] = (anchor - grouped["last_time"]).dt.days.fillna(9999)
    basis_days = int(business_day_count or fuel["__paid_time"].dt.date.nunique(dropna=True) or 1)
    is_short_term = basis_days < 7

    def score_high(series: pd.Series) -> pd.Series:
        if series.nunique(dropna=True) <= 1:
            return pd.Series([3] * len(series), index=series.index)
        return pd.qcut(series.rank(method="first"), 5, labels=False).astype(int) + 1

    def score_low(series: pd.Series) -> pd.Series:
        return 6 - score_high(series)

    grouped["r_score"] = score_low(grouped["recency_days"])
    grouped["f_score"] = score_high(grouped["orders"])
    grouped["m_score"] = score_high(grouped["amount"])
    grouped["rfm_score"] = grouped[["r_score", "f_score", "m_score"]].sum(axis=1)

    def segment(row) -> str:
        if is_short_term:
            if row["m_score"] >= 4 and row["f_score"] >= 4:
                return "\u5355\u65e5\u9ad8\u4ef7\u503c\u5ba2\u6237"
            if row["f_score"] >= 4:
                return "\u5355\u65e5\u9ad8\u9891\u5ba2\u6237"
            if row["m_score"] >= 4:
                return "\u5355\u65e5\u9ad8\u6d88\u8d39\u5ba2\u6237"
            return "\u5355\u65e5\u666e\u901a\u5ba2\u6237"
        if row["rfm_score"] >= 13:
            return "高价值会员"
        if row["r_score"] <= 2 and row["m_score"] >= 4:
            return "近期流失风险"
        if row["f_score"] >= 4:
            return "高频会员"
        return "普通会员"

    grouped["segment"] = grouped.apply(segment, axis=1)
    segments = [
        {"name": name, "count": int(len(group)), "amount": _round(group["amount"].sum())}
        for name, group in grouped.groupby("segment")
    ]
    members = [
        {
            "member_id": str(index),
            "last_order_time": "" if pd.isna(row["last_time"]) else str(row["last_time"]),
            "recency_days": int(row["recency_days"]),
            "orders": int(row["orders"]),
            "amount": _round(row["amount"]),
            "volume_liters": _round(row["volume_liters"]),
            "r_score": int(row["r_score"]),
            "f_score": int(row["f_score"]),
            "m_score": int(row["m_score"]),
            "rfm_score": int(row["rfm_score"]),
            "segment": str(row["segment"]),
        }
        for index, row in grouped.sort_values(["rfm_score", "amount"], ascending=False).iterrows()
    ]
    return {
        "status": "short_term" if is_short_term else "ready",
        "analysis_mode": "short_term" if is_short_term else "rfm",
        "message": (
            f"\u6837\u672c\u53ea\u6709 {basis_days} \u4e2a\u4e1a\u52a1\u65e5\uff0c\u6682\u4f5c\u77ed\u671f\u5ba2\u6237\u699c\uff0c\u4e0d\u4f5c\u957f\u671f RFM \u5224\u65ad\u3002"
            if is_short_term
            else f"\u57fa\u4e8e\u672c\u5730 {basis_days} \u4e2a\u4e1a\u52a1\u65e5\uff0c\u5df2\u8bc6\u522b {len(members)} \u4e2a\u4f1a\u5458/\u5ba2\u6237\u6807\u8bc6\u3002"
        ),
        "member_count": len(members),
        "basis_days": basis_days,
        "segments": sorted(segments, key=lambda item: item["amount"], reverse=True),
    }, members


def build_operational_analytics(
    order_workbook: OrderWorkbook,
    history: list[dict[str, Any]] | None = None,
    member_workbooks: list[OrderWorkbook] | None = None,
    member_business_days: int | None = None,
    pending_days: int = 0,
) -> dict[str, Any]:
    forecast = _history_forecast(history or [], pending_days=pending_days)
    rfm_workbooks = member_workbooks if member_workbooks else [order_workbook]
    rfm, members = _rfm_analysis(rfm_workbooks, business_day_count=member_business_days)
    if rfm["status"] not in {"ready", "short_term"}:
        high_value = {
            "status": rfm["status"],
            "message": rfm["message"],
            "members": [],
        }
    else:
        top_members = [member for member in members if member["segment"] == "高价值会员"][:10] or members[:10]
        high_value = {
            "status": "short_term" if rfm.get("analysis_mode") == "short_term" else "ready",
            "analysis_mode": rfm.get("analysis_mode", "rfm"),
            "message": (
                "\u6837\u672c\u4e0d\u8db3 7 \u5929\uff0c\u6309\u5f53\u524d\u6570\u636e\u7684\u6d88\u8d39\u91d1\u989d\u548c\u9891\u6b21\u5c55\u793a\u77ed\u671f\u5ba2\u6237\u699c\u3002"
                if rfm.get("analysis_mode") == "short_term"
                else "\u6309 RFM \u5206\u6570\u548c\u6d88\u8d39\u91d1\u989d\u6392\u5e8f\uff0c\u4f18\u5148\u63d0\u9192\u7ad9\u957f\u5173\u6ce8\u3002"
            ),
            "members": top_members,
        }
    return {"forecast": forecast, "rfm": rfm, "high_value_members": high_value}


# ---------------------------------------------------------------------------
# Analytics V2：正式指标只用有订单业务日，未确认数据仅作独立观察。

_V2_WINDOW = 7
_V2_MIN_SAMPLE_DAYS = 14
_V2_STABLE_RATIO = 0.2
_V2_SINGLE_RATIO = 0.95
_V2_SEGMENT_NAMES = [
    "stable_high_value",
    "single_high_spend",
    "active_repeat",
    "new_customer",
    "churn_attention",
]
_V2_INSIGHT_METRICS = [
    ("paid_amount", "总实收金额", "元"),
    ("fuel_order_count", "油品订单量", "单"),
    ("volume_liters", "加油量", "升"),
    ("average_ticket", "客单价", "元"),
    ("discount_amount", "优惠金额", "元"),
    ("recharge_amount", "充值金额", "元"),
]


def _v2_num(value: Any) -> float:
    try:
        if value is None or pd.isna(value):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _v2_clean_token(value: Any) -> str | None:
    """清洗标识类字段：去空白、去 Excel 数值尾巴，空/占位值视为缺失。"""
    if value is None:
        return None
    try:
        if pd.isna(value):
            return None
    except (TypeError, ValueError):
        pass
    text = re.sub(r"\.0$", "", str(value).strip())
    if text in {"", "-", "nan", "NaN", "None", "0", "0.0"}:
        return None
    return text


def _v2_day_orders(workbook: OrderWorkbook) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """提取一个业务日的已支付油品订单和有效充值记录。"""
    fuel = effective_fuel_frame(workbook.fuel)
    orders: list[dict[str, Any]] = []
    for row in fuel.to_dict("records"):
        paid = _v2_num(row.get("实付金额"))
        gross_raw = row.get("应付金额")
        gross = _v2_num(gross_raw) if gross_raw is not None and not pd.isna(gross_raw) else paid
        time_text = str(row.get("支付时间") or "")
        hour_match = re.search(r"(\d{1,2}):\d{2}", time_text)
        orders.append(
            {
                "customer": row.get("customer_key") if "customer_key" in row else _v2_clean_token(row.get("客户子编号")),
                "paid": paid,
                "gross": gross,
                "discount": _v2_num(row.get("优惠金额")),
                "volume": _v2_num(row.get("油量(升)")),
                "oil": normalize_oil_name(row.get("油号", "未知油品")),
                "payment": normalize_payment_name(row.get("支付方式", "未标记")),
                "hour": int(hour_match.group(1)) if hour_match else None,
                "phone": str(row.get("手机号") or "").strip() if "customer_key" in row else _v2_clean_token(row.get("手机号")),
                "card": _v2_clean_token(row.get("加油卡号")),
                "plate": _v2_clean_token(row.get("客户车牌号")),
            }
        )
    recharges: list[dict[str, Any]] = []
    if not workbook.recharge.empty:
        for row in effective_recharge(workbook.recharge).to_dict("records"):
            recharges.append(
                {
                    "customer": row.get("customer_key") if "customer_key" in row else _v2_clean_token(row.get("客户子编号")),
                    "amount": _v2_num(row.get("实付金额")) + _v2_num(row.get("优惠金额")),
                }
            )
    return orders, recharges


def _v2_window_summary(orders: list[dict[str, Any]], recharges: list[dict[str, Any]], dates: set[str]) -> dict[str, Any]:
    selected = [order for order in orders if order["date"] in dates]
    paid = sum(order["paid"] for order in selected)
    gross = sum(order["gross"] for order in selected)
    discount = sum(order["discount"] for order in selected)
    volume = sum(order["volume"] for order in selected)
    count = len(selected)
    recharge = sum(record["amount"] for record in recharges if record["date"] in dates)
    per_customer: dict[str, int] = {}
    for order in selected:
        if order["customer"]:
            per_customer[order["customer"]] = per_customer.get(order["customer"], 0) + 1
    return {
        "fuel_paid_amount": _round(paid),
        "fuel_order_count": count,
        "volume_liters": _round(volume),
        "average_ticket": _round(paid / count) if count else 0.0,
        "average_volume_per_order": _round(volume / count) if count else 0.0,
        "fuel_gross_amount": _round(gross),
        "discount_amount": _round(discount),
        "discount_rate": round(discount / gross, 4) if gross > 0 else None,
        "recharge_amount": _round(recharge),
        "repeat_customer_count": sum(1 for total in per_customer.values() if total >= 2),
    }


def _v2_daily_series(
    orders: list[dict[str, Any]],
    recharges: list[dict[str, Any]],
    dates: list[str],
    dashboard_summaries: dict[str, DashboardSummary] | None = None,
) -> list[dict[str, Any]]:
    """Return chart-ready facts for each confirmed business day.

    The frontend deliberately renders these as pictures first.  Keeping the
    series explicit also prevents it from reverse-engineering daily values from
    cumulative comparison payloads.
    """
    rows = []
    for business_date in dates:
        row = {"business_date": business_date, **_v2_window_summary(orders, recharges, {business_date})}
        dashboard = (dashboard_summaries or {}).get(business_date)
        row["paid_amount"] = dashboard.paid_amount if dashboard is not None else row["fuel_paid_amount"]
        row["store_amount"] = dashboard.store_amount if dashboard is not None else 0.0
        rows.append(row)
    return rows


def _v2_apply_dashboard_totals(
    summary: dict[str, Any],
    dates: list[str],
    dashboard_summaries: dict[str, DashboardSummary],
) -> dict[str, Any]:
    """补齐与“今日工作”完全相同的总实收口径。

    今日工作中的实收金额包含油品、充值和便利店。经营分析仍保留
    fuel_paid_amount 供客户价值计算和拆分展示，但对外的 paid_amount 必须
    与单日看板使用同一个 DashboardSummary 事实来源。
    """
    selected = [dashboard_summaries[day] for day in dates if day in dashboard_summaries]
    summary["paid_amount"] = _round(sum(item.paid_amount for item in selected))
    summary["store_amount"] = _round(sum(item.store_amount for item in selected))
    return summary


def _v2_fact_breakdowns(
    orders: list[dict[str, Any]],
    business_date: str | None,
    dashboard_summary: DashboardSummary | None = None,
) -> dict[str, list[dict[str, Any]]]:
    selected = [order for order in orders if business_date and order["date"] == business_date]

    oil_groups: dict[str, dict[str, float | int | str]] = {}
    payment_groups: dict[str, dict[str, float | int | str]] = {}
    for order in selected:
        oil = str(order.get("oil") or "未知油品")
        oil_row = oil_groups.setdefault(oil, {"name": oil, "volume_liters": 0.0, "paid_amount": 0.0, "orders": 0})
        oil_row["volume_liters"] = float(oil_row["volume_liters"]) + _v2_num(order.get("volume"))
        oil_row["paid_amount"] = float(oil_row["paid_amount"]) + _v2_num(order.get("paid"))
        oil_row["orders"] = int(oil_row["orders"]) + 1

        payment = str(order.get("payment") or "未标记")
        payment_row = payment_groups.setdefault(payment, {"name": payment, "paid_amount": 0.0, "orders": 0})
        payment_row["paid_amount"] = float(payment_row["paid_amount"]) + _v2_num(order.get("paid"))
        payment_row["orders"] = int(payment_row["orders"]) + 1

    oil_breakdown = [
        {
            **row,
            "volume_liters": _round(row["volume_liters"]),
            "paid_amount": _round(row["paid_amount"]),
        }
        for row in oil_groups.values()
    ]
    payment_breakdown = [
        {**row, "paid_amount": _round(row["paid_amount"])}
        for row in payment_groups.values()
    ]
    if dashboard_summary is not None:
        # 与今日工作共用包含油品、充值、便利店的支付方式拆分。
        payment_breakdown = [
            {
                "name": str(row.get("name") or "未标记"),
                "paid_amount": _round(row.get("amount", 0)),
                "orders": int(row.get("orders", 0)),
            }
            for row in dashboard_summary.payment_breakdown
        ]
    oil_breakdown.sort(key=lambda row: (-float(row["volume_liters"]), str(row["name"])))
    payment_breakdown.sort(key=lambda row: (-float(row["paid_amount"]), str(row["name"])))
    return {"oil": oil_breakdown, "payment": payment_breakdown}


def _v2_comparison(recent: dict[str, Any], previous: dict[str, Any]) -> dict[str, Any]:
    comparison: dict[str, Any] = {}
    for key, recent_value in recent.items():
        previous_value = previous.get(key)
        if recent_value is None or previous_value is None:
            comparison[key] = {
                "recent": recent_value,
                "previous": previous_value,
                "absolute_change": None,
                "relative_change": None,
            }
            continue
        comparison[key] = {
            "recent": recent_value,
            "previous": previous_value,
            "absolute_change": _round(recent_value - previous_value),
            "relative_change": None if previous_value == 0 else round((recent_value - previous_value) / previous_value, 4),
        }
    return comparison


def _v2_mode(counter: dict[str, dict[str, float]]) -> str | None:
    if not counter:
        return None
    return sorted(counter.items(), key=lambda item: (-item[1]["orders"], -item[1]["amount"], item[0]))[0][0]


def _v2_build_customers(
    orders: list[dict[str, Any]],
    recharges: list[dict[str, Any]],
    recent_dates: list[str],
    previous_dates: list[str],
    confirmed_day_count: int,
    historical_first_dates: dict[str, str] | None = None,
) -> tuple[list[dict[str, Any]], dict[str, float | None], dict[str, Any]]:
    grouped: dict[str, dict[str, Any]] = {}
    for order in orders:
        customer_id = order["customer"]
        if not customer_id:
            continue
        entry = grouped.get(customer_id)
        if entry is None:
            entry = {
                "business_id": customer_id,
                "segments": [],
                "segment_reasons": {},
                "dates": set(),
                "orders": 0,
                "fuel_paid_amount": 0.0,
                "fuel_gross_amount": 0.0,
                "volume_liters": 0.0,
                "discount_amount": 0.0,
                "max_order_amount": 0.0,
                "recharge_amount": 0.0,
                "first_business_date": order["date"],
                "last_business_date": order["date"],
                "recent_orders": 0,
                "recent_fuel_paid_amount": 0.0,
                "recent_dates": set(),
                "previous_orders": 0,
                "previous_fuel_paid_amount": 0.0,
                "oil_counter": {},
                "payment_counter": {},
                "hours": [],
                "phones": set(),
                "cards": set(),
                "plates": set(),
                "latest_phone": "",
                "latest_card": "",
                "latest_plate": "",
            }
            grouped[customer_id] = entry
        entry["dates"].add(order["date"])
        entry["orders"] += 1
        entry["fuel_paid_amount"] += order["paid"]
        entry["fuel_gross_amount"] += order["gross"]
        entry["volume_liters"] += order["volume"]
        entry["discount_amount"] += order["discount"]
        entry["max_order_amount"] = max(entry["max_order_amount"], order["paid"])
        entry["first_business_date"] = min(entry["first_business_date"], order["date"])
        entry["last_business_date"] = max(entry["last_business_date"], order["date"])
        if order["date"] in set(recent_dates):
            entry["recent_orders"] += 1
            entry["recent_fuel_paid_amount"] += order["paid"]
            entry["recent_dates"].add(order["date"])
        if order["date"] in set(previous_dates):
            entry["previous_orders"] += 1
            entry["previous_fuel_paid_amount"] += order["paid"]
        for counter, key in ((entry["oil_counter"], order["oil"]), (entry["payment_counter"], order["payment"])):
            bucket = counter.setdefault(key, {"orders": 0, "amount": 0.0})
            bucket["orders"] += 1
            bucket["amount"] += order["paid"]
        if order["hour"] is not None:
            entry["hours"].append(order["hour"])
        for field, key in (("phones", "phone"), ("cards", "card"), ("plates", "plate")):
            if order[key]:
                entry[field].add(order[key])
        if order["phone"]:
            entry["latest_phone"] = order["phone"]
        if order["card"]:
            entry["latest_card"] = order["card"]
        if order["plate"]:
            entry["latest_plate"] = order["plate"]
    for record in recharges:
        customer_id = record["customer"]
        if customer_id and customer_id in grouped:
            grouped[customer_id]["recharge_amount"] += record["amount"]

    customers: list[dict[str, Any]] = []
    for entry in grouped.values():
        orders_count = entry["orders"]
        hours = entry.pop("hours")
        oil_counter = entry.pop("oil_counter")
        payment_counter = entry.pop("payment_counter")
        dates = entry.pop("dates")
        recent_active_dates = entry.pop("recent_dates")
        entry["active_days"] = len(dates)
        entry["recent_active_days"] = len(recent_active_dates)
        entry["fuel_paid_amount"] = _round(entry["fuel_paid_amount"])
        entry["fuel_gross_amount"] = _round(entry["fuel_gross_amount"])
        entry["volume_liters"] = _round(entry["volume_liters"])
        entry["discount_amount"] = _round(entry["discount_amount"])
        entry["max_order_amount"] = _round(entry["max_order_amount"])
        entry["recharge_amount"] = _round(entry["recharge_amount"])
        entry["recent_fuel_paid_amount"] = _round(entry["recent_fuel_paid_amount"])
        entry["previous_fuel_paid_amount"] = _round(entry["previous_fuel_paid_amount"])
        entry["discount_rate"] = (
            round(entry["discount_amount"] / entry["fuel_gross_amount"], 4) if entry["fuel_gross_amount"] > 0 else None
        )
        entry["average_ticket"] = _round(entry["fuel_paid_amount"] / orders_count) if orders_count else 0.0
        entry["average_volume_per_order"] = _round(entry["volume_liters"] / orders_count) if orders_count else 0.0
        entry["favorite_oil"] = _v2_mode(oil_counter)
        entry["favorite_payment"] = _v2_mode(payment_counter)
        entry["common_time_range"] = f"{min(hours):02d}:00-{max(hours) + 1:02d}:00" if hours else None
        if historical_first_dates and entry["business_id"] in historical_first_dates:
            entry["first_business_date"] = historical_first_dates[entry["business_id"]]
        customers.append(entry)

    # 稳定高价值：复购客户按累计实收降序，取 ceil(N*20%) 位置金额为门槛，同额不拆。
    repeat_customers = [customer for customer in customers if customer["active_days"] >= 2]
    stable_threshold: float | None = None
    if repeat_customers:
        amounts = sorted((customer["fuel_paid_amount"] for customer in repeat_customers), reverse=True)
        index = max(1, math.ceil(len(amounts) * _V2_STABLE_RATIO)) - 1
        stable_threshold = amounts[index]

    # 单次高消费：未复购客户的全部有效油品单笔，nearest-rank 95%（ceil(.95*N)）为门槛。
    non_repeat_ids = {customer["business_id"] for customer in customers if customer["active_days"] < 2}
    single_base = sorted(order["paid"] for order in orders if order["customer"] in non_repeat_ids)
    single_threshold: float | None = None
    if single_base:
        rank = max(1, math.ceil(len(single_base) * _V2_SINGLE_RATIO))
        single_threshold = _round(single_base[rank - 1])

    recent_set = set(recent_dates)
    churn_available = confirmed_day_count >= _V2_MIN_SAMPLE_DAYS
    for customer in customers:
        segments: list[str] = []
        reasons: dict[str, str] = {}
        is_repeat = customer["active_days"] >= 2
        is_stable = is_repeat and stable_threshold is not None and customer["fuel_paid_amount"] >= stable_threshold
        if is_stable:
            segments.append("stable_high_value")
            reasons["stable_high_value"] = (
                f"在 {customer['active_days']} 个有订单业务日消费 {customer['orders']} 单，"
                f"累计实收 {customer['fuel_paid_amount']} 元，达到稳定高价值门槛 {stable_threshold} 元。"
            )
        if not is_repeat and single_threshold is not None and customer["max_order_amount"] >= single_threshold and not is_stable:
            segments.append("single_high_spend")
            reasons["single_high_spend"] = (
                f"尚未复购，单笔最高 {customer['max_order_amount']} 元，达到单次高消费门槛 {single_threshold} 元。"
            )
        if is_repeat and not is_stable and customer["recent_orders"] > 0:
            segments.append("active_repeat")
            reasons["active_repeat"] = (
                f"在 {customer['active_days']} 个有订单业务日复购，且最近 7 个业务日仍有消费。"
            )
        if customer["first_business_date"] in recent_set:
            segments.append("new_customer")
            reasons["new_customer"] = f"首次消费出现在最近 {len(recent_dates)} 个有订单业务日（{customer['first_business_date']}）。"
        if churn_available and customer["previous_orders"] > 0 and customer["recent_orders"] == 0:
            segments.append("churn_attention")
            reasons["churn_attention"] = "前 7 个有订单业务日有消费，最近 7 个有订单业务日未出现，建议回访。"
        customer["segments"] = segments
        customer["segment_reasons"] = reasons

    customers.sort(key=lambda item: (-item["fuel_paid_amount"], item["business_id"]))
    counts = {name: sum(1 for customer in customers if name in customer["segments"]) for name in _V2_SEGMENT_NAMES}
    segment_summary: dict[str, Any] = {}
    for name in _V2_SEGMENT_NAMES:
        segment_summary[name] = {"count": counts[name], "available": True, "message": ""}
    segment_summary["stable_high_value"]["message"] = (
        f"复购客户按累计实收前 20% 划线（门槛 {stable_threshold} 元），共 {counts['stable_high_value']} 位。"
        if stable_threshold is not None
        else "暂无复购客户，无法划定稳定高价值人群。"
    )
    segment_summary["single_high_spend"]["message"] = (
        f"未复购客户单笔最高达到 {single_threshold} 元（历史单笔 95 分位）即纳入，共 {counts['single_high_spend']} 位。"
        if single_threshold is not None
        else "暂无未复购客户，无法划定单次高消费门槛。"
    )
    segment_summary["active_repeat"]["message"] = (
        f"有跨业务日复购、最近 7 个业务日仍有消费且未进入高价值组的客户共 {counts['active_repeat']} 位。"
    )
    segment_summary["new_customer"]["message"] = f"首次消费出现在最近 {len(recent_dates)} 个有订单业务日的客户共 {counts['new_customer']} 位。"
    if churn_available:
        segment_summary["churn_attention"]["message"] = (
            f"前 7 个有订单业务日有消费、最近 7 个未出现的客户共 {counts['churn_attention']} 位。"
        )
    else:
        segment_summary["churn_attention"]["available"] = False
        segment_summary["churn_attention"]["count"] = 0
        segment_summary["churn_attention"]["message"] = (
            f"当前仅 {confirmed_day_count} 个有订单业务日，至少需要 14 个有订单业务日才能对比前后窗口判断流失关注。"
        )
    thresholds = {"stable_high_value_amount": stable_threshold, "single_high_spend_amount": single_threshold}
    return customers, thresholds, segment_summary


def _v2_insights(
    comparison: dict[str, Any],
    recent_dates: list[str],
    previous_dates: list[str],
    confirmed_day_count: int,
) -> list[dict[str, Any]]:
    insights: list[dict[str, Any]] = []
    if confirmed_day_count < _V2_MIN_SAMPLE_DAYS:
        insights.append(
            {
                "metric": "sample_size",
                "recent": confirmed_day_count,
                "previous": _V2_MIN_SAMPLE_DAYS,
                "absolute_change": confirmed_day_count - _V2_MIN_SAMPLE_DAYS,
                "relative_change": None,
                "message": (
                    f"样本不足：当前仅 {confirmed_day_count} 个有订单业务日，"
                    f"至少需要 {_V2_MIN_SAMPLE_DAYS} 个才能稳定对比，以下指标仅供参考。"
                ),
            }
        )
    for key, label, unit in _V2_INSIGHT_METRICS:
        change = comparison.get(key) or {}
        recent_value = change.get("recent")
        previous_value = change.get("previous")
        absolute = change.get("absolute_change")
        relative = change.get("relative_change")
        if recent_value is None or previous_value is None or absolute is None:
            message = f"{label}数据不完整，暂无法对比。"
        elif absolute > 0:
            message = f"{label}上升 {absolute}{unit}"
        elif absolute < 0:
            message = f"{label}下降 {abs(absolute)}{unit}"
        else:
            message = f"{label}持平"
        if absolute is not None and absolute != 0:
            if relative is None:
                message += "（前期为 0，不计算相对变化）"
            else:
                message += f"（{round(relative * 100, 2)}%）"
        insights.append(
            {
                "metric": key,
                "recent": recent_value,
                "previous": previous_value,
                "absolute_change": absolute,
                "relative_change": relative,
                "message": (
                    f"最近 {len(recent_dates)} 个有订单业务日对比前 {len(previous_dates)} 个：{message}。"
                ),
            }
        )
    return insights


def _v2_month_bucket(day_text: str) -> str:
    return day_text[:7]


def _v2_month_add(month_text: str, offset: int) -> str:
    year = int(month_text[:4])
    month = int(month_text[5:7])
    month += offset
    while month > 12:
        month -= 12
        year += 1
    while month < 1:
        month += 12
        year -= 1
    return f"{year:04d}-{month:02d}"


def _v2_monthly_series(
    confirmed_dates: list[str],
    confirmed_orders: list[dict[str, Any]],
    confirmed_recharges: list[dict[str, Any]],
    dashboard_summaries: dict[str, DashboardSummary],
    cutoff_text: str,
) -> list[dict[str, Any]]:
    """按自然月聚合最近 12 个月；无数据月份保留占位，避免折线误导。"""
    cutoff_month = _v2_month_bucket(cutoff_text)
    months = [_v2_month_add(cutoff_month, -offset) for offset in range(11, -1, -1)]
    rows = []
    for month_text in months:
        dates = [day for day in confirmed_dates if _v2_month_bucket(day) == month_text]
        if not dates:
            rows.append({
                "month": month_text,
                "has_data": False,
                "business_day_count": 0,
                "paid_amount": None,
                "volume_liters": None,
                "fuel_order_count": None,
                "average_paid_per_business_day": None,
                "average_volume_per_business_day": None,
                "average_ticket": None,
            })
            continue
        summary = _v2_apply_dashboard_totals(
            _v2_window_summary(confirmed_orders, confirmed_recharges, set(dates)),
            dates,
            dashboard_summaries,
        )
        business_day_count = len(dates)
        rows.append({
            "month": month_text,
            "has_data": True,
            "business_day_count": business_day_count,
            "paid_amount": summary["paid_amount"],
            "volume_liters": summary["volume_liters"],
            "fuel_order_count": summary["fuel_order_count"],
            "average_paid_per_business_day": _round(summary["paid_amount"] / business_day_count),
            "average_volume_per_business_day": _round(summary["volume_liters"] / business_day_count),
            "average_ticket": summary["average_ticket"],
        })
    return rows


def build_analytics_v2(
    confirmed: list[tuple[str, OrderWorkbook]],
    temporary: list[tuple[str, OrderWorkbook]],
    cutoff: str,
    requested_cutoff: str | None = None,
    selected_business_date: str | None = None,
) -> dict[str, Any]:
    """经营分析 V2：正式指标只基于有订单业务日，未确认业务日独立观察。

    confirmed/temporary 为 [(business_date, OrderWorkbook)]。任何晚于 cutoff
    或 requested_cutoff 的数据都会被过滤，防止未来数据泄漏。
    """
    cutoff_text = str(cutoff)
    requested_text = str(requested_cutoff) if requested_cutoff else cutoff_text

    def in_scope(days: list[tuple[str, OrderWorkbook]]) -> list[tuple[str, OrderWorkbook]]:
        by_date: dict[str, OrderWorkbook] = {}
        for business_date, workbook in days:
            day = str(business_date)
            if day > cutoff_text or day > requested_text:
                continue
            by_date[day] = workbook
        return [(day, by_date[day]) for day in sorted(by_date)]

    confirmed_days = in_scope(confirmed)
    temporary_days = in_scope(temporary)

    confirmed_orders: list[dict[str, Any]] = []
    confirmed_recharges: list[dict[str, Any]] = []
    dashboard_summaries: dict[str, DashboardSummary] = {}
    for day, workbook in confirmed_days:
        dashboard_summaries[day] = build_dashboard_summary(workbook)
        orders, recharges = _v2_day_orders(workbook)
        for order in orders:
            order["date"] = day
        for record in recharges:
            record["date"] = day
        confirmed_orders.extend(orders)
        confirmed_recharges.extend(recharges)

    confirmed_dates = [day for day, _ in confirmed_days]
    confirmed_day_count = len(confirmed_dates)
    recent_dates = confirmed_dates[-_V2_WINDOW:]
    previous_dates = confirmed_dates[: -_V2_WINDOW][-_V2_WINDOW:] if confirmed_day_count > _V2_WINDOW else []

    if confirmed_dates:
        start = date.fromisoformat(confirmed_dates[0])
        end = date.fromisoformat(confirmed_dates[-1])
        natural_span_days = (end - start).days + 1
        present = set(confirmed_dates)
        missing_dates = [
            (start + timedelta(days=offset)).isoformat()
            for offset in range(natural_span_days)
            if (start + timedelta(days=offset)).isoformat() not in present
        ]
    else:
        natural_span_days = 0
        missing_dates = []

    if recent_dates:
        recent_start = date.fromisoformat(recent_dates[0])
        recent_end = date.fromisoformat(recent_dates[-1])
        recent_natural_span_days = (recent_end - recent_start).days + 1
        recent_present = set(recent_dates)
        recent_missing_dates = [
            (recent_start + timedelta(days=offset)).isoformat()
            for offset in range(recent_natural_span_days)
            if (recent_start + timedelta(days=offset)).isoformat() not in recent_present
        ]
    else:
        recent_natural_span_days = 0
        recent_missing_dates = []

    valid_fuel_order_count = len(confirmed_orders)
    identified_customer_order_count = sum(1 for order in confirmed_orders if order["customer"])

    recent_summary = _v2_apply_dashboard_totals(
        _v2_window_summary(confirmed_orders, confirmed_recharges, set(recent_dates)),
        recent_dates,
        dashboard_summaries,
    )
    previous_summary = _v2_apply_dashboard_totals(
        _v2_window_summary(confirmed_orders, confirmed_recharges, set(previous_dates)),
        previous_dates,
        dashboard_summaries,
    )
    comparison = _v2_comparison(recent_summary, previous_summary)
    current_business_date = selected_business_date if selected_business_date is not None else (confirmed_dates[-1] if confirmed_dates else None)
    current_day_summary = _v2_apply_dashboard_totals(
        _v2_window_summary(
            confirmed_orders,
            confirmed_recharges,
            {current_business_date} if current_business_date else set(),
        ),
        [current_business_date] if current_business_date else [],
        dashboard_summaries,
    )
    daily_series = _v2_daily_series(confirmed_orders, confirmed_recharges, recent_dates, dashboard_summaries)

    # 趋势总览采用自然日/自然月窗口，与最近 7 个有订单业务日明确区分。
    cutoff_day = date.fromisoformat(cutoff_text)
    rolling_30_start = cutoff_day - timedelta(days=29)
    rolling_30_dates = [day for day in confirmed_dates if rolling_30_start.isoformat() <= day <= cutoff_text]
    previous_30_end = rolling_30_start - timedelta(days=1)
    previous_30_start = previous_30_end - timedelta(days=29)
    previous_30_dates = [
        day for day in confirmed_dates
        if previous_30_start.isoformat() <= day <= previous_30_end.isoformat()
    ]
    rolling_30_summary = _v2_apply_dashboard_totals(
        _v2_window_summary(confirmed_orders, confirmed_recharges, set(rolling_30_dates)),
        rolling_30_dates,
        dashboard_summaries,
    )
    previous_30_summary = _v2_apply_dashboard_totals(
        _v2_window_summary(confirmed_orders, confirmed_recharges, set(previous_30_dates)),
        previous_30_dates,
        dashboard_summaries,
    )
    rolling_30_comparison = _v2_comparison(rolling_30_summary, previous_30_summary)
    daily_series_30 = _v2_daily_series(confirmed_orders, confirmed_recharges, rolling_30_dates, dashboard_summaries)
    monthly_series = _v2_monthly_series(
        confirmed_dates,
        confirmed_orders,
        confirmed_recharges,
        dashboard_summaries,
        cutoff_text,
    )
    fact_breakdowns = _v2_fact_breakdowns(
        confirmed_orders,
        current_business_date,
        dashboard_summaries.get(current_business_date) if current_business_date else None,
    )
    current_day_customer_count = len(
        {
            order["customer"]
            for order in confirmed_orders
            if current_business_date and order["date"] == current_business_date and order["customer"]
        }
    )

    # 经营指标使用最近 7 个业务日；客户价值使用截止业务日所在自然年度。
    # 首次消费日期仍从完整历史读取，避免历史客户在新年度被误判为新客户。
    analysis_year = int(cutoff_text[:4])
    annual_start = f"{analysis_year:04d}-01-01"
    annual_dates = [day for day in confirmed_dates if annual_start <= day <= cutoff_text]
    annual_set = set(annual_dates)
    annual_orders = [order for order in confirmed_orders if order["date"] in annual_set]
    annual_recharges = [record for record in confirmed_recharges if record["date"] in annual_set]
    historical_first_dates: dict[str, str] = {}
    for order in confirmed_orders:
        customer_id = order["customer"]
        if not customer_id:
            continue
        historical_first_dates[customer_id] = min(historical_first_dates.get(customer_id, order["date"]), order["date"])
    customer_recent_dates = [day for day in recent_dates if day in annual_set]
    customer_previous_dates = [day for day in previous_dates if day in annual_set]
    customers, thresholds, segment_summary = _v2_build_customers(
        annual_orders,
        annual_recharges,
        customer_recent_dates,
        customer_previous_dates,
        len(annual_dates),
        historical_first_dates=historical_first_dates,
    )
    recent_customer_count = sum(1 for customer in customers if customer["recent_orders"] > 0)
    recent_new_customer_count = sum(
        1 for customer in customers
        if customer["recent_orders"] > 0 and "new_customer" in customer["segments"]
    )
    recent_returning_customer_count = recent_customer_count - recent_new_customer_count
    annual_new_customer_count = sum(
        1 for customer in customers if str(customer["first_business_date"]).startswith(f"{analysis_year:04d}-")
    )
    customer_metrics = {
        "analysis_year": analysis_year,
        "annual_unique": len(customers),
        "annual_new": annual_new_customer_count,
        "annual_returning": len(customers) - annual_new_customer_count,
        "annual_repeat": sum(1 for customer in customers if customer["active_days"] >= 2),
        "current_day_identified": current_day_customer_count,
        "recent_unique": recent_customer_count,
        "historical_unique": len(customers),
        "recent_new": recent_new_customer_count,
        "recent_returning": recent_returning_customer_count,
        "recent_repeat": sum(1 for customer in customers if customer["recent_active_days"] >= 2),
        "stable_high_value": segment_summary["stable_high_value"]["count"],
        "single_high_spend": segment_summary["single_high_spend"]["count"],
        "churn_attention": segment_summary["churn_attention"]["count"],
    }
    insights = _v2_insights(comparison, recent_dates, previous_dates, confirmed_day_count)

    temporary_orders: list[dict[str, Any]] = []
    temporary_recharges: list[dict[str, Any]] = []
    for day, workbook in temporary_days:
        orders, recharges = _v2_day_orders(workbook)
        for order in orders:
            order["date"] = day
        for record in recharges:
            record["date"] = day
        temporary_orders.extend(orders)
        temporary_recharges.extend(record for record in recharges)
    temporary_dates = [day for day, _ in temporary_days]
    temporary_summary = _v2_window_summary(temporary_orders, temporary_recharges, set(temporary_dates))
    temporary_observations = {
        "unconfirmed_day_count": len(temporary_dates),
        "dates": temporary_dates,
        "fuel_paid_amount": temporary_summary["fuel_paid_amount"],
        "fuel_order_count": temporary_summary["fuel_order_count"],
        "volume_liters": temporary_summary["volume_liters"],
        "recharge_amount": temporary_summary["recharge_amount"],
        "message": (
            f"{len(temporary_dates)} 个未确认业务日仅作观察，未计入正式指标。"
            if temporary_dates
            else "没有未确认业务日数据。"
        ),
    }

    return {
        "data_quality": {
            "requested_cutoff": requested_text,
            "cutoff": cutoff_text,
            "confirmed_day_count": confirmed_day_count,
            "recent_dates": recent_dates,
            "previous_dates": previous_dates,
            "missing_dates": missing_dates,
            "missing_count": len(missing_dates),
            "natural_span_days": natural_span_days,
            "recent_natural_span_days": recent_natural_span_days,
            "recent_missing_dates": recent_missing_dates,
            "recent_missing_count": len(recent_missing_dates),
            "customer_analysis_year": analysis_year,
            "customer_period_start": annual_start,
            "customer_period_end": cutoff_text,
            "customer_business_dates": annual_dates,
            "sample_sufficient": confirmed_day_count >= _V2_MIN_SAMPLE_DAYS,
            "valid_fuel_order_count": valid_fuel_order_count,
            "identified_customer_order_count": identified_customer_order_count,
            "identified_coverage_rate": (
                identified_customer_order_count / valid_fuel_order_count if valid_fuel_order_count else None
            ),
        },
        "current_business_date": current_business_date,
        "selected_business_date": selected_business_date,
        "current_day_has_orders": current_business_date in confirmed_dates,
        "current_day_summary": current_day_summary,
        "current_day_customer_count": current_day_customer_count,
        "customer_metrics": customer_metrics,
        "daily_series": daily_series,
        "rolling_30_summary": rolling_30_summary,
        "previous_30_summary": previous_30_summary,
        "rolling_30_comparison": rolling_30_comparison,
        "rolling_30_business_dates": rolling_30_dates,
        "daily_series_30": daily_series_30,
        "monthly_series": monthly_series,
        "fact_breakdowns": fact_breakdowns,
        "recent_summary": recent_summary,
        "comparison": comparison,
        "insights": insights,
        "customer_segments": segment_summary,
        "thresholds": thresholds,
        "temporary_observations": temporary_observations,
        "_customers": customers,
    }
