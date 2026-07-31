from __future__ import annotations

from datetime import timedelta
from typing import Any

import pandas as pd

from .models import DashboardSummary, OrderWorkbook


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
    """充值单与油品同一有效口径：已支付；有消单状态字段时要求已消单。

    实际数据中充值单订单状态取值为 已支付/已取消/已退款，无消单状态列。
    """
    recharge = frame.copy()
    if "订单状态" in recharge.columns:
        recharge = recharge[recharge["订单状态"] == "已支付"].copy()
    if "消单状态" in recharge.columns:
        recharge = recharge[recharge["消单状态"] == "已消单"].copy()
    return recharge


def build_dashboard_summary(order_workbook: OrderWorkbook) -> DashboardSummary:
    raw_fuel = order_workbook.fuel.copy()
    fuel = raw_fuel.copy()
    if {"订单状态", "消单状态"}.issubset(fuel.columns):
        fuel = fuel[(fuel["订单状态"] == "已支付") & (fuel["消单状态"] == "已消单")].copy()
    recharge = effective_recharge(order_workbook.recharge)
    store = order_workbook.store.copy()
    warnings: list[str] = []

    if fuel.empty:
        warnings.append("油品订单为空，请确认订单明细是否导出完整。")
    excluded_fuel_orders = len(raw_fuel) - len(fuel)
    if excluded_fuel_orders:
        warnings.append(f"已排除 {excluded_fuel_orders} 条已取消或未消单油品订单。")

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
    if {"订单状态", "消单状态"}.issubset(fuel.columns):
        fuel = fuel[(fuel["订单状态"] == "已支付") & (fuel["消单状态"] == "已消单")].copy()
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
