"""Public calculation boundary shared by report previews and Excel exports.

Functions in this module receive order/report facts and return plain values.
They do not create workbooks, read HTTP state, or save files.
"""
from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import math
import re
from typing import Any

import pandas as pd

from .analytics import build_dashboard_summary, effective_recharge, normalize_oil_name
from .business_days import business_date_for
from .models import OrderWorkbook
from .order_status import effective_fuel_frame

HISTORY_PENDING = "待导入历史"
TIER_PRICE_COLUMN = "本次优惠价(元/升)"
LIST_PRICE_COLUMN = "挂牌价(元/升)"
CLASSIFIED_PAYMENT_CHANNELS = ("现金", "IC卡", "银行卡", "第三方", "其他/待核对")
CLASSIFIED_SUPPLEMENT_FIELDS = {"现金": "cash", "IC卡": "ic_card", "银行卡": "bank_card", "第三方": "third_party", "其他/待核对": "other"}
_EXCEL_ERRORS = {"#DIV/0!", "#N/A", "#NAME?", "#NULL!", "#NUM!", "#REF!", "#VALUE!"}
_OIL_SORT = ["92#", "95#", "98#", "0#", "-10#"]

# This is the intentionally small public surface consumed by the report
# service, preview models and workbook writers.  Helpers prefixed with an
# underscore only support these calculations and are not report boundaries.
__all__ = [
    "handover_gun_rows", "handover_gun_totals", "classified_report_data", "classified_channel_totals",
    "HISTORY_PENDING", "CLASSIFIED_PAYMENT_CHANNELS", "number", "report_number",
    "pending_supplement_rows", "report_date", "date_text", "report_filename",
    "effective_fuel", "shift_report_data", "sales_by_oil", "resolved_returns",
    "recharge_totals", "report_business_notes", "classified_balance_warnings",
    "shift_volume_comparison", "sales_history_values", "nearby_price_groups",
    "auto_price_tier_rows", "shift_price_detail_rows", "classified_payment_rows",
    "classified_customer_rows", "classified_price_detail_rows",
    "price_detail_basis_signature", "price_detail_freshness",
    "payment_columns_from_orders", "payment_columns_with_review", "store_item_rows",
    "return_oil_and_cash_values",
]


def number(value: Any) -> float:
    try:
        return 0.0 if value in ("", None) else float(value)
    except (TypeError, ValueError):
        return 0.0


def report_number(value: Any, context: str, warnings: list[str]) -> Any:
    """Keep imported report numbers numeric and quarantine Excel errors/formulas."""
    if value in (None, ""):
        return "待核对"
    if isinstance(value, bool):
        warnings.append(f"{context}数据“{value}”不是有效数值，已标记待核对。")
        return "待核对"
    if isinstance(value, (int, float)) and math.isfinite(float(value)):
        return value
    text = str(value).strip()
    if text.upper() in _EXCEL_ERRORS or text.startswith("="):
        warnings.append(f"{context}来源值“{text}”为 Excel 错误或公式，已标记待核对。")
        return "待核对"
    try:
        parsed = float(text.replace(",", ""))
    except ValueError:
        warnings.append(f"{context}来源值“{text}”不是有效数值，已标记待核对。")
        return "待核对"
    if not math.isfinite(parsed):
        warnings.append(f"{context}数值无效，已标记待核对。")
        return "待核对"
    return parsed


def pending_supplement_rows(shift_input: dict[str, Any]) -> list[list[str]]:
    if "supplement_requirements" not in shift_input:
        return [["交接班销量", "来自油枪走字", "影响销售日报合计和交接班表"], ["回罐油", "来自交接班录入", "影响收款明细备注和油品销售差异"], ["交班现金", "来自员工录入", "影响现金核对"], ["非油品销售金额", "来自便利店现金收款或积分折算规则", "订单文件无法可靠折算时需要确认"]]
    rows = [[str(item.get("label") or item.get("key") or "待补充项目"), str(item.get("source_label") or "文件未提供"), str(item.get("impact") or "影响相关报表字段")] for item in shift_input.get("supplement_requirements") or [] if item.get("status") == "missing"]
    return rows or [["补充信息已完整", "订单明细 / 综合班报 / 已保存补充", "当前报表所需补充信息已完整"]]


def report_date(order_workbook: OrderWorkbook, business_day_boundary: str = "06:00") -> datetime:
    """Derive a business date from supplied facts; never query storage."""
    for frame in (order_workbook.fuel, order_workbook.recharge, order_workbook.store):
        if "支付时间" in frame.columns:
            dates = pd.to_datetime(frame["支付时间"], errors="coerce").dropna()
            if not dates.empty:
                return pd.to_datetime(min(business_date_for(value, business_day_boundary) for value in dates)).to_pydatetime()
    return datetime.now()


