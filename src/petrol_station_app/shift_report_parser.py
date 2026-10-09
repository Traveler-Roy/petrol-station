from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any

import pandas as pd
from openpyxl import load_workbook

from .models import ValidationResult


ORDER_SHEETS = {"油品", "加油卡充值", "便利店"}
SECTION_TITLES = {"油枪泵码表", "油品销售统计表", "油罐进销存统计表", "财务入账表"}

GUN_COLUMNS = {
    "枪号": "gun_no",
    "油品": "oil",
    "油价": "price",
    "起始金额": "start_amount",
    "截止金额": "end_amount",
    "金额合计": "amount_total",
    "起始油量": "start_volume",
    "截止油量": "end_volume",
    "汇总油量": "volume",
    "漏传油量": "missed_volume",
}

OIL_COLUMNS = {
    "油品": "oil",
    "油机价": "machine_price",
    "平均价": "avg_price",
    "最低价": "min_price",
    "应收总额": "receivable_amount",
    "会员优惠": "member_discount",
    "门店优惠": "store_discount",
    "优惠券": "coupon_discount",
    "优惠总额": "discount_total",
    "实收总额": "paid_amount",
    "合计升数": "volume",
    "优惠笔数": "discount_count",
}

SHIFT_DATE_RE = re.compile(r"班次[:：]\s*(\d{4}-\d{2}-\d{2})")
SHIFT_RANGE_RE = re.compile(r"(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})\s*~\s*(\d{2}-\d{2}\s+\d{2}:\d{2}:\d{2})")
VOLUME_TOLERANCE_LITERS = 0.5


