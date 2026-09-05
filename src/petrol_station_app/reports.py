from __future__ import annotations

from datetime import datetime, timedelta
import math
from pathlib import Path
import re
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .analytics import build_dashboard_summary, effective_recharge, normalize_oil_name
from .business_days import business_date_for
from .models import OrderWorkbook
from .shift import calculate_gun_rows, calculate_tank_rows
from .storage import fuel_price_tier_history, station_settings
from .supplement_requirements import shift_report_cash_sales_amount


GREEN = "FF0F6B3D"
HISTORY_PENDING = "\u5f85\u5bfc\u5165\u5386\u53f2"
DARK_GREEN = "FF0B3F2D"
LIGHT_GREEN = "FFEAF6EF"
PALE_GREEN = "FFF7FBF9"
PALE_YELLOW = "FFFFF5DD"
PEACH = "FFF7C7A8"
WHITE = "FFFFFFFF"
RED = "FFD92D20"
MUTED = "FF66736E"

TITLE_FILL = PatternFill("solid", fgColor=GREEN)
SECTION_FILL = PatternFill("solid", fgColor=DARK_GREEN)
HEADER_FILL = PatternFill("solid", fgColor=LIGHT_GREEN)
CARD_FILL = PatternFill("solid", fgColor=PALE_GREEN)
INPUT_FILL = PatternFill("solid", fgColor=PALE_YELLOW)
TOTAL_FILL = PatternFill("solid", fgColor=PEACH)
NOTE_FILL = PatternFill("solid", fgColor="FFFFF9EB")

TITLE_FONT = Font(name="Microsoft YaHei", color=WHITE, bold=True, size=16)
SECTION_FONT = Font(name="Microsoft YaHei", color=WHITE, bold=True, size=12)
HEADER_FONT = Font(name="Microsoft YaHei", bold=True, size=12)
BODY_FONT = Font(name="Microsoft YaHei", size=12)
SMALL_FONT = Font(name="Microsoft YaHei", color=MUTED, size=11)

MONEY_FORMAT = '#,##0.00'
VOLUME_FORMAT = '#,##0.00'
COUNT_FORMAT = '#,##0'
PERCENT_FORMAT = '0.00%'
TEXT_FORMAT = '@'
EXCEL_ERROR_VALUES = {
    "#DIV/0!", "#N/A", "#NAME?", "#NULL!", "#NUM!", "#REF!", "#VALUE!",
}

BORDER_SIDE = Side(style="thin", color="C9D7D0")
BORDER = Border(left=BORDER_SIDE, right=BORDER_SIDE, top=BORDER_SIDE, bottom=BORDER_SIDE)


def _num(value: Any) -> float:
    try:
        if value in ("", None):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _report_number(value: Any, context: str, warnings: list[str]) -> Any:
    """Keep imported report numbers numeric and quarantine Excel errors/formulas."""
    if value in (None, ""):
        return "待核对"
    if isinstance(value, bool):
        warnings.append(f"{context}数据“{value}”不是有效数值，已标记待核对。")
        return "待核对"
    if isinstance(value, (int, float)):
        numeric = float(value)
        if math.isfinite(numeric):
            return value
        warnings.append(f"{context}数值无效，已标记待核对。")
        return "待核对"

    text = str(value).strip()
    if text.upper() in EXCEL_ERROR_VALUES or text.startswith("="):
        warnings.append(f"{context}来源值“{text}”为 Excel 错误或公式，已标记待核对。")
        return "待核对"
    try:
        numeric = float(text.replace(",", ""))
    except ValueError:
        warnings.append(f"{context}来源值“{text}”不是有效数值，已标记待核对。")
        return "待核对"
    if not math.isfinite(numeric):
        warnings.append(f"{context}数值无效，已标记待核对。")
        return "待核对"
    return numeric


def _pending_supplement_rows(shift_input: dict[str, Any]) -> list[list[str]]:
    if "supplement_requirements" not in shift_input:
        return [
            ["交接班销量", "来自油枪走字", "影响销售日报合计和交接班表"],
            ["回罐油", "来自交接班录入", "影响收款明细备注和油品销售差异"],
            ["交班现金", "来自员工录入", "影响现金核对"],
            ["非油品销售金额", "来自便利店现金收款或积分折算规则", "订单文件无法可靠折算时需要确认"],
        ]
    requirements = shift_input.get("supplement_requirements") or []
    rows = [
        [str(item.get("label") or item.get("key") or "待补充项目"), str(item.get("source_label") or "文件未提供"), str(item.get("impact") or "影响相关报表字段")]
        for item in requirements
        if item.get("status") == "missing"
    ]
    return rows or [["补充信息已完整", "订单明细 / 综合班报 / 已保存补充", "当前报表所需补充信息已完整"]]


def _report_date(order_workbook: OrderWorkbook) -> datetime:
    boundary = station_settings()["business_day_boundary"]
    for frame in (order_workbook.fuel, order_workbook.recharge, order_workbook.store):
        if "支付时间" in frame.columns:
            dates = pd.to_datetime(frame["支付时间"], errors="coerce").dropna()
            if not dates.empty:
                earliest = min(business_date_for(value, boundary) for value in dates)
                return pd.to_datetime(earliest).to_pydatetime()
    return datetime.now()


def _date_text(order_workbook: OrderWorkbook, business_date: str | None = None) -> str:
    dt = pd.to_datetime(business_date, errors="coerce") if business_date else _report_date(order_workbook)
    if pd.isna(dt):
        dt = _report_date(order_workbook)
    return f"{dt.year}年{dt.month}月{dt.day}日"


def _report_filename(report_name: str, order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> str:
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站").strip()
    station_name = re.sub(r'[\\/:*?"<>|]+', "_", station_name) or "盈曦建北加油站"
    business_date = pd.to_datetime(shift_input.get("business_date"), errors="coerce")
    if pd.isna(business_date):
        business_date = _report_date(order_workbook)
    return f"{report_name}_{station_name}_{business_date:%Y-%m-%d}.xlsx"


def _title(ws, text: str, width: int) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=width)
    cell = ws.cell(1, 1, text)
    cell.fill = TITLE_FILL
    cell.font = TITLE_FONT
    cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 36


def _section(ws, row: int, text: str, start_col: int, end_col: int) -> None:
    ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
    cell = ws.cell(row, start_col, text)
    cell.fill = SECTION_FILL
    cell.font = SECTION_FONT
    cell.alignment = Alignment(horizontal="left", vertical="center")
    ws.row_dimensions[row].height = 28


def _header_row(ws, row: int, values: list[str], start_col: int = 1) -> None:
    for offset, value in enumerate(values):
        cell = ws.cell(row, start_col + offset, value)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.border = BORDER
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 32


def _style_table(ws, min_row: int, max_row: int, min_col: int, max_col: int) -> None:
    for row in ws.iter_rows(min_row=min_row, max_row=max_row, min_col=min_col, max_col=max_col):
        for cell in row:
            cell.font = BODY_FONT
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            if isinstance(cell.value, (int, float)):
                cell.number_format = MONEY_FORMAT
    for row_idx in range(min_row, max_row + 1):
        ws.row_dimensions[row_idx].height = 34


def _set_widths(ws, widths: dict[str, float]) -> None:
    for col, width in widths.items():
        ws.column_dimensions[col].width = width


def _summary_card(ws, row: int, start_col: int, width: int, label: str, value: Any, number_format: str = MONEY_FORMAT) -> None:
    end_col = start_col + width - 1
    ws.merge_cells(start_row=row, start_column=start_col, end_row=row, end_column=end_col)
    ws.merge_cells(start_row=row + 1, start_column=start_col, end_row=row + 2, end_column=end_col)
    label_cell = ws.cell(row, start_col, label)
    value_cell = ws.cell(row + 1, start_col, value)
    label_cell.fill = HEADER_FILL
    label_cell.font = HEADER_FONT
    value_cell.fill = CARD_FILL
    value_cell.font = Font(name="Microsoft YaHei", bold=True, size=18, color=DARK_GREEN)
    value_cell.number_format = number_format
    for r in range(row, row + 3):
        ws.row_dimensions[r].height = 28 if r == row else 34
        for c in range(start_col, end_col + 1):
            ws.cell(r, c).border = BORDER
            ws.cell(r, c).alignment = Alignment(horizontal="center", vertical="center")


def _finish_sheet(ws, landscape: bool = True) -> None:
    ws.sheet_view.showGridLines = False
    ws.page_margins.left = 0.25
    ws.page_margins.right = 0.25
    ws.page_margins.top = 0.45
    ws.page_margins.bottom = 0.45
    ws.page_setup.orientation = "landscape" if landscape else "portrait"
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _sanitize_workbook(workbook: Workbook) -> None:
    for ws in workbook.worksheets:
        ws.freeze_panes = None
        ws.auto_filter.ref = None
        for dimension in ws.row_dimensions.values():
            dimension.hidden = False
            dimension.outlineLevel = 0
            dimension.collapsed = False
        for dimension in ws.column_dimensions.values():
            dimension.hidden = False
            dimension.outlineLevel = 0
            dimension.collapsed = False