def date_text(order_workbook: OrderWorkbook, business_date: str | None = None) -> str:
    value = pd.to_datetime(business_date, errors="coerce") if business_date else report_date(order_workbook)
    if pd.isna(value):
        value = report_date(order_workbook)
    return f"{value.year}年{value.month}月{value.day}日"


def report_filename(report_name: str, order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> str:
    station = re.sub(r'[\\/:*?"<>|]+', "_", str(shift_input.get("station_name") or "盈曦建北加油站").strip()) or "盈曦建北加油站"
    date = pd.to_datetime(shift_input.get("business_date"), errors="coerce")
    return f"{report_name}_{station}_{(report_date(order_workbook, str(shift_input.get('business_day_boundary') or '06:00')) if pd.isna(date) else date):%Y-%m-%d}.xlsx"


def effective_fuel(order_workbook: OrderWorkbook) -> pd.DataFrame:
    return effective_fuel_frame(order_workbook.fuel)


def shift_report_data(shift_input: dict[str, Any]) -> dict[str, Any] | None:
    report = shift_input.get("shift_report")
    return report if isinstance(report, dict) and report.get("guns") else None


def sales_by_oil(order_workbook: OrderWorkbook) -> dict[str, float]:
    fuel = effective_fuel(order_workbook).copy()
    fuel["__oil"] = fuel["油号"].map(normalize_oil_name)
    return {str(oil): round(float(group["油量(升)"].astype(float).sum()), 2) for oil, group in fuel.groupby("__oil")}


def classified_customer_rows(shift_input: dict[str, Any], *, meter_volume: float = 0.0) -> tuple[list[dict[str, Any]], dict[str, float], bool]:
    supplement = shift_input.get("classified_sales_supplement") or {}
    source_rows = supplement.get("rows") or []
    rows = []
    # 与保存接口同一规范化规则：任一行无法恢复口径——缺油品、总走字与净销量
    # 同时缺失、或回罐大于总走字产生负净销量——整份记录降级：不部分采用人工行、
    # 不伪造零/负净销量，confirmed=False 使调用方统一回退订单推导预填，且不覆盖
    # 独立回罐来源。
    recoverable = True
    for source in source_rows:
        oil = normalize_oil_name(source.get("oil", "")) or str(source.get("oil") or "").strip()
        if not oil:
            recoverable = False
            continue
        price, returned = round(number(source.get("unit_price")), 2), round(number(source.get("returned")), 2)
        # 客户实际表以“总走字+回罐”为录入基础，净销量=总走字-回罐；
        # 旧记录没有总走字时，才用 回罐+净销量 反推总走字，数值口径不变。
        if source.get("walk_volume") not in (None, ""):
            walk = round(number(source.get("walk_volume")), 2)
            net = round(walk - returned, 2)
        elif source.get("net_volume") not in (None, ""):
            net = round(number(source.get("net_volume")), 2)
            walk = round(net + returned, 2)
        else:
            recoverable = False
            continue
        if net < 0:
            recoverable = False
            continue
        channels = {channel: {"volume": round(number(source.get(field)), 2), "amount": round(number(source.get(field)) * price, 2)} for channel, field in CLASSIFIED_SUPPLEMENT_FIELDS.items()}
        rows.append({"oil": oil, "unit_price": price, "net_volume": net, "returned": returned, "walk_volume": walk, "channel_volume_delta": round(sum(item["volume"] for item in channels.values()) - net, 2), "orders": 0, "channels": channels})
    if not recoverable:
        rows = []
    net, returned = round(sum(row["net_volume"] for row in rows), 2), round(sum(row["returned"] for row in rows), 2)
    totals = {"net_volume": net, "returned": returned, "walk_volume": round(net + returned, 2), "meter_volume": round(meter_volume, 2), "meter_delta": round(meter_volume - net - returned, 2)}
    return rows, totals, bool(source_rows) and recoverable and supplement.get("confirmed", True) is not False


def resolved_returns(shift_input: dict[str, Any]) -> tuple[dict[str, float], bool, str]:
    classified, _, confirmed = classified_customer_rows(shift_input)
    supplement = shift_input.get("return_oil_supplement") or {}
    oil_rows = [row for row in supplement.get("rows") or [] if str(row.get("oil") or "").strip() and row.get("liters") not in (None, "")]
    if confirmed:
        rows, field, source = classified, "returned", "已确认分类收款明细"
    elif oil_rows or supplement.get("confirmed_zero") is True:
        rows, field, source = oil_rows, "liters", "按油品回罐补录"
    else:
        rows, field, source = [row for row in shift_input.get("gun_rows", []) if row.get("returned_liters") not in (None, "")], "returned_liters", "按枪回罐补录"
    gun_oils = {str(row.get("gun_no")): row.get("oil") for row in (shift_report_data(shift_input) or {}).get("guns", [])}
    result: dict[str, float] = {}
    for row in rows:
        oil = normalize_oil_name(row.get("oil") or gun_oils.get(str(row.get("gun_no")), ""))
        result[oil] = round(result.get(oil, 0) + number(row.get(field)), 2)
    resolved = bool(rows) or confirmed or source == "按油品回罐补录"
    if not resolved and shift_input.get("system_shift_report_basis"):
        return {}, True, "系统班报口径，无额外回罐修订"
    return result, resolved, source


def recharge_totals(order_workbook: OrderWorkbook) -> dict[str, float]:
    recharge = effective_recharge(order_workbook.recharge)
    principal = round(sum(number(row.get("实付金额")) for _, row in recharge.iterrows()), 2)
    rebate = round(sum(number(row.get("优惠金额")) for _, row in recharge.iterrows()), 2)
    return {"principal": principal, "rebate": rebate, "credited": round(principal + rebate, 2)}


def report_business_notes(shift_input: dict[str, Any]) -> list[str]:
    notes = list(shift_input.get('report_warnings') or [])
    for label, data in [("交接班", shift_input), ("回罐", shift_input.get("return_oil_supplement") or {}), ("分类收款", shift_input.get("classified_sales_supplement") or {})]:
        for field, title in (("note", "备注"), ("revision_reason", "修订原因")):
            if str(data.get(field) or "").strip():
                notes.append(f"{label}{title}：{str(data[field]).strip()}")
    return notes


def classified_balance_warnings(rows: list[dict[str, Any]]) -> list[str]:
    return [f"分类第{index + 1}行 {row['oil']} 单价{row['unit_price']}：渠道合计与净销量差异 {row['channel_volume_delta']:+.2f} L，确认需记录业务原因。" for index, row in enumerate(rows) if abs(row.get("channel_volume_delta", 0)) > 0.01]


def shift_volume_comparison(shift_input: dict[str, Any], report: dict[str, Any], summary: Any) -> list[list[Any]]:
    gross: dict[str, float] = {}
    for row in report.get("guns", []):
        oil = normalize_oil_name(row.get("oil", "")); gross[oil] = round(gross.get(oil, 0) + number(row.get("volume")), 2)
    returned, has_returns, source = resolved_returns(shift_input)
    orders = {str(item["name"]): number(item.get("volume")) for item in summary.oil_breakdown}
    resolved = has_returns or bool(shift_input.get("system_shift_report_basis"))
    note = (
        "系统班报口径，无额外回罐修订"
        if source == "系统班报口径，无额外回罐修订"
        else f"净销量=原始班报毛走字-回罐修订；来源：{source}"
        if has_returns
        else "回罐未补录，净销量=毛走字"
    )
    def row(label, value, return_value, order):
        net = round(value - return_value, 2)
        return [label, round(value, 2), round(return_value, 2) if resolved else "未补录", net, round(order, 2), round(value - order, 2), round(net - order, 2), note]
    result = [row(oil, gross.get(oil, 0), returned.get(oil, 0), orders.get(oil, 0)) for oil in sorted(set(gross) | set(orders) | set(returned))]
    total = number((report.get("gun_total") or {}).get("volume")) or round(sum(gross.values()), 2)
    result.append(row("合计", total, sum(returned.values()), sum(orders.values())))
    return result


def sales_history_values(shift_input: dict[str, Any], oil: str, current_volume: float, current_tons: float) -> tuple[Any, Any, Any]:
    history = shift_input.get("sales_history") or {}
    previous = (history.get("previous_by_oil") or {}).get(oil, HISTORY_PENDING)
    if history.get("history_incomplete"):
        cumulative = HISTORY_PENDING
    elif history.get("history_available") is False:
        cumulative = 0
    elif "history_available" in history:
        cumulative = (history.get("previous_cumulative_tons_by_oil") or {}).get(oil, 0)
    else:
        cumulative = (history.get("previous_cumulative_tons_by_oil") or {}).get(oil, HISTORY_PENDING)
    previous = HISTORY_PENDING if previous in (None, "") else previous
    cumulative = HISTORY_PENDING if cumulative in (None, "") else cumulative
    return previous, round(current_volume - number(previous), 2) if previous != HISTORY_PENDING else HISTORY_PENDING, round(number(cumulative) + current_tons, 4) if cumulative != HISTORY_PENDING else HISTORY_PENDING


def nearby_price_groups(prices: set[float] | list[float]) -> list[list[float]]:
    groups: list[list[int]] = []
    for price in sorted({int(round(float(price) * 100)) for price in prices if number(price) > 0}):
        if not groups or price - groups[-1][0] > 2: groups.append([price])
        else: groups[-1].append(price)
    return [[price / 100 for price in group] for group in groups]


def _tier_prices(frame: pd.DataFrame) -> pd.Series:
    price = pd.to_numeric(frame[TIER_PRICE_COLUMN], errors="coerce") if TIER_PRICE_COLUMN in frame else pd.Series(float("nan"), index=frame.index)
    return price.fillna(pd.to_numeric(frame[LIST_PRICE_COLUMN], errors="coerce")) if LIST_PRICE_COLUMN in frame else price


def _today_price_tiers(workbook: OrderWorkbook) -> dict[tuple[str, float], dict[str, Any]]:
    fuel = effective_fuel(workbook)
    if fuel.empty or (TIER_PRICE_COLUMN not in fuel and LIST_PRICE_COLUMN not in fuel): return {}
    fuel = fuel.copy(); fuel["__oil"] = fuel["油号"].map(normalize_oil_name); fuel["__volume"] = pd.to_numeric(fuel.get("油量(升)", pd.Series(dtype=float)), errors="coerce").fillna(0); fuel["__price"] = _tier_prices(fuel)
    fuel = fuel[(fuel["__volume"] > 0) & fuel["__price"].notna() & (fuel["__price"] > 0)]
    result: dict[tuple[str, float], dict[str, Any]] = {}
    for (oil, price), group in fuel.groupby(["__oil", "__price"]): result[(str(oil), round(float(price), 2))] = {"volume": round(float(group["__volume"].sum()), 2), "orders": int(len(group))}
    return result


def _history_price_tier_volumes(history_rows: list[dict[str, Any]], current_date: str) -> tuple[dict[tuple[str, float], float], dict[str, float], str | None]:
    values: dict[tuple[str, str, float], float] = {}; dates: set[str] = set()
    for row in history_rows:
        date = row["business_date"]
        if date >= current_date: continue
        status, cancel = str(row.get("order_status") or ""), str(row.get("cancel_status") or "")
        if status and cancel and (status, cancel) != ("已支付", "已消单"): continue
        volume, price = number(row.get("volume")), number(row.get("tier_price"))
        if volume <= 0 or price <= 0: continue
        key = (date, normalize_oil_name(str(row.get("oil") or "")), round(price, 2)); values[key] = values.get(key, 0) + volume; dates.add(date)
    expected = (datetime.strptime(current_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d"); previous_date = expected if expected in dates else None
    previous: dict[tuple[str, float], float] = {}; cumulative: dict[str, float] = {}
    for (date, oil, price), volume in values.items():
        volume = round(volume, 2); cumulative[oil] = round(cumulative.get(oil, 0) + volume, 2)
        if date == previous_date: previous[(oil, price)] = volume
    return previous, cumulative, previous_date


def auto_price_tier_rows(workbook: OrderWorkbook, shift_input: dict[str, Any], density: dict[str, float]) -> list[dict[str, Any]]:
    today = _today_price_tiers(workbook)
    if not today: return []
    date = pd.to_datetime(shift_input.get("business_date"), errors="coerce"); date = report_date(workbook, str(shift_input.get("business_day_boundary") or "06:00")) if pd.isna(date) else date
    previous, cumulative, previous_date = _history_price_tier_volumes(list(shift_input.get("price_tier_history") or []), f"{date:%Y-%m-%d}")
    result = []
    for oil in sorted({oil for oil, _ in today} | {oil for oil, _ in previous}, key=lambda value: (_OIL_SORT.index(value) if value in _OIL_SORT else len(_OIL_SORT), value)):
        prices = {price for name, price in today if name == oil} | {price for name, price in previous if name == oil}; oil_volume = round(sum(today.get((oil, price), {}).get("volume", 0) for price in prices), 2)
        for group in nearby_price_groups(prices):
            items = [(price, today.get((oil, price), {"volume": 0, "orders": 0})) for price in group]; volume = round(sum(number(item["volume"]) for _, item in items), 2)
            representative = max(group, key=lambda price: (number(today.get((oil, price), {}).get("volume")), int(today.get((oil, price), {}).get("orders", 0)), number(previous.get((oil, price))), price))
            old = round(sum(number(previous.get((oil, price))) for price in group), 2) if previous_date else HISTORY_PENDING
            cumulative_tons = (
                HISTORY_PENDING
                if (shift_input.get("sales_history") or {}).get("history_incomplete")
                else round((cumulative.get(oil, 0) + oil_volume) * density.get(oil, .75) / 1000, 4)
            )
            result.append({"oil": oil, "unit_price": representative, "today_volume": volume, "tons": round(volume * density.get(oil, .75) / 1000, 4), "previous_volume": old, "change": round(volume - old, 2) if old != HISTORY_PENDING else HISTORY_PENDING, "traffic_count": sum(int(item["orders"]) for _, item in items), "cumulative_tons": cumulative_tons})
    return result


def shift_price_detail_rows(shift_input: dict[str, Any], density: dict[str, float]) -> list[dict[str, Any]]:
    """Manual quick facts remain missing; preserve source quantity precision."""
    sources = shift_input.get("price_detail_rows", []) or []
    today_by_oil = {}
    def quantity(source):
        raw = source.get("today_volume", source.get("net_volume", source.get("sold_liters")))
        return None if raw in (None, "") else number(raw)
    for source in sources:
        oil = normalize_oil_name(source.get("oil", ""))
        volume = quantity(source)
        today_by_oil[oil] = None if volume is None or (oil in today_by_oil and today_by_oil[oil] is None) else today_by_oil.get(oil, 0) + volume
    history = shift_input.get("sales_history") or {}
    previous_cumulative = history.get("previous_cumulative_tons_by_oil") or {}
    cumulative_by_oil = {
        oil: None if volume is None else HISTORY_PENDING if history.get("history_incomplete")
        else round(number(previous_cumulative.get(oil)) + volume * density.get(oil, .75) / 1000, 4)
        for oil, volume in today_by_oil.items()
    }
    result = []
    for source in sources:
        oil = normalize_oil_name(source.get("oil", ""))
        volume, previous = quantity(source), source.get("previous_volume", HISTORY_PENDING)
        change = round(volume - number(previous), 2) if volume is not None and previous not in ("", None, HISTORY_PENDING) else None
        result.append({"oil":oil,"unit_price":source.get("unit_price",source.get("price")),
                       "today_volume":volume,"tons":round(volume*density.get(oil,.75)/1000,4) if volume is not None else None,
                       "previous_volume":previous,"change":change,"traffic_count":source.get("traffic_count",source.get("orders")),
                       "cumulative_tons":None if 'cumulative_tons' in source and source['cumulative_tons'] in (None, '')
                       else cumulative_by_oil.get(oil,HISTORY_PENDING)})
    return result


def classified_price_detail_rows(workbook: OrderWorkbook, shift_input: dict[str, Any], density: dict[str, float]) -> list[dict[str, Any]]:
    rows, _, confirmed = classified_customer_rows(shift_input)
    if not confirmed: return []
    traffic = {str(item.get("name")): int(item.get("orders", 0)) for item in build_dashboard_summary(workbook).oil_breakdown}
    date = pd.to_datetime(shift_input.get("business_date"), errors="coerce"); date = report_date(workbook, str(shift_input.get("business_day_boundary") or "06:00")) if pd.isna(date) else date
    previous, cumulative, previous_date = _history_price_tier_volumes(list(shift_input.get("price_tier_history") or []), f"{date:%Y-%m-%d}")
    counts: dict[tuple[str, float], int] = {}; by_oil: dict[str, float] = {}
    for item in rows: counts[(item["oil"], item["unit_price"])] = counts.get((item["oil"], item["unit_price"]), 0) + 1; by_oil[item["oil"]] = by_oil.get(item["oil"], 0) + item["net_volume"]
    result = []
    for item in rows:
        oil, price, volume = item["oil"], item["unit_price"], round(item["net_volume"], 2); old = previous[(oil, price)] if previous_date and (oil, price) in previous and counts[(oil, price)] == 1 else HISTORY_PENDING
        cumulative_tons = (
            HISTORY_PENDING
            if (shift_input.get("sales_history") or {}).get("history_incomplete")
            else round((cumulative.get(oil, 0) + by_oil[oil]) * density.get(oil, .75) / 1000, 4)
        )
        result.append({"oil": oil, "unit_price": price, "today_volume": volume, "tons": round(volume * density.get(oil, .75) / 1000, 4), "previous_volume": old, "change": round(volume - old, 2) if old != HISTORY_PENDING else HISTORY_PENDING, "traffic_count": traffic.get(oil, 0), "cumulative_tons": cumulative_tons})
    return result


def price_detail_totals(rows: list[dict[str, Any]], traffic_by_oil: dict[str, int]) -> dict[str, Any]:
    """Return the customer quick-detail totals using one cumulative value per oil."""
    previous_values = [row.get("previous_volume", HISTORY_PENDING) for row in rows]
    change_values = [row.get("change", HISTORY_PENDING) for row in rows]
    cumulative_by_oil: dict[str, Any] = {}
    cumulative_consistent = True
    for row in rows:
        oil = str(row.get("oil", ""))
        value = row.get("cumulative_tons", HISTORY_PENDING)
        if oil in cumulative_by_oil and cumulative_by_oil[oil] != value:
            cumulative_consistent = False
        else:
            cumulative_by_oil[oil] = value

    def total_or_pending(values: list[Any], digits: int) -> Any:
        complete = values and all(value not in ("", None, HISTORY_PENDING) for value in values)
        return round(sum(number(value) for value in values), digits) if complete else HISTORY_PENDING

    return {
        "today_volume": total_or_pending([row.get("today_volume") for row in rows], 2),
        "tons": total_or_pending([row.get("tons") for row in rows], 4),
        "previous_volume": total_or_pending(previous_values, 2),
        "change": total_or_pending(change_values, 2),
        "traffic_count": sum(traffic_by_oil.values()),
        "cumulative_tons": total_or_pending(list(cumulative_by_oil.values()), 4) if cumulative_consistent else HISTORY_PENDING,
    }


def classified_payment_rows(workbook: OrderWorkbook, shift_input: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str], dict[str, float]]:
    """Suggested price/channel rows from orders; used until customer rows confirm them."""
    buckets: dict[tuple[str, float | None], dict[str, Any]] = {}; unknown: dict[str, dict[str, float]] = {}
    fuel = effective_fuel(workbook); prices = _tier_prices(fuel)
    def channel(payment: Any) -> str:
        text = str(payment or "").strip()
        if "现金" in text: return "现金"
        if "储值" in text or "加油卡" in text or "IC卡" in text.upper(): return "IC卡"
        if "微信" in text or "支付宝" in text: return "银行卡"
        return "第三方" if any(name in text for name in ("滴滴", "团油", "抖音", "交行", "北国")) else "其他/待核对"
    for (_, source), raw_price in zip(fuel.iterrows(), prices):
        oil, volume = normalize_oil_name(source.get("油号", "")), number(source.get("油量(升)"))
        if not oil or volume <= 0: continue
        price = round(float(raw_price), 2) if pd.notna(raw_price) and number(raw_price) > 0 else None; payment = channel(source.get("支付方式"))
        item = buckets.setdefault((oil, price), {"oil": oil, "price": price, "volume": 0.0, "orders": 0, "returned": 0.0, "channels": {name: {"volume": 0.0, "amount": 0.0} for name in CLASSIFIED_PAYMENT_CHANNELS}})
        item["volume"] += volume; item["orders"] += 1; item["channels"][payment]["volume"] += volume; item["channels"][payment]["amount"] += number(source.get("实付金额"))
        if payment == "其他/待核对":
            name = str(source.get("支付方式") or "（空白支付方式）").strip(); values = unknown.setdefault(name, {"volume": 0.0, "amount": 0.0}); values["volume"] += volume; values["amount"] += number(source.get("实付金额"))
    prices_by_oil = {str(row.get("oil") or "").strip(): round(number(row.get("machine_price")), 2) for row in (shift_report_data(shift_input) or {}).get("oils", []) if number(row.get("machine_price")) > 0}
    for oil, returned in resolved_returns(shift_input)[0].items():
        if returned > 0: buckets.setdefault((oil, prices_by_oil.get(oil)), {"oil": oil, "price": prices_by_oil.get(oil), "volume": 0.0, "orders": 0, "returned": 0.0, "channels": {name: {"volume": 0.0, "amount": 0.0} for name in CLASSIFIED_PAYMENT_CHANNELS}})["returned"] += returned
    rows = []
    for oil in sorted({key[0] for key in buckets}, key=lambda value: (_OIL_SORT.index(value) if value in _OIL_SORT else len(_OIL_SORT), value)):
        numeric = {price for name, price in buckets if name == oil and price is not None}; groups = [list(group) for group in nearby_price_groups(numeric)] + ([[None]] if (oil, None) in buckets else [])
        for group in groups:
            source = [buckets[(oil, price)] for price in group]; representative = max(source, key=lambda item: (item["volume"], item["orders"], item["price"] or 0))
            channels = {name: {"volume": round(sum(item["channels"][name]["volume"] for item in source), 2), "amount": round(sum(item["channels"][name]["amount"] for item in source), 2)} for name in CLASSIFIED_PAYMENT_CHANNELS}; volume, returned = round(sum(item["volume"] for item in source), 2), round(sum(item["returned"] for item in source), 2)
            rows.append({"oil": oil, "unit_price": representative["price"], "net_volume": volume, "returned": returned, "walk_volume": round(volume + returned, 2), "orders": sum(item["orders"] for item in source), "channels": channels})
    report = shift_report_data(shift_input); meter = round(number(((report or {}).get("gun_total") or {}).get("volume")), 2); net, returned = round(sum(row["net_volume"] for row in rows), 2), round(sum(row["returned"] for row in rows), 2)
    warnings = [f"未知支付方式“{name}”归入其他/待核对：{value['volume']:.2f} 升、{value['amount']:.2f} 元。" for name, value in sorted(unknown.items())]
    if any(row["unit_price"] is None for row in rows): warnings.append("部分有效油品订单缺少可用单价，已保留在“单价待确认”行。")
    return rows, warnings, {"net_volume": net, "returned": returned, "walk_volume": round(net + returned, 2), "meter_volume": meter, "meter_delta": round(meter - net - returned, 2) if report else 0.0}


def price_detail_basis_signature(workbook: OrderWorkbook, shift_input: dict[str, Any]) -> str:
    density = shift_input.get("density") or {"92#": .75, "95#": .75, "0#": .835}
    rows = classified_price_detail_rows(workbook, shift_input, density) or auto_price_tier_rows(workbook, shift_input, density)
    basis = {"rows": rows, "density": density, "orders": sorted((str(key), value) for key, value in _today_price_tiers(workbook).items()), "classified": shift_input.get("classified_sales_supplement"), "history": shift_input.get("sales_history")}
    return hashlib.sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True, default=str).encode()).hexdigest()