@dataclass
class ShiftReport:
    path: str
    sheet_names: list[str]
    station_name: str = ""
    shift_label: str = ""
    shift_date: str = ""
    shift_start: str = ""
    shift_end: str = ""
    guns: list[dict[str, Any]] = field(default_factory=list)
    gun_total: dict[str, Any] = field(default_factory=dict)
    oils: list[dict[str, Any]] = field(default_factory=list)
    oil_total: dict[str, Any] = field(default_factory=dict)
    tanks: list[dict[str, Any]] = field(default_factory=list)
    tank_total: dict[str, Any] = field(default_factory=dict)
    finance: list[dict[str, Any]] = field(default_factory=list)
    finance_total: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _number(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sheet_names(path: Path) -> list[str]:
    try:
        with pd.ExcelFile(path) as excel_file:
            return [str(name).strip() for name in excel_file.sheet_names]
    except Exception as exc:
        raise ValueError(f"无法读取 Excel 文件：{exc}") from exc


def _read_grid(path: Path) -> list[list[Any]]:
    try:
        workbook = load_workbook(path, data_only=True, read_only=True)
    except Exception as exc:
        raise ValueError(f"无法读取 Excel 文件（综合班报表需为 xlsx 格式）：{exc}") from exc
    try:
        sheet = workbook[workbook.sheetnames[0]]
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    finally:
        workbook.close()


def _section_rows(grid: list[list[Any]], title: str) -> tuple[list[str], list[list[Any]]] | None:
    """Locate a section by its title row and return (header, data rows up to and incl. 合计)."""
    for index, row in enumerate(grid):
        if _text(row[0] if row else None) != title:
            continue
        body = [later for later in grid[index + 1 :] if any(_text(cell) for cell in later)]
        if not body:
            return None
        header = [_text(cell) for cell in body[0]]
        data: list[list[Any]] = []
        for later in body[1:]:
            first = _text(later[0] if later else None)
            if first in SECTION_TITLES:
                break
            data.append(later)
            if first == "合计":
                break
        return header, data
    return None


def _mapped_rows(header: list[str], data: list[list[Any]], columns: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    positions = {index: columns[name] for index, name in enumerate(header) if name in columns}
    rows: list[dict[str, Any]] = []
    total: dict[str, Any] = {}
    for raw in data:
        record: dict[str, Any] = {}
        for index, key in positions.items():
            value = raw[index] if index < len(raw) else None
            record[key] = _text(value) if key in {"oil"} else _number(value)
        if record.get("gun_no") is not None:
            record["gun_no"] = int(record["gun_no"])
        if record.get("discount_count") is not None:
            record["discount_count"] = int(record["discount_count"])
        if _text(raw[0] if raw else None) == "合计":
            total = record
        else:
            rows.append(record)
    return rows, total


def _raw_rows(header: list[str], data: list[list[Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    total: dict[str, Any] = {}
    for raw in data:
        record = {
            name: (_number(value) if _number(value) is not None else _text(value))
            for name, value in zip(header, raw)
            if name
        }
        if _text(raw[0] if raw else None) == "合计":
            total = record
        else:
            rows.append(record)
    return rows, total


def _parse(path: Path) -> ShiftReport:
    sheet_names = _sheet_names(path)
    if ORDER_SHEETS.issubset(set(sheet_names)):
        raise ValueError("当前文件像是订单明细，不是油机综合班报表。请在订单明细入口上传该文件。")
    if any("快报" in name or "销售日报" in name for name in sheet_names):
        raise ValueError("当前文件像是销售日报，不是油机综合班报表。请上传油机导出的综合班报表 xlsx 文件。")
    if any("交接班" in name for name in sheet_names):
        raise ValueError("当前文件像是油交接班表，不是油机综合班报表。请上传油机导出的综合班报表。")

    grid = _read_grid(path)
    report = ShiftReport(path=str(path), sheet_names=sheet_names)

    for row in grid[:5]:
        text = " ".join(_text(cell) for cell in row if _text(cell))
        if not text:
            continue
        title_match = re.match(r"^(.*?)\s*综合班报表", text)
        if title_match and not report.station_name:
            report.station_name = title_match.group(1).strip()
        date_match = SHIFT_DATE_RE.search(text)
        if date_match and not report.shift_date:
            report.shift_label = text
            report.shift_date = date_match.group(1)
            range_match = SHIFT_RANGE_RE.search(text)
            if range_match:
                report.shift_start = range_match.group(1)
                report.shift_end = range_match.group(2)

    if not report.shift_date:
        raise ValueError("未识别到班次标注日期（班次: YYYY-MM-DD …），当前文件不是油机综合班报表。")

    gun_section = _section_rows(grid, "油枪泵码表")
    if gun_section is None:
        raise ValueError("未找到“油枪泵码表”区块，当前文件不是油机综合班报表。")
    header, data = gun_section
    if "枪号" not in header or "汇总油量" not in header:
        raise ValueError("“油枪泵码表”表头缺少枪号/汇总油量列，当前文件不是油机综合班报表。")
    report.guns, report.gun_total = _mapped_rows(header, data, GUN_COLUMNS)

    oil_section = _section_rows(grid, "油品销售统计表")
    if oil_section is not None:
        header, data = oil_section
        report.oils, report.oil_total = _mapped_rows(header, data, OIL_COLUMNS)

    tank_section = _section_rows(grid, "油罐进销存统计表")
    if tank_section is not None:
        header, data = tank_section
        report.tanks, report.tank_total = _raw_rows(header, data)

    finance_section = _section_rows(grid, "财务入账表")
    if finance_section is not None:
        header, data = finance_section
        report.finance, report.finance_total = _raw_rows(header, data)

    report.warnings = _volume_warnings(report)
    return report


def _volume_warnings(report: ShiftReport) -> list[str]:
    warnings: list[str] = []
    gun_sum = round(sum(float(row.get("volume") or 0) for row in report.guns), 2)
    gun_total = _number(report.gun_total.get("volume"))
    if gun_total is not None and abs(gun_sum - gun_total) > VOLUME_TOLERANCE_LITERS:
        warnings.append(f"油枪汇总油量加总 {gun_sum} 升与合计行 {gun_total} 升差异超过 {VOLUME_TOLERANCE_LITERS} 升。")
    oil_sum = round(sum(float(row.get("volume") or 0) for row in report.oils), 2)
    oil_total = _number(report.oil_total.get("volume"))
    if oil_total is not None and abs(oil_sum - oil_total) > VOLUME_TOLERANCE_LITERS:
        warnings.append(f"油品合计升数加总 {oil_sum} 升与合计行 {oil_total} 升差异超过 {VOLUME_TOLERANCE_LITERS} 升。")
    if gun_total is not None and oil_total is not None and abs(gun_total - oil_total) > VOLUME_TOLERANCE_LITERS:
        warnings.append(f"油枪合计 {gun_total} 升与油品统计合计 {oil_total} 升不一致。")
    missed = [row for row in report.guns if float(row.get("missed_volume") or 0) > 0]
    if missed:
        guns_text = "、".join(str(row.get("gun_no")) for row in missed)
        warnings.append(f"{guns_text}号枪存在漏传油量，请核对油机采集。")
    return warnings


def validate_shift_report(path: str | Path) -> ValidationResult:
    workbook_path = Path(path)
    if not workbook_path.exists():
        return ValidationResult(ok=False, errors=[f"文件不存在：{workbook_path}"], sheet_names=[])
    try:
        report = _parse(workbook_path)
    except ValueError as exc:
        return ValidationResult(ok=False, errors=[str(exc)], sheet_names=[])
    errors: list[str] = []
    if not report.guns:
        errors.append("油枪泵码表中没有可用的油枪数据行。")
    return ValidationResult(ok=not errors, errors=errors, warnings=report.warnings, sheet_names=report.sheet_names)


def load_shift_report(path: str | Path) -> ShiftReport:
    workbook_path = Path(path)
    result = validate_shift_report(workbook_path)
    if not result.ok:
        raise ValueError("；".join(result.errors))
    return _parse(workbook_path)