def _save(workbook: Workbook, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    _sanitize_workbook(workbook)
    workbook.save(path)
    return path


def _effective_fuel(order_workbook: OrderWorkbook):
    fuel = order_workbook.fuel.copy()
    if {"订单状态", "消单状态"}.issubset(fuel.columns):
        fuel = fuel[(fuel["订单状态"] == "已支付") & (fuel["消单状态"] == "已消单")].copy()
    return fuel


def _sales_by_oil(order_workbook: OrderWorkbook) -> dict[str, float]:
    fuel = _effective_fuel(order_workbook)
    fuel["__oil"] = fuel["油号"].map(normalize_oil_name)
    return {
        str(oil): round(float(group["油量(升)"].astype(float).sum()), 2)
        for oil, group in fuel.groupby("__oil")
    }


def _resolved_returns(shift_input: dict[str, Any]) -> tuple[dict[str, float], bool, str]:
    classified, _, confirmed = _classified_customer_rows(shift_input)
    supplement = shift_input.get("return_oil_supplement") or {}
    oil_rows = [row for row in supplement.get("rows") or []
                if str(row.get("oil") or "").strip() and row.get("liters") not in (None, "")]
    # API supplies {} when absent. Only explicit facts (including a zero-liter row)
    # or an explicit no-return confirmation may take precedence over legacy guns.
    confirmed_zero = supplement.get("confirmed_zero") is True
    if confirmed:
        rows, field, source = classified, "returned", "已确认分类收款明细"
    elif oil_rows or confirmed_zero:
        rows = oil_rows
        field, source = "liters", "按油品回罐补录"
    else:
        rows = [row for row in shift_input.get("gun_rows", []) if row.get("returned_liters") not in (None, "")]
        field, source = "returned_liters", "按枪回罐补录"
    result: dict[str, float] = {}
    gun_oils = {str(row.get("gun_no")): row.get("oil") for row in (_shift_report_data(shift_input) or {}).get("guns", [])}
    for row in rows:
        oil = normalize_oil_name(row.get("oil") or gun_oils.get(str(row.get("gun_no")), ""))
        result[oil] = round(result.get(oil, 0.0) + _num(row.get(field)), 2)
    return result, bool(rows) or confirmed or source == "按油品回罐补录", source


def recharge_totals(order_workbook: OrderWorkbook) -> dict[str, float]:
    recharge = effective_recharge(order_workbook.recharge)
    principal = round(sum(_num(row.get("实付金额")) for _, row in recharge.iterrows()), 2)
    rebate = round(sum(_num(row.get("优惠金额")) for _, row in recharge.iterrows()), 2)
    return {"principal": principal, "rebate": rebate, "credited": round(principal + rebate, 2)}


def report_business_notes(shift_input: dict[str, Any]) -> list[str]:
    notes = []
    for label, data in [("交接班", shift_input), ("回罐", shift_input.get("return_oil_supplement") or {}), ("分类收款", shift_input.get("classified_sales_supplement") or {})]:
        for field, title in (("note", "备注"), ("revision_reason", "修订原因")):
            if str(data.get(field) or "").strip():
                notes.append(f"{label}{title}：{str(data[field]).strip()}")
    return notes


def classified_balance_warnings(rows: list[dict[str, Any]]) -> list[str]:
    return [f"分类第{index + 1}行 {row['oil']} 单价{row['unit_price']}：渠道合计与净销量差异 {row['channel_volume_delta']:+.2f} L，确认需记录业务原因。"
            for index, row in enumerate(rows) if abs(row.get("channel_volume_delta", 0)) > 0.01]


def _shift_volume_comparison(shift_input: dict[str, Any], shift_report: dict[str, Any], summary: Any) -> list[list[Any]]:
    """Build per-oil 口径对照 rows: 油机毛走字 / 回罐补录 / 净销量 / 订单口径."""
    guns = shift_report.get("guns", [])
    gross_by_oil: dict[str, float] = {}
    gun_oil: dict[int, str] = {}
    for row in guns:
        oil = normalize_oil_name(row.get("oil", ""))
        gross_by_oil[oil] = round(gross_by_oil.get(oil, 0.0) + _num(row.get("volume")), 2)
        if row.get("gun_no") is not None:
            gun_oil[int(row["gun_no"])] = oil

    returned_by_oil, has_returned, return_source = _resolved_returns(shift_input)

    order_by_oil = {str(item["name"]): _num(item.get("volume")) for item in summary.oil_breakdown}
    system_basis = bool(shift_input.get("system_shift_report_basis"))
    return_resolved = has_returned or system_basis
    note = (
        f"净销量=原始班报毛走字-回罐修订；来源：{return_source}"
        if has_returned
        else "系统班报口径，无额外回罐修订"
        if system_basis
        else "回罐未补录，净销量=毛走字"
    )

    def comparison_row(label: str, gross: float, returned: float, order: float) -> list[Any]:
        net = round(gross - returned, 2)
        return [
            label,
            round(gross, 2),
            round(returned, 2) if return_resolved else "未补录",
            net,
            round(order, 2),
            round(gross - order, 2),
            round(net - order, 2),
            note,
        ]

    rows = [
        comparison_row(oil, gross_by_oil.get(oil, 0.0), returned_by_oil.get(oil, 0.0), order_by_oil.get(oil, 0.0))
        for oil in sorted(set(gross_by_oil) | set(order_by_oil) | set(returned_by_oil))
    ]
    total_gross = _num((shift_report.get("gun_total") or {}).get("volume")) or round(sum(gross_by_oil.values()), 2)
    rows.append(
        comparison_row("合计", total_gross, sum(returned_by_oil.values()), sum(order_by_oil.values()))
    )
    return rows


def _sales_history_values(shift_input: dict[str, Any], oil: str, current_volume: float, current_tons: float) -> tuple[Any, Any, Any]:
    history = shift_input.get("sales_history") or {}
    previous_by_oil = history.get("previous_by_oil") or {}
    cumulative_by_oil = history.get("previous_cumulative_tons_by_oil") or {}
    previous = previous_by_oil.get(oil, HISTORY_PENDING)
    prior_cumulative = cumulative_by_oil.get(oil, HISTORY_PENDING)
    if previous in (None, ""):
        previous = HISTORY_PENDING
    if prior_cumulative in (None, ""):
        prior_cumulative = HISTORY_PENDING
    change = round(current_volume - _num(previous), 2) if previous != HISTORY_PENDING else HISTORY_PENDING
    cumulative = round(_num(prior_cumulative) + current_tons, 4) if prior_cumulative != HISTORY_PENDING else HISTORY_PENDING
    return previous, change, cumulative


TIER_PRICE_COLUMN = "本次优惠价(元/升)"
LIST_PRICE_COLUMN = "挂牌价(元/升)"

_OIL_SORT_PREFERENCE = ["92#", "95#", "98#", "0#", "-10#"]
NEARBY_PRICE_CENTS = 2


def _nearby_price_groups(prices: set[float] | list[float]) -> list[list[float]]:
    """Group cent prices without allowing adjacency chains beyond two cents."""
    cents = sorted({int(round(float(price) * 100)) for price in prices if _num(price) > 0})
    groups: list[list[int]] = []
    for price in cents:
        if not groups or price - groups[-1][0] > NEARBY_PRICE_CENTS:
            groups.append([price])
        else:
            groups[-1].append(price)
    return [[price / 100 for price in group] for group in groups]


def _oil_sort_key(oil: str) -> tuple[int, str]:
    return (_OIL_SORT_PREFERENCE.index(oil) if oil in _OIL_SORT_PREFERENCE else len(_OIL_SORT_PREFERENCE), oil)


def _tier_price_series(frame: pd.DataFrame) -> pd.Series:
    """档位价：优先本次优惠价，缺失时回退挂牌价。"""
    price = pd.Series(float("nan"), index=frame.index)
    if TIER_PRICE_COLUMN in frame:
        price = pd.to_numeric(frame[TIER_PRICE_COLUMN], errors="coerce")
    if LIST_PRICE_COLUMN in frame:
        price = price.fillna(pd.to_numeric(frame[LIST_PRICE_COLUMN], errors="coerce"))
    return price


def _valid_fuel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """与 build_dashboard_summary 相同的有效油品订单过滤口径。"""
    if {"订单状态", "消单状态"}.issubset(frame.columns):
        return frame[(frame["订单状态"] == "已支付") & (frame["消单状态"] == "已消单")].copy()
    return frame.copy()


def _today_price_tiers(order_workbook: OrderWorkbook) -> dict[tuple[str, float], dict[str, Any]]:
    """当日订单按 油品×档位价 聚合：返回 {(oil, price): {"volume": 升, "orders": 单数}}。"""
    fuel = order_workbook.fuel
    if fuel.empty or (TIER_PRICE_COLUMN not in fuel.columns and LIST_PRICE_COLUMN not in fuel.columns):
        return {}
    fuel = _valid_fuel_frame(fuel)
    if fuel.empty:
        return {}
    fuel["__oil"] = fuel["油号"].map(normalize_oil_name) if "油号" in fuel else "未知油品"
    fuel["__volume"] = pd.to_numeric(fuel.get("油量(升)", pd.Series(dtype=float)), errors="coerce").fillna(0)
    fuel["__price"] = _tier_price_series(fuel)
    fuel = fuel[(fuel["__volume"] > 0) & fuel["__price"].notna() & (fuel["__price"] > 0)]
    tiers: dict[tuple[str, float], dict[str, Any]] = {}
    for (oil, price), group in fuel.groupby(["__oil", "__price"]):
        key = (str(oil), round(float(price), 2))
        bucket = tiers.setdefault(key, {"volume": 0.0, "orders": 0})
        bucket["volume"] = round(bucket["volume"] + float(group["__volume"].sum()), 2)
        bucket["orders"] += int(len(group))
    return tiers


def _history_price_tier_volumes(
    station_name: str, current_date: str
) -> tuple[dict[tuple[str, float], float], dict[str, float], str | None]:
    """已导入历史（不含当日）：返回 (紧邻前一日各档位升数, 各油品历史累计升数, 紧邻前一日)。

    紧邻前一日（当前日期减一天）未导入时为 None，不得拿更早业务日冒充前日；
    累计升数仍统计全部更早历史，口径不受影响。"""
    by_key: dict[tuple[str, str, float], float] = {}
    dates: set[str] = set()
    for row in fuel_price_tier_history(station_name):
        date = row["business_date"]
        if date >= current_date:
            continue
        status, cancel = str(row.get("order_status") or ""), str(row.get("cancel_status") or "")
        if status and cancel and not (status == "已支付" and cancel == "已消单"):
            continue
        volume = _num(row.get("volume"))
        price = _num(row.get("tier_price"))
        if volume <= 0 or price <= 0:
            continue
        oil = normalize_oil_name(str(row.get("oil") or ""))
        key = (date, oil, round(price, 2))
        # 先累计原始值，最后再保留两位小数；逐行四舍五入会随订单数放大误差
        by_key[key] = by_key.get(key, 0.0) + volume
        dates.add(date)
    # 前日 = 紧邻的前一自然业务日；该日未导入时不得拿更早日期冒充前日
    expected_previous = (datetime.strptime(current_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    previous_date = expected_previous if expected_previous in dates else None
    previous: dict[tuple[str, float], float] = {}
    cumulative: dict[str, float] = {}
    for (date, oil, price), volume in by_key.items():
        volume = round(volume, 2)
        cumulative[oil] = round(cumulative.get(oil, 0.0) + volume, 2)
        if date == previous_date:
            previous[(oil, price)] = volume
    return previous, cumulative, previous_date


def _auto_price_tier_rows(
    order_workbook: OrderWorkbook, shift_input: dict[str, Any], density: dict[str, float]
) -> list[dict[str, Any]]:
    """客户版快报明细：油品×单价档位，含前日同价、增减与累计吨数（按已导入历史）。"""
    today = _today_price_tiers(order_workbook)
    if not today:
        return []
    business_date = pd.to_datetime(shift_input.get("business_date"), errors="coerce")
    if pd.isna(business_date):
        business_date = _report_date(order_workbook)
    current_date = f"{business_date:%Y-%m-%d}"
    station = str(shift_input.get("station_name") or "盈曦建北加油站")
    previous, cumulative_history, previous_date = _history_price_tier_volumes(station, current_date)

    rows: list[dict[str, Any]] = []
    oils = sorted({oil for oil, _ in today} | {oil for oil, _ in previous}, key=_oil_sort_key)
    for oil in oils:
        prices = {price for o, price in today if o == oil} | {price for o, price in previous if o == oil}
        oil_today_volume = round(sum(today.get((oil, price), {}).get("volume", 0.0) for price in prices), 2)
        cumulative_tons: Any = round(
            (cumulative_history.get(oil, 0.0) + oil_today_volume) * density.get(oil, 0.75) / 1000, 4
        )
        for group in _nearby_price_groups(prices):
            today_items = [(price, today.get((oil, price), {"volume": 0.0, "orders": 0})) for price in group]
            volume = round(sum(_num(info["volume"]) for _, info in today_items), 2)
            orders = sum(int(info["orders"]) for _, info in today_items)
            representative = max(
                group,
                key=lambda price: (
                    _num(today.get((oil, price), {}).get("volume")),
                    int(today.get((oil, price), {}).get("orders", 0)),
                    _num(previous.get((oil, price))),
                    price,
                ),
            )
            if previous_date:
                prev_value: Any = round(sum(_num(previous.get((oil, price))) for price in group), 2)
                change: Any = round(volume - prev_value, 2)
            else:
                prev_value = HISTORY_PENDING
                change = HISTORY_PENDING
            rows.append(
                {
                    "oil": oil,
                    "unit_price": representative,
                    "today_volume": volume,
                    "tons": round(volume * density.get(oil, 0.75) / 1000, 4),
                    "previous_volume": prev_value,
                    "change": change,
                    "traffic_count": orders,
                    "cumulative_tons": cumulative_tons,
                }
            )
    return rows


def _shift_price_detail_rows(shift_input: dict[str, Any], density: dict[str, float]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for source in shift_input.get("price_detail_rows", []) or []:
        oil = normalize_oil_name(source.get("oil", ""))
        price = source.get("unit_price", source.get("price", ""))
        volume = _num(source.get("today_volume", source.get("net_volume", source.get("sold_liters"))))
        previous = source.get("previous_volume", "待导入历史")
        change: Any = "待导入历史"
        if previous not in ("", None, "待导入历史"):
            change = round(volume - _num(previous), 2)
        elif source.get("change") not in ("", None):
            change = source.get("change")
        rows.append(
            {
                "oil": oil,
                "unit_price": price,
                "today_volume": round(volume, 2),
                "tons": round(volume * density.get(oil, 0.75) / 1000, 4),
                "previous_volume": previous,
                "change": change,
                "traffic_count": source.get("traffic_count", source.get("orders", "")),
                "cumulative_tons": source.get("cumulative_tons", "待导入历史"),
            }
        )
    return rows


CLASSIFIED_PAYMENT_CHANNELS = ("现金", "IC卡", "银行卡", "第三方", "其他/待核对")
CLASSIFIED_SUPPLEMENT_FIELDS = {
    "现金": "cash",
    "IC卡": "ic_card",
    "银行卡": "bank_card",
    "第三方": "third_party",
    "其他/待核对": "other",
}


def _classified_payment_channel(payment: Any) -> str:
    text = str(payment or "").strip()
    if "现金" in text:
        return "现金"
    if "储值" in text or "加油卡" in text or "IC卡" in text.upper():
        return "IC卡"
    if "微信" in text or "支付宝" in text:
        return "银行卡"
    if any(name in text for name in ("滴滴", "团油", "抖音", "交行", "北国")):
        return "第三方"
    return "其他/待核对"


def _classified_payment_rows(
    order_workbook: OrderWorkbook, shift_input: dict[str, Any]
) -> tuple[list[dict[str, Any]], list[str], dict[str, float]]:
    """Build per-oil nearby-price rows while preserving actual volume and paid amounts."""
    buckets: dict[tuple[str, float | None], dict[str, Any]] = {}
    unknown: dict[str, dict[str, float]] = {}
    fuel = _effective_fuel(order_workbook)
    prices = _tier_price_series(fuel)
    for (_index, source), raw_price in zip(fuel.iterrows(), prices):
        oil = normalize_oil_name(source.get("油号", ""))
        volume = _num(source.get("油量(升)"))
        if not oil or volume <= 0:
            continue
        price = round(float(raw_price), 2) if pd.notna(raw_price) and _num(raw_price) > 0 else None
        channel = _classified_payment_channel(source.get("支付方式"))
        bucket = buckets.setdefault(
            (oil, price),
            {
                "oil": oil,
                "price": price,
                "volume": 0.0,
                "orders": 0,
                "returned": 0.0,
                "channels": {name: {"volume": 0.0, "amount": 0.0} for name in CLASSIFIED_PAYMENT_CHANNELS},
            },
        )
        bucket["volume"] += volume
        bucket["orders"] += 1
        bucket["channels"][channel]["volume"] += volume
        bucket["channels"][channel]["amount"] += _num(source.get("实付金额"))
        if channel == "其他/待核对":
            payment = str(source.get("支付方式") or "（空白支付方式）").strip()
            item = unknown.setdefault(payment, {"volume": 0.0, "amount": 0.0})
            item["volume"] += volume
            item["amount"] += _num(source.get("实付金额"))

    returned_by_oil, _, _ = _resolved_returns(shift_input)
    machine_price_by_oil = {
        str(row.get("oil") or "").strip(): round(_num(row.get("machine_price")), 2)
        for row in ((_shift_report_data(shift_input) or {}).get("oils") or [])
        if _num(row.get("machine_price")) > 0
    }
    for oil, returned in returned_by_oil.items():
        if returned <= 0:
            continue
        price = machine_price_by_oil.get(oil)
        bucket = buckets.setdefault(
            (oil, price),
            {
                "oil": oil,
                "price": price,
                "volume": 0.0,
                "orders": 0,
                "returned": 0.0,
                "channels": {name: {"volume": 0.0, "amount": 0.0} for name in CLASSIFIED_PAYMENT_CHANNELS},
            },
        )
        bucket["returned"] += returned

    rows: list[dict[str, Any]] = []
    oils = sorted({oil for oil, _ in buckets}, key=_oil_sort_key)
    for oil in oils:
        numeric = {price for bucket_oil, price in buckets if bucket_oil == oil and price is not None}
        groups: list[list[float | None]] = [list(group) for group in _nearby_price_groups(numeric)]
        if (oil, None) in buckets:
            groups.append([None])
        for group in groups:
            sources = [buckets[(oil, price)] for price in group]
            representative_source = max(
                sources,
                key=lambda item: (item["volume"], item["orders"], item["price"] or 0),
            )
            channels = {
                name: {
                    "volume": round(sum(item["channels"][name]["volume"] for item in sources), 2),
                    "amount": round(sum(item["channels"][name]["amount"] for item in sources), 2),
                }
                for name in CLASSIFIED_PAYMENT_CHANNELS
            }
            volume = round(sum(item["volume"] for item in sources), 2)
            returned = round(sum(item["returned"] for item in sources), 2)
            rows.append({
                "oil": oil,
                "unit_price": representative_source["price"],
                "net_volume": volume,
                "returned": returned,
                "walk_volume": round(volume + returned, 2),
                "orders": sum(item["orders"] for item in sources),
                "channels": channels,
            })

    warnings = [
        f"未知支付方式“{name}”归入其他/待核对：{values['volume']:.2f} 升、{values['amount']:.2f} 元。"
        for name, values in sorted(unknown.items())
    ]
    if any(row["unit_price"] is None for row in rows):
        warnings.append("部分有效油品订单缺少可用单价，已保留在“单价待确认”行。")
    shift_report = _shift_report_data(shift_input)
    meter = round(_num(((shift_report or {}).get("gun_total") or {}).get("volume")), 2)
    net = round(sum(row["net_volume"] for row in rows), 2)
    returned = round(sum(row["returned"] for row in rows), 2)
    totals = {
        "net_volume": net,
        "returned": returned,
        "walk_volume": round(net + returned, 2),
        "meter_volume": meter,
        "meter_delta": round(meter - net - returned, 2) if shift_report else 0.0,
    }
    return rows, warnings, totals


def _classified_customer_rows(
    shift_input: dict[str, Any], *, meter_volume: float = 0.0
) -> tuple[list[dict[str, Any]], dict[str, float], bool]:
    """Return the customer-confirmed classified caliber with derived totals.

    The supplement stores only facts the customer can actually confirm: oil,
    unit price, returned volume and channel volumes.  Net/walk volumes and
    channel amounts are always derived here so preview and Excel cannot drift.
    """
    supplement = shift_input.get("classified_sales_supplement") or {}
    source_rows = supplement.get("rows") or []
    rows: list[dict[str, Any]] = []
    for source in source_rows:
        oil = normalize_oil_name(source.get("oil", "")) or str(source.get("oil") or "").strip()
        if not oil:
            continue
        unit_price = round(_num(source.get("unit_price")), 2)
        returned = round(_num(source.get("returned")), 2)
        if source.get("net_volume") in (None, ""):
            walk_volume = round(_num(source.get("walk_volume")), 2)
            net = round(walk_volume - returned, 2)
        else:
            net = round(_num(source.get("net_volume")), 2)
            walk_volume = round(returned + net, 2)
        channels: dict[str, dict[str, float]] = {}
        for channel, field in CLASSIFIED_SUPPLEMENT_FIELDS.items():
            volume = round(_num(source.get(field)), 2)
            channels[channel] = {
                "volume": volume,
                "amount": round(volume * unit_price, 2),
            }
        rows.append({
            "oil": oil,
            "unit_price": unit_price,
            "net_volume": net,
            "returned": returned,
            "walk_volume": walk_volume,
            "channel_volume_delta": round(sum(item["volume"] for item in channels.values()) - net, 2),
            "orders": 0,
            "channels": channels,
        })
    net = round(sum(row["net_volume"] for row in rows), 2)
    returned = round(sum(row["returned"] for row in rows), 2)
    walk = round(net + returned, 2)
    totals = {
        "net_volume": net,
        "returned": returned,
        "walk_volume": walk,
        "meter_volume": round(meter_volume, 2),
        "meter_delta": round(meter_volume - walk, 2),
    }
    return rows, totals, bool(source_rows) and supplement.get("confirmed", True) is not False


def _classified_price_detail_rows(
    order_workbook: OrderWorkbook, shift_input: dict[str, Any], density: dict[str, float]
) -> list[dict[str, Any]]:
    """分类收款明细确认后的快报明细：今日销量=客户分类走字数−回罐。

    客户手工销售日报的价档来自分类收款明细的业务口径，不是订单原始价格字段；
    因此分类明细一旦保存，快报明细应从同一来源联动生成，避免两处重复维护。
    """
    rows, _, confirmed = _classified_customer_rows(shift_input)
    if not confirmed:
        return []
    traffic_by_oil = {
        str(item.get("name")): int(item.get("orders", 0))
        for item in build_dashboard_summary(order_workbook).oil_breakdown
    }
    date = pd.to_datetime(shift_input.get("business_date"), errors="coerce")
    if pd.isna(date):
        date = _report_date(order_workbook)
    previous, cumulative, previous_date = _history_price_tier_volumes(
        str(shift_input.get("station_name") or "盈曦建北加油站"), f"{date:%Y-%m-%d}",
    )
    today_by_oil: dict[str, float] = {}
    key_counts: dict[tuple[str, float], int] = {}
    for item in rows:
        oil = item["oil"]
        today_by_oil[oil] = today_by_oil.get(oil, 0) + item["net_volume"]
        key = (oil, item["unit_price"])
        key_counts[key] = key_counts.get(key, 0) + 1
    result: list[dict[str, Any]] = []
    for item in rows:
        oil, price = item["oil"], item["unit_price"]
        key = (oil, price)
        volume = round(item["net_volume"], 2)
        # Exact oil/price match only; never divide one historical tier across ambiguous rows.
        prev = previous[key] if previous_date and key in previous and key_counts[key] == 1 else HISTORY_PENDING
        result.append({
            "oil": oil, "unit_price": price, "today_volume": volume,
            "tons": round(volume * density.get(oil, 0.75) / 1000, 4),
            "previous_volume": prev,
            "change": round(volume - prev, 2) if prev != HISTORY_PENDING else HISTORY_PENDING,
            "traffic_count": traffic_by_oil.get(oil, 0),
            "cumulative_tons": round((cumulative[oil] + today_by_oil[oil]) * density.get(oil, 0.75) / 1000, 4) if oil in cumulative else HISTORY_PENDING,
        })
    return result


def price_detail_basis_signature(order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> str:
    """Fingerprint auto-derived inputs only, excluding the manual override itself."""
    import hashlib
    import json
    density = shift_input.get("density") or {"92#": 0.75, "95#": 0.75, "0#": 0.835}
    rows = _classified_price_detail_rows(order_workbook, shift_input, density) or _auto_price_tier_rows(order_workbook, shift_input, density)
    basis = {"rows": rows, "density": density, "orders": sorted((str(key), value) for key, value in _today_price_tiers(order_workbook).items()), "classified": shift_input.get("classified_sales_supplement"), "history": shift_input.get("sales_history")}
    return hashlib.sha256(json.dumps(basis, ensure_ascii=False, sort_keys=True, default=str).encode("utf-8")).hexdigest()


def price_detail_freshness(order_workbook: OrderWorkbook, shift_input: dict[str, Any]) -> dict[str, Any]:
    signature = price_detail_basis_signature(order_workbook, shift_input)
    saved = shift_input.get("price_detail_basis_signature")
    manual = bool(shift_input.get("price_detail_rows"))
    stale = manual and saved != signature
    return {"price_detail_basis_signature": signature, "price_detail_stale": stale,
            "warnings": ["人工快报明细需复核：订单、分类、密度或历史依据已变化（或旧记录未保存依据签名）；保留人工值，不自动覆盖。"] if stale else []}


def _payment_columns_from_orders(
    order_workbook: OrderWorkbook, payment_mapping: dict[str, str] | None = None
) -> dict[str, dict[str, float]]:
    fuel = _effective_fuel(order_workbook).copy()
    recharge = effective_recharge(order_workbook.recharge)

    def blank() -> dict[str, float]:
        return {
            "现金": 0.0,
            "本站会员卡消费": 0.0,
            "富友收款": 0.0,
            "易宝收款": 0.0,
            "充值返利": 0.0,
            "充值退款": 0.0,
            "电汇": 0.0,
            "滴滴": 0.0,
            "团油": 0.0,
            "抖音": 0.0,
            "交行": 0.0,
            "北国": 0.0,
            "其他": 0.0,
        }

    result = {"油品销售": blank(), "会员充值": blank(), "非油品销售": blank()}

    mapping = payment_mapping or {}

    def add(target: str, row, amount: float) -> None:
        pay = str(row.get("支付方式", ""))
        source = str(row.get("订单来源", ""))
        # 客户口径：仅"现金支付 + 双屏机来源"归富友，其余一律按支付方式映射，
        # 订单来源（双屏机/POS机只是收银终端）不参与映射。
        if "现金" in pay and "双屏" in source:
            result[target]["富友收款"] += amount
            return
        mapped = next(
            (
                destination
                for keyword, destination in sorted(mapping.items(), key=lambda item: len(item[0]), reverse=True)
                if keyword and keyword in pay
            ),
            "",
        )
        if mapped in result[target]:
            result[target][mapped] += amount
        elif "现金" in pay:
            result[target]["现金"] += amount
        elif "储值卡" in pay:
            result[target]["本站会员卡消费"] += amount
        elif "微信" in pay or "支付宝" in pay:
            result[target]["易宝收款"] += amount
        elif "对公" in pay:
            result[target]["电汇"] += amount
        elif "滴滴" in pay:
            result[target]["滴滴"] += amount
        elif "团油" in pay:
            result[target]["团油"] += amount
        elif "抖音" in pay:
            result[target]["抖音"] += amount
        elif "交行" in pay:
            result[target]["交行"] += amount
        elif "北国" in pay:
            result[target]["北国"] += amount
        else:
            # 未命中任何规则的支付类型归入"其他"，不得静默丢钱
            result[target]["其他"] += amount

    for _, row in fuel.iterrows():
        add("油品销售", row, _num(row.get("实付金额")))
    # Keep the same store fact set as DashboardSummary and the itemized store block.
    for _, row in order_workbook.store.iterrows():
        add("非油品销售", row, _num(row.get("实付金额")))
    for _, row in recharge.iterrows():
        add("会员充值", row, _num(row.get("实付金额")))
        result["会员充值"]["充值返利"] += _num(row.get("优惠金额"))

    return {key: {name: round(value, 2) for name, value in cols.items()} for key, cols in result.items()}


def _payment_columns_with_review(
    order_workbook: OrderWorkbook,
    payment_mapping: dict[str, str] | None = None,
    review: dict[str, Any] | None = None,
) -> tuple[dict[str, dict[str, float]], dict[str, Any]]:
    """Payment split with the 现金·富友 manual review applied.

    Returns (columns, meta). The system can only *guess* 现金 vs 富友 from the
    order source (双屏机 ⇒ 富友), because 银行卡 payments are keyed in as 现金
    at the till. The finance clerk reconciles against the 富友 statement, so a
    saved payment_review supplement overrides the guessed 现金/富友 cells.
    Empty review fields keep the system reference value.
    """
    columns = _payment_columns_from_orders(order_workbook, payment_mapping)
    review = review or {}
    cash_pair_map = {
        "油品销售": ("现金", "富友收款", "fuel_cash", "fuel_fuyou"),
        "会员充值": ("现金", "富友收款", "recharge_cash", "recharge_fuyou"),
    }
    overridden: list[str] = []
    for target, (cash_column, fuyou_column, cash_field, fuyou_field) in cash_pair_map.items():
        reference_cash = columns[target][cash_column]
        reference_fuyou = columns[target][fuyou_column]
        if review.get("confirmed_without_changes"):
            # “无需修改”确认的是系统参考口径：现金保留原始现金支付，银行卡实际进富友。
            # 只有把客户手工差异列入“差额”，实收合计才能与分项合计一致。
            columns[target][cash_column] = round(reference_cash + reference_fuyou, 2)
            columns[target][fuyou_column] = 0.0
            continue
        cash_value = reference_cash if review.get(cash_field) in (None, "") else round(_num(review.get(cash_field)), 2)
        fuyou_value = reference_fuyou if review.get(fuyou_field) in (None, "") else round(_num(review.get(fuyou_field)), 2)
        columns[target][cash_column] = cash_value
        columns[target][fuyou_column] = fuyou_value
        if review.get(cash_field) not in (None, ""):
            overridden.append(f"{target}·{cash_column}")
        if review.get(fuyou_field) not in (None, ""):
            overridden.append(f"{target}·{fuyou_column}")
    refund_value = review.get("recharge_refund")
    if refund_value not in (None, ""):
        columns["会员充值"]["充值退款"] = round(_num(refund_value), 2)
        overridden.append("会员充值·充值退款")
    meta = {
        "reviewed": bool(review),
        "confirmed_without_changes": bool(review.get("confirmed_without_changes")),
        "overridden_fields": overridden,
    }
    return columns, meta


def _store_item_rows(order_workbook: OrderWorkbook) -> list[dict[str, Any]]:
    store = order_workbook.store.copy()
    if store.empty:
        return []

    def order_no_text(value: Any) -> str:
        # 长订单号必须按文本输出，避免被 Excel 显示为科学计数法
        if isinstance(value, float) and value.is_integer():
            return str(int(value))
        return str(value or "").strip()

    rows: list[dict[str, Any]] = []
    for _, row in store.iterrows():
        rows.append(
            {
                "order_no": order_no_text(row.get("订单号", "")),
                "name": row.get("商品名称", ""),
                "quantity": _num(row.get("数量")),
                "unit_price": row.get("商品单价", "") or "待确认",
                "payment": row.get("支付方式", ""),
                "status": row.get("订单状态", ""),
                "paid": _num(row.get("实付金额")),
            }
        )
    return rows


def _write_sales_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    summary = build_dashboard_summary(order_workbook)
    date = _date_text(order_workbook, shift_input.get("business_date"))
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    density = shift_input.get("density") or {"92#": 0.75, "95#": 0.75, "0#": 0.835}
    # 销售日报主表始终是订单口径；泵码口径只在下方对照区出现，避免同一列跨业务日变义。
    oil_breakdown = summary.oil_breakdown
    total_volume = summary.total_volume_liters
    order_counts_by_oil = {item["name"]: int(item.get("orders", 0)) for item in summary.oil_breakdown}
    total_orders = summary.total_fuel_orders
    volume_source = "订单销量（销售主口径）"
    shift_report = _shift_report_data(shift_input)
    comparison_values = _shift_volume_comparison(shift_input, shift_report, summary) if shift_report else []

    wb = Workbook()
    ws = wb.active
    ws.title = "销售快报"
    _title(ws, f"{date} {station_name}销售日报", 8)

    _summary_card(ws, 3, 1, 2, "订单销量(L)", total_volume, VOLUME_FORMAT)
    _summary_card(ws, 3, 3, 2, "油品销售额", summary.fuel_paid_amount)
    _summary_card(ws, 3, 5, 2, "充值本金", recharge_totals(order_workbook)["principal"])
    _summary_card(ws, 3, 7, 2, "有效订单", summary.total_fuel_orders, COUNT_FORMAT)

    _section(ws, 7, "订单口径销售明细", 1, 8)
    _header_row(ws, 8, ["品名", "订单销量/L", "订单口径吨数/T", "前日订单销量/L", "订单销量较前日/L", "订单口径累计吨数/T", "有效订单数", "口径说明"])
    row_idx = 9
    history_rows: list[tuple[Any, Any, Any]] = []
    for item in oil_breakdown:
        oil = item["name"]
        volume = _num(item.get("volume"))
        tons = round(volume * density.get(oil, 0.75) / 1000, 4)
        previous, change, cumulative = _sales_history_values(shift_input, oil, volume, tons)
        history_rows.append((previous, change, cumulative))
        ws.append([
            oil,
            volume,
            tons,
            previous,
            change,
            cumulative,
            order_counts_by_oil.get(oil, int(item.get("orders", 0))),
            volume_source,
        ])
        row_idx += 1
    ws.append([
        "合计",
        total_volume,
        round(sum(_num(item.get("volume")) * density.get(item["name"], 0.75) / 1000 for item in oil_breakdown), 4),
        round(sum(_num(value) for value, _, _ in history_rows), 2) if history_rows and all(value != HISTORY_PENDING for value, _, _ in history_rows) else HISTORY_PENDING,
        round(sum(_num(value) for _, value, _ in history_rows), 2) if history_rows and all(value != HISTORY_PENDING for _, value, _ in history_rows) else HISTORY_PENDING,
        round(sum(_num(value) for _, _, value in history_rows), 4) if history_rows and all(value != HISTORY_PENDING for _, _, value in history_rows) else HISTORY_PENDING,
        total_orders,
        volume_source,
    ])
    _style_table(ws, 8, row_idx, 1, 8)
    for row in range(9, row_idx + 1):
        ws.cell(row, 2).number_format = VOLUME_FORMAT
        ws.cell(row, 3).number_format = "0.0000"
        ws.cell(row, 7).number_format = COUNT_FORMAT
        for col in [4, 5, 6]:
            ws.cell(row, col).fill = INPUT_FILL
            ws.cell(row, col).font = Font(name="Microsoft YaHei", size=12, color=MUTED)
    for cell in ws[row_idx]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT
    # 口径说明列文本较长：加宽 H 列、强制换行，并按内容行数给足行高，避免截断/跨行重叠
    for row in range(9, row_idx + 1):
        note_cell = ws.cell(row, 8)
        note_cell.alignment = Alignment(wrap_text=True, vertical="center")
        note_width = sum(2 if ord(ch) > 127 else 1 for ch in str(note_cell.value or ""))
        note_lines = max(1, -(-note_width // 36))  # H 列宽 40，扣除边距后每行约 36 字符宽
        ws.row_dimensions[row].height = max(ws.row_dimensions[row].height or 0, note_lines * 16 + 6)

    ws["A15"] = "说明"
    ws["A15"].fill = SECTION_FILL
    ws["A15"].font = SECTION_FONT
    ws.merge_cells("A15:H15")
    if comparison_values:
        total_comparison = comparison_values[-1]
        returned_text = f"{_num(total_comparison[2]):,.2f} L" if total_comparison[2] != "未补录" else "未补录"
        net_text = f"{_num(total_comparison[3]):,.2f} L" if total_comparison[2] != "未补录" else "待回罐确认"
        delta_text = f"{_num(total_comparison[6]):+,.2f} L" if total_comparison[2] != "未补录" else "待回罐确认"
        caliber_text = (
            f"班报泵码毛走字 {_num(total_comparison[1]):,.2f} L，回罐修订 {returned_text}，"
            f"泵码净销量 {net_text}，净差异 {delta_text}；差异仅用于核对，不改写订单销量和销售额。"
        )
    else:
        caliber_text = "未导入综合班报，泵码毛走字和净销量暂不可核对。"
    ws["A16"] = f"销售日报主表固定使用订单销量。{caliber_text}前日销量、增减和累计吨数也使用订单口径；累计吨数自本地最早业务日起算，非开站累计。"
    ws.merge_cells("A16:H16")
    ws["A16"].fill = NOTE_FILL
    ws["A16"].font = SMALL_FONT
    ws["A16"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[16].height = 60

    if shift_report:
        # 双口径并列：油机毛走字 + 净销量（毛-回罐补录）+ 订单口径，三口径差异并列可见
        _section(ws, 18, "销量口径对照（订单销量 / 泵码毛走字 / 泵码净销量）", 1, 8)
        _header_row(ws, 19, ["油品", "泵码毛走字/L", "回罐修订/L", "泵码净销量/L", "订单销量/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"])
        compare_row = 20
        for row_values in comparison_values:
            for col, value in enumerate(row_values, 1):
                ws.cell(compare_row, col, value)
            compare_row += 1
        _style_table(ws, 19, compare_row - 1, 1, 8)
        for row in range(20, compare_row):
            for col in range(2, 8):
                ws.cell(row, col).number_format = VOLUME_FORMAT
        for cell in ws[compare_row - 1]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT

    detail = wb.create_sheet("快报明细")
    _title(detail, "快报明细", 9)
    # 过滤未启用油品（销量和应收都为 0 的行，如 -10#）
    oil_sales_rows = [
        row
        for row in (shift_report or {}).get("oils") or []
        if _num(row.get("volume")) or _num(row.get("receivable_amount"))
    ]
    price_detail_rows = _shift_price_detail_rows(shift_input, density)
    classified_detail_rows = (
        []
        if price_detail_rows
        else _classified_price_detail_rows(order_workbook, shift_input, density)
    )
    auto_tier_rows = (
        []
        if price_detail_rows or classified_detail_rows
        else _auto_price_tier_rows(order_workbook, shift_input, density)
    )
    active_tier_rows = price_detail_rows or classified_detail_rows or auto_tier_rows
    traffic_by_oil: dict[str, int] = {}
    for item in active_tier_rows:
        oil = str(item.get("oil", ""))
        count = int(item.get("traffic_count") or 0)
        if auto_tier_rows:
            traffic_by_oil[oil] = traffic_by_oil.get(oil, 0) + count
        else:
            traffic_by_oil[oil] = max(traffic_by_oil.get(oil, 0), count)
    traffic_seen: set[str] = set()

    def tier_traffic_value(oil: str) -> Any:
        if oil in traffic_seen:
            return ""
        traffic_seen.add(oil)
        return traffic_by_oil.get(oil, 0)

    if price_detail_rows:
        # 人工补录优先：快报单价明细是优惠折扣/多单价的人工修正入口
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        for item in price_detail_rows:
            detail.append(
                [
                    item["oil"],
                    item["unit_price"],
                    item["today_volume"],
                    item["tons"],
                    item["previous_volume"],
                    item["change"],
                    tier_traffic_value(str(item["oil"])),
                    item["cumulative_tons"],
                    "人工补录",
                ]
            )
    elif classified_detail_rows:
        # 分类收款明细已确认：快报明细与分类明细联动，车流量按油品汇总。
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        for item in classified_detail_rows:
            detail.append([
                item["oil"],
                item["unit_price"],
                item["today_volume"],
                item["tons"],
                item["previous_volume"],
                item["change"],
                tier_traffic_value(str(item["oil"])),
                item["cumulative_tons"],
                "分类收款明细联动",
            ])
    elif auto_tier_rows:
        # 客户版快报明细：订单明细按 油品×本次优惠价 自动归档，前日/累计来自已导入历史
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        for item in auto_tier_rows:
            detail.append(
                [
                    item["oil"],
                    item["unit_price"],
                    item["today_volume"],
                    item["tons"],
                    item["previous_volume"],
                    item["change"],
                    tier_traffic_value(str(item["oil"])),
                    item["cumulative_tons"],
                    "订单明细·相近单价归并（≤0.02元）",
                ]
            )
        total_volume = round(sum(_num(item["today_volume"]) for item in auto_tier_rows), 2)
        total_tons = round(sum(_num(item["tons"]) for item in auto_tier_rows), 4)
        previous_values = [item["previous_volume"] for item in auto_tier_rows]
        change_values = [item["change"] for item in auto_tier_rows]
        previous_total: Any = (
            round(sum(_num(value) for value in previous_values), 2)
            if all(value != HISTORY_PENDING for value in previous_values)
            else HISTORY_PENDING
        )
        change_total: Any = (
            round(sum(_num(value) for value in change_values), 2)
            if all(value != HISTORY_PENDING for value in change_values)
            else HISTORY_PENDING
        )
        detail.append(
            [
                "合计",
                "",
                total_volume,
                total_tons,
                previous_total,
                change_total,
                sum(traffic_by_oil.values()),
                # 累计吨数按油品取一次（同一油品的各行值相同），不能逐行相加
                round(
                    sum(
                        _num(item["cumulative_tons"])
                        for item in {row["oil"]: row for row in auto_tier_rows}.values()
                    ),
                    4,
                ),
                "前日与累计按已导入历史计算",
            ]
        )
    elif oil_sales_rows:
        # 无人工补录：快报明细来自“油品销售统计表”（油品×油机价×合计升数×应收×优惠×实收）
        _header_row(detail, 3, ["油品", "油机价", "合计升数/L", "吨数/T", "应收总额", "优惠总额", "实收总额", "口径说明"])
        for row in oil_sales_rows:
            oil = str(row.get("oil", ""))
            volume = round(_num(row.get("volume")), 2)
            detail.append([
                oil,
                row.get("machine_price"),
                volume,
                round(volume * density.get(normalize_oil_name(oil), 0.75) / 1000, 4),
                row.get("receivable_amount"),
                row.get("discount_total"),
                row.get("paid_amount"),
                "油机班报·油品销售统计表",
            ])
        oil_total = shift_report.get("oil_total") or {}
        if oil_total:
            total_liters = round(_num(oil_total.get("volume")), 2)
            detail.append([
                "合计",
                "",
                total_liters,
                round(sum(round(_num(row.get("volume")), 2) * density.get(normalize_oil_name(str(row.get("oil", ""))), 0.75) / 1000 for row in oil_sales_rows), 4),
                oil_total.get("receivable_amount"),
                oil_total.get("discount_total"),
                oil_total.get("paid_amount"),
                "",
            ])
    else:
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明"])
        detail.append(
            [
                "待录入",
                "交接班单价明细",
                "",
                "",
                "待导入历史",
                "待导入历史",
                "",
                "",
                "客户快报明细可按订单“本次优惠价”自动归档；当前订单缺少单价字段，请人工补录单价明细。",
            ]
        )
    _style_table(detail, 3, detail.max_row, 1, 9)
    if active_tier_rows:
        traffic_start = 4
        traffic_end = 3 + len(active_tier_rows)
        traffic_row = traffic_start
        while traffic_row <= traffic_end:
            oil = str(detail.cell(traffic_row, 1).value or "")
            group_end = traffic_row
            while group_end < traffic_end and str(detail.cell(group_end + 1, 1).value or "") == oil:
                group_end += 1
            detail.cell(traffic_row, 7).alignment = Alignment(horizontal="center", vertical="center")
            if group_end > traffic_row:
                detail.merge_cells(start_row=traffic_row, start_column=7, end_row=group_end, end_column=7)
            traffic_row = group_end + 1
    uses_shift_oil_rows = (
        bool(oil_sales_rows)
        and not price_detail_rows
        and not classified_detail_rows
        and not auto_tier_rows
    )
    if uses_shift_oil_rows and shift_report.get("oil_total"):
        for cell in detail[detail.max_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT
    elif auto_tier_rows:
        # 自动档位明细：末行是合计；前日/累计列是系统计算值，不标人工录入底色
        for row in range(4, detail.max_row + 1):
            detail.cell(row, 2).number_format = "0.00"
            detail.cell(row, 3).number_format = VOLUME_FORMAT
            detail.cell(row, 4).number_format = "0.0000"
            if isinstance(detail.cell(row, 5).value, (int, float)):
                detail.cell(row, 5).number_format = VOLUME_FORMAT
            if isinstance(detail.cell(row, 6).value, (int, float)):
                detail.cell(row, 6).number_format = VOLUME_FORMAT
            detail.cell(row, 8).number_format = "0.0000"
        for cell in detail[detail.max_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT
    else:
        for row in range(4, detail.max_row + 1):
            for col in [5, 6, 8]:
                detail.cell(row, col).fill = INPUT_FILL

    _set_widths(ws, {"A": 14, "B": 15, "C": 14, "D": 16, "E": 17, "F": 16, "G": 14, "H": 40})
    _set_widths(detail, {get_column_letter(i): width for i, width in enumerate([14, 12, 16, 13, 16, 16, 14, 17, 22], 1)})
    freshness = price_detail_freshness(order_workbook, shift_input)
    for text in freshness["warnings"] + report_business_notes(shift_input):
        ws.append([text])
    _finish_sheet(ws)
    _finish_sheet(detail)
    return _save(wb, output_dir / _report_filename("销售日报", order_workbook, shift_input))


def _return_oil_and_cash_values(order_workbook: OrderWorkbook, shift_input: dict[str, Any], summary: Any) -> tuple[Any, Any]:
    """Resolve return-oil and cash values, preferring explicit corrections over system exports."""
    supplement = shift_input.get("return_oil_supplement") or {}
    liters_by_oil, returns_resolved, _ = _resolved_returns(shift_input)
    price_by_oil: dict[str, float] = {}
    shift_report = _shift_report_data(shift_input)
    for row in (shift_report or {}).get("oils") or []:
        price = _num(row.get("machine_price"))
        if price > 0:
            # 用原始油号匹配（"-10#" 含子串 "0#"，normalize 会撞名）
            price_by_oil[str(row.get("oil") or "").strip()] = price
    for item in summary.oil_breakdown:
        oil = str(item.get("name"))
        if oil not in price_by_oil and _num(item.get("volume")) > 0:
            price_by_oil[oil] = round(_num(item.get("amount")) / _num(item.get("volume")), 4)

    return_oil_amount: Any = 0.0 if shift_input.get("system_shift_report_basis") else "待录入"
    if liters_by_oil and all(oil in price_by_oil for oil in liters_by_oil):
        return_oil_amount = round(sum(liters * price_by_oil[oil] for oil, liters in liters_by_oil.items()), 2)

    classified, _, confirmed = _classified_customer_rows(shift_input)
    if confirmed:
        return_oil_amount = round(sum(round(row["returned"] * row["unit_price"], 2) for row in classified), 2)
    elif returns_resolved and not liters_by_oil:
        return_oil_amount = 0.0

    cash_actual = supplement.get("cash_actual")
    if cash_actual in (None, ""):
        cash_actual = shift_input.get("cash_actual")
    cash_value: Any = "待录入" if cash_actual in (None, "") else _num(cash_actual)
    return return_oil_amount, cash_value


def _write_payment_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    from .report_models import build_payment_model

    model = build_payment_model(
        order_workbook,
        shift_input,
        payment_columns_with_review=_payment_columns_with_review,
        payment_columns_from_orders=_payment_columns_from_orders,
        shift_report_data=_shift_report_data,
        return_oil_and_cash_values=_return_oil_and_cash_values,
        store_item_rows=_store_item_rows,
        pending_supplement_rows=_pending_supplement_rows,
        num=_num,
    )
    summary_cards = model["summary_cards"]
    summary_block = model["summary_block"]
    split_block = model["split_block"]
    store_block = model["store_block"]
    pending_block = model["pending_block"]
    date = _date_text(order_workbook, shift_input.get("business_date"))

    wb = Workbook()
    ws = wb.active
    ws.title = "收款明细"
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    table_width = len(split_block["headers"])
    _title(ws, f"{date} {station_name}班结收款明细", table_width)

    _summary_card(ws, 3, 1, 2, summary_cards[0]["label"], summary_cards[0]["value"])
    _summary_card(ws, 3, 3, 2, summary_cards[1]["label"], summary_cards[1]["value"])
    _summary_card(ws, 3, 5, 2, summary_cards[2]["label"], summary_cards[2]["value"])
    _summary_card(ws, 3, 7, 2, summary_cards[3]["label"], summary_cards[3]["value"], COUNT_FORMAT)

    _section(ws, 7, summary_block["title"], 1, table_width)
    _header_row(ws, 8, summary_block["headers"])
    for row_cells in summary_block["rows"] + [summary_block["total_row"]]:
        ws.append([cell["value"] for cell in row_cells])
    _style_table(ws, 8, 12, 1, 11)
    for row in range(9, 13):
        for col in [2, 3, 4]:
            ws.cell(row, col).number_format = VOLUME_FORMAT
        for col in [5, 6, 7, 9, 10]:
            ws.cell(row, col).number_format = MONEY_FORMAT
        for col in [8, 10, 11]:
            ws.cell(row, col).fill = INPUT_FILL
    for cell in ws[12]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT

    _section(ws, 14, split_block["title"], 1, table_width)
    _header_row(ws, 15, split_block["headers"])
    for row_cells in split_block["rows"]:
        ws.append([cell["value"] for cell in row_cells])
    if split_block.get("total_row"):
        ws.append([cell["value"] for cell in split_block["total_row"]])
    split_total_row = 15 + len(split_block["rows"]) + (1 if split_block.get("total_row") else 0)
    _style_table(ws, 15, split_total_row, 1, table_width)
    for row in range(16, split_total_row + 1):
        for col in range(2, table_width + 1):
            ws.cell(row, col).number_format = MONEY_FORMAT
    if split_block.get("total_row"):
        for cell in ws[split_total_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT

    _section(ws, 22, store_block["title"], 1, table_width)
    _header_row(ws, 23, store_block["headers"])
    detail_row = 24
    for row_cells in store_block["rows"]:
        ws.append([cell["value"] for cell in row_cells])
        detail_row += 1
    _style_table(ws, 23, detail_row - 1, 1, 8)
    for row in range(24, detail_row):
        ws.cell(row, 1).number_format = TEXT_FORMAT
        ws.cell(row, 3).number_format = COUNT_FORMAT
        ws.cell(row, 7).number_format = MONEY_FORMAT
        ws.cell(row, 4).fill = INPUT_FILL
        ws.cell(row, 8).fill = INPUT_FILL
        ws.row_dimensions[row].height = 42

    pending_start = detail_row + 2
    _section(ws, pending_start, pending_block["title"], 1, table_width)
    ws.cell(pending_start + 1, 1, pending_block["headers"][0])
    ws.cell(pending_start + 1, 2, pending_block["headers"][1])
    ws.cell(pending_start + 1, 3, pending_block["headers"][2])
    for row_cells in pending_block["rows"]:
        ws.append([cell["value"] for cell in row_cells])
    pending_end = pending_start + 1 + len(pending_block["rows"])
    _style_table(ws, pending_start + 1, pending_end, 1, 3)
    impact_header_row = pending_start + 1
    ws.merge_cells(start_row=impact_header_row, start_column=3, end_row=impact_header_row, end_column=table_width)
    impact_header = ws.cell(impact_header_row, 3)
    impact_header.fill = HEADER_FILL
    impact_header.font = HEADER_FONT
    impact_header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in range(pending_start + 2, pending_end + 1):
        for col in range(3, table_width + 1):
            ws.cell(row, col).border = BORDER
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=table_width)
        ws.cell(row, 1).fill = INPUT_FILL
        impact_cell = ws.cell(row, 3)
        impact_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        display_width = sum(2 if ord(char) > 127 else 1 for char in str(impact_cell.value or ""))
        lines = max(1, -(-display_width // 72))
        ws.row_dimensions[row].height = max(32, lines * 18 + 10)

    for text in model.get("notes", []):
        ws.append([text])
    _set_widths(ws, {"A": 20, "B": 14, "C": 13, "D": 12, "E": 13, "F": 13, "G": 12, "H": 13, "I": 13, "J": 24, "K": 11, "L": 12, "M": 13, "N": 11})
    _finish_sheet(ws)
    return _save(wb, output_dir / _report_filename("收款明细", order_workbook, shift_input))



def _shift_report_data(shift_input: dict[str, Any]) -> dict[str, Any] | None:
    """Return the imported 综合班报 dict attached to shift_input, if usable."""
    report = shift_input.get("shift_report")
    if isinstance(report, dict) and report.get("guns"):
        return report
    return None


def _write_shift_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "油交接班表"
    table_width = 15
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    _title(ws, f"{station_name} 交接班表", table_width)
    shift_report = _shift_report_data(shift_input)
    shift_start = (shift_report or {}).get("shift_start") or shift_input.get("shift_start", "")
    shift_end = (shift_report or {}).get("shift_end") or shift_input.get("shift_end", "")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=7)
    ws["A2"] = f"站名：{station_name}"
    ws.merge_cells(start_row=2, start_column=8, end_row=2, end_column=15)
    ws["H2"] = f"班次：{shift_start} 至 {shift_end}"
    for cell in (ws["A2"], ws["H2"]):
        cell.font = HEADER_FONT
        cell.fill = CARD_FILL
        cell.alignment = Alignment(vertical="center")
    ws.row_dimensions[2].height = 30

    cursor = 4
    if shift_report:
        gun_headers = ["品种", "枪号", "油价", "接班字码", "交班字码", "走字数"]
        gun_warnings = [
            f"{row.get('gun_no')}号枪漏传油量 {row.get('missed_volume')} 升，请核对油机采集。"
            for row in shift_report.get("guns", []) if _num(row.get("missed_volume")) > 0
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
            start_number = _report_number(start, f"{gun_label}接班字码", gun_warnings)
            end_number = _report_number(end, f"{gun_label}交班字码", gun_warnings)
            gun_rows.append({
                "oil": oil,
                "gun_no": gun_no,
                "price": _report_number(row.get("price"), f"{gun_label}油价", gun_warnings),
                "start_meter": start_number,
                "end_meter": end_number,
                "walk_liters": round(_num(end_number) - _num(start_number), 2),
            })
    else:
        gun_headers = ["品种", "枪号", "接班字码", "交班字码", "走字数"]
        gun_rows, gun_warnings = calculate_gun_rows(shift_input.get("gun_rows", []))
    block_width = len(gun_headers)
    gun_blocks = [gun_rows[index:index + 11] for index in range(0, max(len(gun_rows), 1), 11)]
    _section(ws, cursor, "油枪走字", 1, table_width)
    header_row = cursor + 1
    for block_index in range(len(gun_blocks)):
        _header_row(ws, header_row, gun_headers, 1 + block_index * block_width)
    for block_index, source in enumerate(gun_blocks):
        start_col = 1 + block_index * block_width
        for offset, item in enumerate(source):
            values = ([item.get("oil"), item.get("gun_no"), item.get("price"), item.get("start_meter"), item.get("end_meter"), item.get("walk_liters")]
                      if shift_report else [item.get("oil"), item.get("gun_no"), item.get("start_meter") if item.get("start_meter") not in (None, "") else "待录入", item.get("end_meter") if item.get("end_meter") not in (None, "") else "待录入", item.get("walk_liters") if item.get("start_meter") not in (None, "") and item.get("end_meter") not in (None, "") else "待录入"])
            for col_offset, value in enumerate(values):
                ws.cell(header_row + 1 + offset, start_col + col_offset, value)
    gun_last_row = header_row + max(11, max((len(block) for block in gun_blocks), default=0))
    gun_last_col = max(table_width, block_width * len(gun_blocks))
    _style_table(ws, header_row, gun_last_row, 1, gun_last_col)
    for block_index, source in enumerate(gun_blocks):
        start_col = 1 + block_index * block_width
        for offset in range(len(source)):
            row = header_row + 1 + offset
            if shift_report:
                ws.cell(row, start_col + 2).number_format = "0.00"
                for col_offset in (3, 4, 5):
                    ws.cell(row, start_col + col_offset).number_format = VOLUME_FORMAT
            else:
                for col_offset in (2, 3, 4):
                    ws.cell(row, start_col + col_offset).number_format = VOLUME_FORMAT
    original_total = _num(((shift_report or {}).get("gun_total") or {}).get("volume"))
    revised_total = round(sum(_num(row.get("walk_liters")) for row in gun_rows), 2)
    ws.cell(gun_last_row + 1, 1, f"原始班报毛走字 {original_total:.2f} L；修订后油枪合计 {revised_total:.2f} L；修订差异 {revised_total - original_total:+.2f} L（不改写原始订单）")
    cursor = gun_last_row + 3

    suggested_classified_rows, classified_warnings, suggested_classified_totals = _classified_payment_rows(order_workbook, shift_input)
    customer_classified_rows, customer_classified_totals, classified_confirmed = _classified_customer_rows(
        shift_input, meter_volume=suggested_classified_totals["meter_volume"],
    )
    classified_draft = bool(customer_classified_rows) and not classified_confirmed
    if classified_confirmed or classified_draft:
        classified_rows = customer_classified_rows
        classified_totals = customer_classified_totals
    else:
        # 未确认时按订单推导预填价档与渠道升数，客户逐行核对修订；预填值不冒充人工数据。
        classified_rows = [
            {
                "oil": row["oil"], "unit_price": row["unit_price"],
                "walk_volume": row["walk_volume"], "returned": row["returned"],
                "net_volume": row["net_volume"], "channels": row["channels"],
            }
            for row in suggested_classified_rows
        ]
        classified_totals = dict(suggested_classified_totals)
    classified_section_title = (
        "分类收款明细（客户口径已人工确认；金额=渠道升数×单价）"
        if classified_confirmed
        else "分类收款明细（人工草稿未确认；金额=渠道升数×单价）" if classified_draft
        else "分类收款明细（订单推导预填待核对；金额按订单实付）"
    )
    _section(ws, cursor, classified_section_title, 1, table_width)
    level_one = cursor + 1
    level_two = cursor + 2
    for col, value in enumerate(["品种", "走字数", "回罐", "净销量"], 1):
        ws.merge_cells(start_row=level_one, start_column=col, end_row=level_two, end_column=col)
        ws.cell(level_one, col, value)
    ws.merge_cells(start_row=level_one, start_column=5, end_row=level_one, end_column=9)
    ws.cell(level_one, 5, "分类升数/L")
    ws.merge_cells(start_row=level_one, start_column=10, end_row=level_two, end_column=10)
    ws.cell(level_one, 10, "代表单价")
    ws.merge_cells(start_row=level_one, start_column=11, end_row=level_one, end_column=15)
    ws.cell(level_one, 11, "分类金额/元（人工确认按渠道升数×单价；订单预填按实付金额）")
    for index, channel in enumerate(CLASSIFIED_PAYMENT_CHANNELS):
        ws.cell(level_two, 5 + index, channel)
        ws.cell(level_two, 11 + index, channel)
    for row in range(level_one, level_two + 1):
        for col in range(1, table_width + 1):
            cell = ws.cell(row, col)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.border = BORDER
            cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    data_row = level_two + 1
    for item in classified_rows:
        values: list[Any] = [item["oil"], item["walk_volume"], item["returned"], item["net_volume"]]
        values.extend(item["channels"][name]["volume"] for name in CLASSIFIED_PAYMENT_CHANNELS)
        values.append(item["unit_price"] if item["unit_price"] is not None else "待录入")
        values.extend(item["channels"][name]["amount"] for name in CLASSIFIED_PAYMENT_CHANNELS)
        for col, value in enumerate(values, 1):
            ws.cell(data_row, col, value)
        data_row += 1
    channel_volume_totals = [round(sum(row["channels"][name]["volume"] for row in classified_rows), 2) for name in CLASSIFIED_PAYMENT_CHANNELS]
    channel_amount_totals = [round(sum(row["channels"][name]["amount"] for row in classified_rows), 2) for name in CLASSIFIED_PAYMENT_CHANNELS]
    total_values: list[Any] = ["合计", classified_totals["walk_volume"], classified_totals["returned"], classified_totals["net_volume"], *channel_volume_totals, "", *channel_amount_totals]
    for col, value in enumerate(total_values, 1):
        ws.cell(data_row, col, value)
    classified_total_row = data_row
    _style_table(ws, level_one, classified_total_row, 1, table_width)
    for row in range(level_two + 1, classified_total_row + 1):
        for col in list(range(2, 10)) + list(range(11, 16)):
            ws.cell(row, col).number_format = VOLUME_FORMAT if col < 10 else MONEY_FORMAT
    for cell in ws[classified_total_row]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT
    data_row += 1
    meter_text = (
        f"班报泵码毛走字 {classified_totals['meter_volume']:.2f} L；分类表推导走字 {classified_totals['walk_volume']:.2f} L；差异 {classified_totals['meter_delta']:.2f} L。差异仅说明，不分摊到单价或渠道。"
        if shift_report else "未导入综合班报，分类收款明细按订单净销量生成。"
    )
    ws.merge_cells(start_row=data_row, start_column=1, end_row=data_row, end_column=table_width)
    ws.cell(data_row, 1, meter_text).fill = NOTE_FILL
    ws.cell(data_row, 1).font = SMALL_FONT
    ws.cell(data_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[data_row].height = 34
    data_row += 1
    review = shift_input.get("payment_review_supplement") or {}
    if review:
        reference_columns = _payment_columns_from_orders(order_workbook, shift_input.get("payment_mapping"))["油品销售"]
        cash = reference_columns["现金"] if review.get("fuel_cash") in (None, "") else _num(review.get("fuel_cash"))
        fuyou = reference_columns["富友收款"] if review.get("fuel_fuyou") in (None, "") else _num(review.get("fuel_fuyou"))
        review_text = f"现金·富友人工对账：油品现金 {cash:.2f} 元，富友 {fuyou:.2f} 元。逐档分类按订单原始支付方式，人工对账调整未摊入具体单价行。"
    else:
        review_text = "现金·富友尚未人工对账；逐档现金数据仅按订单原始支付方式展示。"
    ws.merge_cells(start_row=data_row, start_column=1, end_row=data_row, end_column=table_width)
    ws.cell(data_row, 1, review_text).fill = NOTE_FILL
    ws.cell(data_row, 1).font = SMALL_FONT
    ws.cell(data_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[data_row].height = 34
    data_row += 2
    cursor = data_row

    _section(ws, cursor, "现场实体油罐库存（罐号与品种以站点设置为准）", 1, table_width)
    tank_header = cursor + 1
    tank_headers = ["罐号", "品种", "接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "库存调整/移库", "交班油水总高", "交班净油升数", "预计交班合计", "差异"]
    _header_row(ws, tank_header, tank_headers)
    tank_rows, tank_warnings = calculate_tank_rows(shift_input.get("tank_rows", []), _sales_by_oil(order_workbook), _num(shift_input.get("tank_difference_threshold")) or 100.0)
    row_no = tank_header + 1
    for item in tank_rows:
        if item.get("aggregate"):
            values = ["品种合计", item.get("oil"), "", "", item.get("opening_liters"), item.get("incoming_liters"), item.get("transfer_liters"), "", item.get("closing_liters"), item.get("expected_closing_liters"), item.get("difference_liters")]
        elif item.get("pending"):
            values = [item.get("tank_no"), item.get("oil"), item.get("opening_total_height") or "待录入", item.get("opening_water_height") or "待录入", item.get("opening_liters") if item.get("opening_liters") not in (None, "") else "待录入", item.get("incoming_liters") if item.get("incoming_liters") not in (None, "") else "待录入", item.get("transfer_liters") if item.get("transfer_liters") not in (None, "") else "待录入", item.get("closing_total_height") or "待录入", item.get("closing_liters") if item.get("closing_liters") not in (None, "") else "待录入", "按品种汇总", "待录入"]
        else:
            values = [item.get("tank_no"), item.get("oil"), item.get("opening_total_height") or "现场实测（可选）", item.get("opening_water_height") or "现场实测（可选）", item.get("opening_liters"), item.get("incoming_liters"), item.get("transfer_liters"), item.get("closing_total_height") or "现场实测（可选）", item.get("closing_liters"), item.get("expected_closing_liters"), item.get("difference_liters")]
        for col, value in enumerate(values, 1):
            ws.cell(row_no, col, value)
        if item.get("aggregate"):
            for col in range(1, len(tank_headers) + 1):
                ws.cell(row_no, col).fill = TOTAL_FILL
                ws.cell(row_no, col).font = HEADER_FONT
        row_no += 1
    _style_table(ws, tank_header, max(tank_header + 1, row_no - 1), 1, len(tank_headers))
    cursor = row_no + 1

    _section(ws, cursor, "异常提示", 1, table_width)
    warning_row = cursor + 1
    warnings = gun_warnings + classified_warnings + tank_warnings + classified_balance_warnings(customer_classified_rows) + report_business_notes(shift_input)
    warning_text = "；".join(warnings) if warnings else "暂无阻断异常。"
    ws.merge_cells(start_row=warning_row, start_column=1, end_row=warning_row, end_column=table_width)
    ws.cell(warning_row, 1, warning_text).fill = NOTE_FILL
    ws.cell(warning_row, 1).font = SMALL_FONT
    ws.cell(warning_row, 1).alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[warning_row].height = max(34, 18 * max(1, -(-len(warning_text) // 70)))

    _section(ws, warning_row + 1, "签字确认", 1, table_width)
    sign_row = warning_row + 2
    labels = ["交班班长", "接班班长", "收银员", "记账员"]
    values = [shift_input.get("handover_leader", ""), shift_input.get("takeover_leader", ""), shift_input.get("cashier", ""), shift_input.get("bookkeeper", "")]
    for index, (label, value) in enumerate(zip(labels, values)):
        col = 1 + index * 2
        ws.cell(sign_row, col, label)
        ws.cell(sign_row, col + 1, value or "待签字").fill = INPUT_FILL
    _style_table(ws, sign_row, sign_row, 1, 8)

    # D/E and J/K contain gun meters; C:F also carry large negative inventory
    # values in the reference section. Width 18 fits values such as -6,035,872.72.
    widths = {"A": 12, "B": 13, "C": 18, "D": 18, "E": 18, "F": 18, "G": 13, "H": 13, "I": 15, "J": 18, "K": 18, "L": 13, "M": 13, "N": 13, "O": 15}
    _set_widths(ws, widths)
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.sheet_view.showGridLines = False
    ws.freeze_panes = None
    _finish_sheet(ws)
    return _save(wb, output_dir / _report_filename("油交接班表", order_workbook, shift_input))


def generate_reports(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: str | Path) -> dict[str, Path]:
    target_dir = Path(output_dir)
    return {
        "sales_daily": _write_sales_report(order_workbook, shift_input, target_dir),
        "payment_detail": _write_payment_report(order_workbook, shift_input, target_dir),
        "shift_handover": _write_shift_report(order_workbook, shift_input, target_dir),
    }