def price_detail_freshness(workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    signature = price_detail_basis_signature(workbook, shift_input); stale = bool(shift_input.get("price_detail_rows")) and shift_input.get("price_detail_basis_signature") != signature
    return {"price_detail_basis_signature": signature, "price_detail_stale": stale, "warnings": ["人工快报明细需复核：订单、分类、密度或历史依据已变化（或未保存依据签名的记录）；保留人工值，不自动覆盖。"] if stale else []}


def payment_columns_from_orders(workbook: OrderWorkbook, payment_mapping: dict[str, str] | None = None) -> dict[str, dict[str, float]]:
    channels = ("现金", "本站会员卡消费", "富友收款", "易宝收款", "充值返利", "充值退款", "电汇", "滴滴", "团油", "抖音", "交行", "北国", "其他")
    result = {name: dict.fromkeys(channels, 0.0) for name in ("油品销售", "会员充值", "非油品销售")}; mapping = payment_mapping or {}
    def add(target, row, amount):
        pay, source = str(row.get("支付方式", "")), str(row.get("订单来源", ""))
        if "现金" in pay and "双屏" in source: result[target]["富友收款"] += amount; return
        mapped = next((destination for keyword, destination in sorted(mapping.items(), key=lambda item: len(item[0]), reverse=True) if keyword and keyword in pay), "")
        channel = mapped if mapped in result[target] else "现金" if "现金" in pay else "本站会员卡消费" if "储值卡" in pay else "易宝收款" if ("微信" in pay or "支付宝" in pay) else "电汇" if "对公" in pay else next((name for name in ("滴滴", "团油", "抖音", "交行", "北国") if name in pay), "其他")
        result[target][channel] += amount
    for _, row in effective_fuel(workbook).iterrows(): add("油品销售", row, number(row.get("实付金额")))
    for _, row in workbook.store.iterrows(): add("非油品销售", row, number(row.get("实付金额")))
    for _, row in effective_recharge(workbook.recharge).iterrows(): add("会员充值", row, number(row.get("实付金额"))); result["会员充值"]["充值返利"] += number(row.get("优惠金额"))
    return {key: {name: round(value, 2) for name, value in values.items()} for key, values in result.items()}


def payment_columns_with_review(workbook: OrderWorkbook, payment_mapping: dict[str, str] | None = None, review: dict[str, Any] | None = None) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    columns, review = payment_columns_from_orders(workbook, payment_mapping), review or {}; overridden = []
    for target, cash_field, fuyou_field in (("油品销售", "fuel_cash", "fuel_fuyou"), ("会员充值", "recharge_cash", "recharge_fuyou")):
        cash, fuyou = columns[target]["现金"], columns[target]["富友收款"]
        if review.get("confirmed_without_changes"): columns[target]["现金"], columns[target]["富友收款"] = round(cash + fuyou, 2), 0.0; continue
        for column, field, reference in (("现金", cash_field, cash), ("富友收款", fuyou_field, fuyou)):
            columns[target][column] = reference if review.get(field) in (None, "") else round(number(review[field]), 2)
            if review.get(field) not in (None, ""): overridden.append(f"{target}·{column}")
    if review.get("recharge_refund") not in (None, ""): columns["会员充值"]["充值退款"] = round(number(review["recharge_refund"]), 2); overridden.append("会员充值·充值退款")
    return columns, {"reviewed": bool(review), "confirmed_without_changes": bool(review.get("confirmed_without_changes")), "overridden_fields": overridden}


def store_item_rows(workbook: OrderWorkbook) -> list[dict[str, Any]]:
    rows = []
    for _, row in workbook.store.copy().iterrows():
        order_no = row.get("订单号", ""); order_no = str(int(order_no)) if isinstance(order_no, float) and order_no.is_integer() else str(order_no or "").strip()
        rows.append({"order_no": order_no, "name": row.get("商品名称", ""), "quantity": number(row.get("数量")), "unit_price": row.get("商品单价", "") or "待确认", "payment": row.get("支付方式", ""), "status": row.get("订单状态", ""), "paid": number(row.get("实付金额"))})
    return rows


def return_oil_and_cash_values(workbook: OrderWorkbook, shift_input: dict[str, Any], summary: Any) -> tuple[Any, Any]:
    supplement = shift_input.get("return_oil_supplement") or {}; liters, resolved, _ = resolved_returns(shift_input); prices = {}
    for row in (shift_report_data(shift_input) or {}).get("oils", []):
        if number(row.get("machine_price")) > 0: prices[str(row.get("oil") or "").strip()] = number(row["machine_price"])
    for item in summary.oil_breakdown:
        if item["name"] not in prices and number(item.get("volume")) > 0: prices[item["name"]] = round(number(item.get("amount")) / number(item["volume"]), 4)
    amount: Any = 0.0 if shift_input.get("system_shift_report_basis") else "待录入"
    if liters and all(oil in prices for oil in liters): amount = round(sum(liters * prices[oil] for oil, liters in liters.items()), 2)
    classified, _, confirmed = classified_customer_rows(shift_input)
    if confirmed: amount = round(sum(round(row["returned"] * row["unit_price"], 2) for row in classified), 2)
    elif resolved and not liters: amount = 0.0
    cash = supplement.get("cash_actual"); cash = shift_input.get("cash_actual") if cash in (None, "") else cash
    return amount, "待录入" if cash in (None, "") else number(cash)


def handover_gun_rows(shift_input: dict[str, Any]) -> tuple[list[dict[str, Any]], list[str]]:
    """Resolve imported meters and saved revisions for report output."""
    from .shift import calculate_gun_rows
    shift_report = shift_report_data(shift_input)
    if shift_report:
        gun_warnings = [
            f"{row.get('gun_no')}号枪漏传油量 {row.get('missed_volume')} 升，请核对油机采集。"
            for row in shift_report.get("guns", []) if number(row.get("missed_volume")) > 0
        ]
        gun_rows = []
        saved_guns = {
            int(item["gun_no"]): item
            for item in shift_input.get("gun_rows", [])
            if item.get("gun_no") is not None
        }
        for row in shift_report.get("guns", []):
            gun_no = row.get("gun_no")
            saved = saved_guns.get(int(gun_no), {}) if gun_no is not None else {}
            gun_label = f"{gun_no or '未知'}号枪"
            oil = saved.get("oil") or row.get("oil")
            start = saved.get("start_meter") if saved.get("start_meter") not in (None, "") else row.get("start_volume")
            end = saved.get("end_meter") if saved.get("end_meter") not in (None, "") else row.get("end_volume")
            start_number = report_number(start, f"{gun_label}接班字码", gun_warnings)
            end_number = report_number(end, f"{gun_label}交班字码", gun_warnings)
            gun_rows.append({
                "oil": oil,
                "gun_no": gun_no,
                "price": report_number(row.get("price"), f"{gun_label}油价", gun_warnings),
                "start_meter": start_number,
                "end_meter": end_number,
                "walk_liters": round(number(end_number) - number(start_number), 2),
            })
    else:
        gun_rows, gun_warnings = calculate_gun_rows(shift_input.get("gun_rows", []))
    return gun_rows, gun_warnings


def classified_report_data(workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    """Choose confirmed, draft or inferred rows once for every report format."""
    suggested, warnings, suggested_totals = classified_payment_rows(workbook, shift_input)
    customer, customer_totals, confirmed = classified_customer_rows(
        shift_input, meter_volume=suggested_totals["meter_volume"],
    )
    draft = bool(customer) and not confirmed
    return {"suggested": suggested, "suggested_totals": suggested_totals,
            "customer": customer, "confirmed": confirmed, "draft": draft,
            "rows": customer if confirmed or draft else suggested,
            "totals": customer_totals if confirmed or draft else suggested_totals,
            "warnings": warnings}


def classified_channel_totals(rows: list[dict[str, Any]], *, derive_amounts: bool) -> tuple[list[float], list[float]]:
    volumes = [round(sum(row["channels"][name]["volume"] for row in rows), 2)
               for name in CLASSIFIED_PAYMENT_CHANNELS]
    amounts = [round(sum(round(row["channels"][name]["volume"] * (row["unit_price"] or 0), 2)
                        if derive_amounts else row["channels"][name]["amount"] for row in rows), 2)
               for name in CLASSIFIED_PAYMENT_CHANNELS]
    return volumes, amounts


def handover_gun_totals(walk_values: list[Any], shift_input: dict[str, Any]) -> dict[str, float]:
    report = shift_report_data(shift_input) or {}
    original = number((report.get("gun_total") or {}).get("volume"))
    revised = round(sum(number(value) for value in walk_values), 2)
    return {"original_volume": original, "revised_volume": revised,
            "revision_delta": round(revised - original, 2)}
