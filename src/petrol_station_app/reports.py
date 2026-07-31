from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
from typing import Any

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.chart.label import DataLabelList
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from .analytics import build_dashboard_summary, effective_recharge, normalize_oil_name
from .business_days import business_date_for
from .models import OrderWorkbook
from .shift import calculate_gun_rows, calculate_tank_rows
from .storage import station_settings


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

BORDER_SIDE = Side(style="thin", color="C9D7D0")
BORDER = Border(left=BORDER_SIDE, right=BORDER_SIDE, top=BORDER_SIDE, bottom=BORDER_SIDE)


def _num(value: Any) -> float:
    try:
        if value in ("", None):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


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


def _shift_sales_breakdown(shift_input: dict[str, Any]) -> tuple[list[dict[str, Any]], bool]:
    rows, _warnings = calculate_gun_rows(shift_input.get("gun_rows", []))
    usable_rows = [
        row
        for row in rows
        if row.get("handover_status") == "submitted" and (_num(row.get("start_meter")) or _num(row.get("end_meter")))
    ]
    if not usable_rows:
        return [], False

    grouped: dict[str, dict[str, Any]] = {}
    for row in usable_rows:
        oil = normalize_oil_name(row.get("oil", ""))
        item = grouped.setdefault(oil, {"name": oil, "volume": 0.0, "orders": 0})
        item["volume"] += _num(row.get("sold_liters"))
        item["orders"] += 1

    return [
        {"name": item["name"], "volume": round(item["volume"], 2), "orders": item["orders"]}
        for item in sorted(grouped.values(), key=lambda value: value["name"])
    ], True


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

    # 回罐补录按枪存于交接班 gun_rows.returned_liters，按班报枪号归并到油品
    returned_by_oil: dict[str, float] = {}
    has_returned = False
    for row in shift_input.get("gun_rows", []) or []:
        value = row.get("returned_liters")
        if value in (None, ""):
            continue
        gun_no = row.get("gun_no")
        oil = gun_oil.get(int(gun_no)) if gun_no is not None else None
        oil = oil or normalize_oil_name(row.get("oil", ""))
        returned_by_oil[oil] = round(returned_by_oil.get(oil, 0.0) + _num(value), 2)
        has_returned = True

    order_by_oil = {str(item["name"]): _num(item.get("volume")) for item in summary.oil_breakdown}
    note = "净销量=毛走字-回罐补录" if has_returned else "回罐未补录，净销量=毛走字"

    def comparison_row(label: str, gross: float, returned: float, order: float) -> list[Any]:
        net = round(gross - returned, 2)
        return [
            label,
            round(gross, 2),
            round(returned, 2) if has_returned else "未补录",
            net,
            round(order, 2),
            round(gross - order, 2),
            round(net - order, 2),
            note,
        ]

    rows = [
        comparison_row(oil, gross_by_oil.get(oil, 0.0), returned_by_oil.get(oil, 0.0), order_by_oil.get(oil, 0.0))
        for oil in sorted(set(gross_by_oil) | set(order_by_oil))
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
    for _, row in recharge.iterrows():
        add("会员充值", row, _num(row.get("实付金额")))
        result["会员充值"]["充值返利"] += _num(row.get("优惠金额"))

    return {key: {name: round(value, 2) for name, value in cols.items()} for key, cols in result.items()}


def _store_item_rows(order_workbook: OrderWorkbook) -> list[dict[str, Any]]:
    store = order_workbook.store.copy()
    if store.empty:
        return []

    rows: list[dict[str, Any]] = []
    for _, row in store.iterrows():
        rows.append(
            {
                "order_no": row.get("订单号", ""),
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
    shift_breakdown, uses_shift_volume = _shift_sales_breakdown(shift_input)
    oil_breakdown = shift_breakdown or summary.oil_breakdown
    total_volume = round(sum(_num(item.get("volume")) for item in oil_breakdown), 2) if uses_shift_volume else summary.total_volume_liters
    order_counts_by_oil = {item["name"]: int(item.get("orders", 0)) for item in summary.oil_breakdown}
    total_orders = summary.total_fuel_orders
    if shift_input.get("report_mode") == "preview":
        volume_source = "订单明细口径（待交接班确认预览）"
    else:
        volume_source = "交接班净销量口径" if uses_shift_volume else "订单明细口径（未补录交接班）"
    shift_report = _shift_report_data(shift_input)
    if shift_report and not uses_shift_volume:
        volume_source = "订单明细口径；油机班报毛走字/净销量见下方口径对照"

    wb = Workbook()
    ws = wb.active
    ws.title = "销售快报"
    _title(ws, f"{date} {station_name}销售日报", 8)

    _summary_card(ws, 3, 1, 2, "总销量(L)", total_volume, VOLUME_FORMAT)
    _summary_card(ws, 3, 3, 2, "油品销售额", summary.fuel_paid_amount)
    _summary_card(ws, 3, 5, 2, "充值金额", summary.recharge_amount)
    _summary_card(ws, 3, 7, 2, "有效订单", summary.total_fuel_orders, COUNT_FORMAT)

    _section(ws, 7, "油品销售明细", 1, 8)
    _header_row(ws, 8, ["品名", "今日销量", "吨数", "前日销量", "增减情况", "累计吨数", "订单数", "口径说明"])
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
        "交接班口径需补录",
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

    # 单系列柱状图：分类轴为油品名，varyColors 逐柱配色，无图例，带数据标签
    chart = BarChart()
    chart.type = "col"
    chart.title = "油品销量"
    data = Reference(ws, min_col=2, min_row=8, max_row=row_idx - 1)
    cats = Reference(ws, min_col=1, min_row=9, max_row=row_idx - 1)
    chart.add_data(data, titles_from_data=True)
    chart.set_categories(cats)
    chart.varyColors = True
    chart.legend = None
    chart.dataLabels = DataLabelList()
    chart.dataLabels.showVal = True
    chart.gapWidth = 60
    chart.height = 8
    chart.width = 16
    ws.add_chart(chart, "J3")

    ws["A15"] = "说明"
    ws["A15"].fill = SECTION_FILL
    ws["A15"].font = SECTION_FONT
    ws.merge_cells("A15:H15")
    ws["A16"] = f"当前销量来源：{volume_source}。前日销量、增减情况和累计吨数需要历史日报或本地数据库；缺失时不写 0，避免误导站长。累计吨数自本地最早业务日起算，非开站累计。"
    ws.merge_cells("A16:H16")
    ws["A16"].fill = NOTE_FILL
    ws["A16"].font = SMALL_FONT
    ws["A16"].alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[16].height = 44

    if shift_report:
        # 双口径并列：油机毛走字 + 净销量（毛-回罐补录）+ 订单口径，三口径差异并列可见
        _section(ws, 18, "销量口径对照（油机毛走字 / 净销量 / 订单口径）", 1, 8)
        _header_row(ws, 19, ["油品", "油机毛走字/L", "回罐补录/L", "净销量/L", "订单口径/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"])
        compare_row = 20
        for row_values in _shift_volume_comparison(shift_input, shift_report, summary):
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
    _title(detail, "快报明细", 8)
    # 过滤未启用油品（销量和应收都为 0 的行，如 -10#）
    oil_sales_rows = [
        row
        for row in (shift_report or {}).get("oils") or []
        if _num(row.get("volume")) or _num(row.get("receivable_amount"))
    ]
    price_detail_rows = _shift_price_detail_rows(shift_input, density)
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
                    item["traffic_count"],
                    item["cumulative_tons"],
                    "人工补录",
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
        _header_row(detail, 3, ["项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数"])
        detail.append(
            [
                "待录入",
                "交接班单价明细",
                "",
                "",
                "待导入历史",
                "待导入历史",
                "",
                "客户快报明细来自交接班单价/走字明细；订单明细不能直接复原客户快报明细。",
            ]
        )
    _style_table(detail, 3, detail.max_row, 1, 8)
    uses_shift_oil_rows = bool(oil_sales_rows) and not price_detail_rows
    if uses_shift_oil_rows and shift_report.get("oil_total"):
        for cell in detail[detail.max_row]:
            cell.fill = TOTAL_FILL
            cell.font = HEADER_FONT
    else:
        for row in range(4, detail.max_row + 1):
            for col in [5, 6, 8]:
                detail.cell(row, col).fill = INPUT_FILL

    _set_widths(ws, {"A": 14, "B": 15, "C": 13, "D": 16, "E": 16, "F": 16, "G": 12, "H": 40})
    _set_widths(detail, {get_column_letter(i): width for i, width in enumerate([14, 12, 16, 13, 16, 16, 12, 16, 22], 1)})
    _finish_sheet(ws)
    _finish_sheet(detail)
    return _save(wb, output_dir / _report_filename("销售日报", order_workbook, shift_input))


def _return_oil_and_cash_values(order_workbook: OrderWorkbook, shift_input: dict[str, Any], summary: Any) -> tuple[Any, Any]:
    """收款明细"回罐油/交班现金"两列：接 return_oil 补录，无数据才"待录入"。

    回罐油金额 = 补录各油品升数 × 油机价（班报 oils.machine_price；无班报用订单实付均价）。
    交班现金 = return_oil 补录 cash_actual，其次交接班保存的 cash_actual。
    """
    supplement = shift_input.get("return_oil_supplement") or {}
    liters_by_oil: dict[str, float] = {}
    for row in supplement.get("rows") or []:
        oil = str(row.get("oil") or "").strip()
        if not oil or row.get("liters") in (None, ""):
            continue
        key = normalize_oil_name(oil)
        liters_by_oil[key] = round(liters_by_oil.get(key, 0.0) + _num(row.get("liters")), 2)
    if not liters_by_oil:
        # 无按油品补录时回退旧的按枪回罐录入
        for row in shift_input.get("gun_rows", []) or []:
            if row.get("returned_liters") in (None, ""):
                continue
            key = normalize_oil_name(row.get("oil", ""))
            liters_by_oil[key] = round(liters_by_oil.get(key, 0.0) + _num(row.get("returned_liters")), 2)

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

    return_oil_amount: Any = "待录入"
    if liters_by_oil and all(oil in price_by_oil for oil in liters_by_oil):
        return_oil_amount = round(sum(liters * price_by_oil[oil] for oil, liters in liters_by_oil.items()), 2)

    cash_actual = supplement.get("cash_actual")
    if cash_actual in (None, ""):
        cash_actual = shift_input.get("cash_actual")
    cash_value: Any = "待录入" if cash_actual in (None, "") else _num(cash_actual)
    return return_oil_amount, cash_value


def _write_payment_report(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: Path) -> Path:
    summary = build_dashboard_summary(order_workbook)
    payment_columns = _payment_columns_from_orders(order_workbook, shift_input.get("payment_mapping"))
    non_oil_supplement = shift_input.get("non_oil_supplement") or {}
    has_non_oil_supplement = "cash_amount" in non_oil_supplement
    non_oil_amount = (
        _num(non_oil_supplement.get("cash_amount"))
        if has_non_oil_supplement
        else summary.store_amount
    )
    if has_non_oil_supplement:
        payment_method = str(non_oil_supplement.get("payment_method") or "现金")
        if "会员" in payment_method or "储值" in payment_method:
            payment_columns["非油品销售"]["本站会员卡消费"] = non_oil_amount
        elif "富友" in payment_method:
            payment_columns["非油品销售"]["富友收款"] = non_oil_amount
        elif "易宝" in payment_method or "微信" in payment_method or "支付宝" in payment_method:
            payment_columns["非油品销售"]["易宝收款"] = non_oil_amount
        elif "电汇" in payment_method or "对公" in payment_method:
            payment_columns["非油品销售"]["电汇"] = non_oil_amount
        else:
            payment_columns["非油品销售"]["现金"] = non_oil_amount
    store_items = _store_item_rows(order_workbook)
    store_quantity = round(sum(item["quantity"] for item in store_items), 2)
    store_status = (
        "人工/POS补录"
        if has_non_oil_supplement
        else "积分/免单记录已列明"
        if store_items and summary.store_amount == 0
        else "订单明细已统计"
    )
    return_oil_amount, shift_cash_actual = _return_oil_and_cash_values(order_workbook, shift_input, summary)
    date = _date_text(order_workbook, shift_input.get("business_date"))

    wb = Workbook()
    ws = wb.active
    ws.title = "收款明细"
    station_name = str(shift_input.get("station_name") or "盈曦建北加油站")
    _title(ws, f"{date} {station_name}班结收款明细", 10)

    _summary_card(ws, 3, 1, 2, "油品销售", summary.fuel_paid_amount)
    _summary_card(ws, 3, 3, 2, "实收合计", summary.paid_amount - summary.store_amount + non_oil_amount)
    _summary_card(ws, 3, 5, 2, "会员充值", summary.recharge_amount)
    _summary_card(ws, 3, 7, 2, "剔除订单", summary.excluded_fuel_orders, COUNT_FORMAT)

    _section(ws, 7, "订单收款汇总", 1, 10)
    _header_row(ws, 8, ["类别", "销售数量", "应收金额", "实收金额", "差额", "回罐油", "交班现金", "状态"])

    def summary_row(
        label: str,
        volume: float,
        receivable: float,
        paid: float,
        status: str,
        return_oil: Any = "待录入",
        cash_actual: Any = "待录入",
    ) -> list[Any]:
        return [
            label,
            volume if volume else 0,
            receivable,
            paid,
            round((receivable or paid) - paid, 2),
            return_oil,
            cash_actual,
            status,
        ]

    data_rows = [
        summary_row("油品销售", summary.total_volume_liters, summary.fuel_receivable_amount, summary.fuel_paid_amount, "需补录交接班", return_oil_amount, shift_cash_actual),
        summary_row("会员充值", 0, summary.recharge_amount, summary.recharge_amount, "订单明细已统计"),
        summary_row("非油品销售", store_quantity, non_oil_amount, non_oil_amount, store_status),
    ]
    for data in data_rows:
        ws.append(data)
    ws.append([
        "合计",
        summary.total_volume_liters,
        round(sum(_num(row[2]) for row in data_rows), 2),
        round(sum(_num(row[3]) for row in data_rows), 2),
        round(sum(_num(row[4]) for row in data_rows), 2),
        return_oil_amount,
        shift_cash_actual,
        "待站长复核",
    ])
    _style_table(ws, 8, 12, 1, 8)
    for row in range(9, 13):
        ws.cell(row, 2).number_format = VOLUME_FORMAT
        for col in [3, 4, 5]:
            ws.cell(row, col).number_format = MONEY_FORMAT
        for col in [6, 7, 8]:
            ws.cell(row, col).fill = INPUT_FILL
    for cell in ws[12]:
        cell.fill = TOTAL_FILL
        cell.font = HEADER_FONT

    _section(ws, 14, "支付方式拆分", 1, 10)
    _header_row(ws, 15, ["类别", "现金", "会员卡", "富友", "易宝", "电汇", "第三方", "北国", "充值返利", "其他"])
    third_party_cols = ["滴滴", "团油", "抖音", "交行"]
    for label in ["油品销售", "会员充值", "非油品销售"]:
        cols = payment_columns[label]
        ws.append([
            label,
            cols["现金"],
            cols["本站会员卡消费"],
            cols["富友收款"],
            cols["易宝收款"],
            cols["电汇"],
            round(sum(cols[name] for name in third_party_cols), 2),
            cols["北国"],
            cols["充值返利"],
            cols["其他"],
        ])
    _style_table(ws, 15, 18, 1, 10)
    for row in range(16, 19):
        for col in range(2, 11):
            ws.cell(row, col).number_format = MONEY_FORMAT

    _section(ws, 22, "非油品/便利店明细", 1, 10)
    _header_row(ws, 23, ["订单号", "商品名称", "数量", "单价/积分", "支付方式", "订单状态", "实付金额", "口径说明"])
    detail_row = 24
    if store_items:
        for item in store_items:
            ws.append(
                [
                    item["order_no"],
                    item["name"],
                    item["quantity"],
                    item["unit_price"],
                    item["payment"],
                    item["status"],
                    item["paid"],
                    "有商品记录；金额按实付金额统计，积分折现金待业务确认",
                ]
            )
            detail_row += 1
    else:
        ws.append(["无便利店记录", "", 0, "", "", "", 0, "当前订单明细未提供非油品记录"])
        detail_row += 1
    _style_table(ws, 23, detail_row - 1, 1, 8)
    for row in range(24, detail_row):
        ws.cell(row, 3).number_format = COUNT_FORMAT
        ws.cell(row, 7).number_format = MONEY_FORMAT
        ws.cell(row, 4).fill = INPUT_FILL
        ws.cell(row, 8).fill = INPUT_FILL
        ws.row_dimensions[row].height = 42

    pending_start = detail_row + 2
    _section(ws, pending_start, "待补录数据", 1, 10)
    pending_rows = [
        ["交接班销量", "来自油枪走字", "影响销售日报合计和交接班表"],
        ["回罐油", "来自交接班录入", "影响收款明细备注和油品销售差异"],
        ["交班现金", "来自员工录入", "影响现金核对"],
        ["非油品销售金额", "来自便利店现金收款或积分折算规则", "当前订单明细只有积分/免单记录，无法折算现金"],
    ]
    ws.cell(pending_start + 1, 1, "项目")
    ws.cell(pending_start + 1, 2, "来源")
    ws.cell(pending_start + 1, 3, "影响")
    for row in pending_rows:
        ws.append(row)
    _style_table(ws, pending_start + 1, pending_start + 5, 1, 3)
    impact_header_row = pending_start + 1
    ws.merge_cells(start_row=impact_header_row, start_column=3, end_row=impact_header_row, end_column=10)
    impact_header = ws.cell(impact_header_row, 3)
    impact_header.fill = HEADER_FILL
    impact_header.font = HEADER_FONT
    impact_header.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for row in range(pending_start + 2, pending_start + 6):
        for col in range(3, 11):
            ws.cell(row, col).border = BORDER
        ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=10)
        ws.cell(row, 1).fill = INPUT_FILL
        impact_cell = ws.cell(row, 3)
        impact_cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True)
        display_width = sum(2 if ord(char) > 127 else 1 for char in str(impact_cell.value or ""))
        lines = max(1, -(-display_width // 72))
        ws.row_dimensions[row].height = max(32, lines * 18 + 10)

    _set_widths(ws, {"A": 22, "B": 18, "C": 14, "D": 16, "E": 14, "F": 15, "G": 15, "H": 36, "I": 13, "J": 13})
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
    _title(ws, f"{shift_input.get('station_name', '盈曦建北加油站')} 交接班表", 10)
    ws.merge_cells("A2:E2")
    ws["A2"] = f"站名：{shift_input.get('station_name', '')}"
    shift_report = _shift_report_data(shift_input)
    shift_start = (shift_report or {}).get("shift_start") or shift_input.get("shift_start", "")
    shift_end = (shift_report or {}).get("shift_end") or shift_input.get("shift_end", "")
    ws.merge_cells("F2:J2")
    ws["F2"] = f"班次：{shift_start} 至 {shift_end}"
    for cell in ["A2", "F2"]:
        ws[cell].font = HEADER_FONT
        ws[cell].fill = CARD_FILL
        ws[cell].alignment = Alignment(vertical="center")
    ws.row_dimensions[2].height = 30

    if shift_report:
        # 有综合班报：枪行数据源切换为班报泵码（含油价列），漏传油量列入异常提示
        headers = ["品种", "枪号", "油价", "接班字码", "交班字码", "走字数"]
        gun_rows = [
            {
                "oil": row.get("oil"),
                "gun_no": row.get("gun_no"),
                "price": row.get("price"),
                "start_meter": row.get("start_volume"),
                "end_meter": row.get("end_volume"),
                "walk_liters": row.get("volume"),
            }
            for row in shift_report.get("guns", [])
        ]
        gun_warnings = [
            f"{row.get('gun_no')}号枪漏传油量 {row.get('missed_volume')} 升，请核对油机采集。"
            for row in shift_report.get("guns", [])
            if _num(row.get("missed_volume")) > 0
        ]
    else:
        # 无班报：回退旧的交接班录入数据（兼容存量）
        headers = ["品种", "枪号", "接班字码", "交班字码", "走字数"]
        gun_rows, gun_warnings = calculate_gun_rows(shift_input.get("gun_rows", []))
    block_width = len(headers)
    _section(ws, 4, "油枪走字", 1, 10)
    _header_row(ws, 5, headers, 1)
    _header_row(ws, 5, headers, 1 + block_width)
    # 每栏 11 行；超过一栏容量时向右扩展更多栏，不再静默截断
    gun_columns = [gun_rows[index:index + 11] for index in range(0, max(len(gun_rows), 1), 11)]
    for block_index, source in enumerate(gun_columns):
        start_col = 1 + block_index * block_width
        if block_index >= 2:
            _header_row(ws, 5, headers, start_col)
        for offset, item in enumerate(source):
            row_idx = 6 + offset
            if shift_report:
                values = [
                    item.get("oil"),
                    item.get("gun_no"),
                    item.get("price"),
                    item.get("start_meter"),
                    item.get("end_meter"),
                    item.get("walk_liters"),
                ]
            else:
                has_readings = item.get("start_meter") not in (None, "") and item.get("end_meter") not in (None, "")
                readings = [item.get("start_meter"), item.get("end_meter"), item.get("walk_liters")] if has_readings else ["待录入", "待录入", "待录入"]
                values = [item.get("oil"), item.get("gun_no"), *readings]
            for i, value in enumerate(values):
                ws.cell(row_idx, start_col + i, value)
    gun_last_col = max(10, block_width * len(gun_columns))
    _style_table(ws, 5, 16, 1, gun_last_col)
    for row in range(6, 17):
        for col in range(block_width, gun_last_col + 1, block_width):
            ws.cell(row, col).fill = INPUT_FILL

    _section(ws, 18, "油罐库存", 1, 10)
    _header_row(ws, 19, ["罐号", "品种", "接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "站内移库", "交班油水总高", "交班净油升数", "差异"])
    tank_rows, tank_warnings = calculate_tank_rows(
        shift_input.get("tank_rows", []),
        _sales_by_oil(order_workbook),
        _num(shift_input.get("tank_difference_threshold")) or 100.0,
    )
    for item in tank_rows:
        if item.get("pending"):
            display_values = [
                item.get("tank_no"), item.get("oil"), "待录入", "待录入", "待录入",
                "待录入", "待录入", "待录入", "待录入", "待录入",
            ]
        else:
            display_values = [
                item.get("tank_no"),
                item.get("oil"),
                item.get("opening_total_height"),
                item.get("opening_water_height"),
                item.get("opening_liters"),
                item.get("incoming_liters"),
                item.get("transfer_liters"),
                item.get("closing_total_height"),
                item.get("closing_liters"),
                item.get("difference_liters"),
            ]
        ws.append([
            *display_values,
        ])
        row_idx = ws.max_row
    _style_table(ws, 19, max(ws.max_row, 20), 1, 10)

    warning_row = max(ws.max_row + 2, 26)
    _section(ws, warning_row, "异常提示", 1, 10)
    warnings = gun_warnings + tank_warnings or ["暂无阻断异常；交接班数据未录入时，本表作为员工填写模板使用。"]
    ws.merge_cells(start_row=warning_row + 1, start_column=1, end_row=warning_row + 1, end_column=10)
    warning_cell = ws.cell(warning_row + 1, 1, "；".join(warnings))
    warning_cell.fill = NOTE_FILL
    warning_cell.font = SMALL_FONT
    warning_cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[warning_row + 1].height = 48

    sign_row = warning_row + 3
    _section(ws, warning_row + 2, "签字确认", 1, 10)
    labels = ["交班班长", "接班班长", "收银员", "记账员"]
    values = [shift_input.get("handover_leader", ""), shift_input.get("takeover_leader", ""), shift_input.get("cashier", ""), shift_input.get("bookkeeper", "")]
    for index, (label, value) in enumerate(zip(labels, values)):
        col = 1 + index * 2
        ws.cell(sign_row, col, label)
        ws.cell(sign_row, col + 1, value or "待签字")
    _style_table(ws, sign_row, sign_row, 1, 8)
    for col in [2, 4, 6, 8]:
        ws.cell(sign_row, col).fill = INPUT_FILL

    _set_widths(ws, {"A": 12, "B": 11, "C": 16, "D": 16, "E": 13, "F": 12, "G": 11, "H": 16, "I": 16, "J": 17})
    if gun_last_col > 10:
        # 班报泵码为 6 列一栏（含油价），第二栏延伸到 K/L 列
        _set_widths(ws, {"K": 16, "L": 13})
    _finish_sheet(ws)
    return _save(wb, output_dir / _report_filename("油交接班表", order_workbook, shift_input))


def generate_reports(order_workbook: OrderWorkbook, shift_input: dict[str, Any], output_dir: str | Path) -> dict[str, Path]:
    target_dir = Path(output_dir)
    return {
        "sales_daily": _write_sales_report(order_workbook, shift_input, target_dir),
        "payment_detail": _write_payment_report(order_workbook, shift_input, target_dir),
        "shift_handover": _write_shift_report(order_workbook, shift_input, target_dir),
    }
