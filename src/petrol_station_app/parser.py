from __future__ import annotations

from pathlib import Path

import pandas as pd

from .models import OrderWorkbook, ValidationResult


ORDER_CORE_SHEETS = {"油品", "加油卡充值"}
ORDER_SHEETS = ORDER_CORE_SHEETS | {"便利店"}
FUEL_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"}
RECHARGE_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "应付金额", "实付金额"}
STORE_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "商品名称", "数量"}
EMPTY_STORE_COLUMNS = ["订单号", "支付时间", "支付方式", "商品名称", "数量", "实付金额"]


def _excel_sheet_names(path: Path) -> list[str]:
    if not path.exists():
        raise FileNotFoundError(path)
    with pd.ExcelFile(path) as excel_file:
        return [str(name) for name in excel_file.sheet_names]


def _normalized_sheet_name_map(sheet_names: list[str]) -> dict[str, str]:
    names: dict[str, str] = {}
    duplicates: set[str] = set()
    for sheet_name in sheet_names:
        actual_name = str(sheet_name)
        normalized_name = actual_name.strip()
        if normalized_name in names:
            duplicates.add(normalized_name)
        else:
            names[normalized_name] = actual_name
    if duplicates:
        raise ValueError(f"工作簿存在规范化后重复 sheet：{'、'.join(sorted(duplicates))}")
    return names


def _read_sheet(path: Path, sheet_name: str, label: str | None = None) -> pd.DataFrame:
    frame = pd.read_excel(path, sheet_name=sheet_name).fillna("")
    normalized_columns = [str(column).strip() for column in frame.columns]
    duplicate_columns = sorted({column for column in normalized_columns if normalized_columns.count(column) > 1})
    if duplicate_columns:
        raise ValueError(f"{label or str(sheet_name).strip()} sheet 存在重复字段：{'、'.join(duplicate_columns)}")
    frame.columns = normalized_columns
    return frame


def _missing_columns(frame: pd.DataFrame, required: set[str]) -> list[str]:
    columns = {str(column).strip() for column in frame.columns}
    return sorted(required - columns)


def validate_order_workbook(path: str | Path) -> ValidationResult:
    workbook_path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []

    try:
        actual_sheet_names = _excel_sheet_names(workbook_path)
    except Exception as exc:
        return ValidationResult(
            ok=False,
            errors=[f"无法读取 Excel 文件：{exc}"],
            sheet_names=[],
        )

    sheet_names = [str(name).strip() for name in actual_sheet_names]
    try:
        sheet_name_map = _normalized_sheet_name_map(actual_sheet_names)
    except ValueError as exc:
        return ValidationResult(ok=False, errors=[str(exc)], warnings=warnings, sheet_names=sheet_names)

    sheet_names = list(sheet_name_map)
    sheet_set = set(sheet_names)

    if ORDER_CORE_SHEETS.issubset(sheet_set):
        for label, required in [
            ("油品", FUEL_REQUIRED_COLUMNS),
            ("加油卡充值", RECHARGE_REQUIRED_COLUMNS),
        ]:
            try:
                frame = _read_sheet(workbook_path, sheet_name_map[label], label)
            except Exception as exc:
                errors.append(f"无法读取{label} sheet：{exc}")
                continue
            missing = _missing_columns(frame, required)
            if missing:
                errors.append(f"{label} sheet 缺少字段：{'、'.join(missing)}")

        if "便利店" in sheet_set:
            try:
                store = _read_sheet(workbook_path, sheet_name_map["便利店"], "便利店")
            except Exception as exc:
                errors.append(f"无法读取便利店 sheet：{exc}")
            else:
                missing = _missing_columns(store, STORE_REQUIRED_COLUMNS)
                if missing:
                    errors.append(f"便利店 sheet 缺少字段：{'、'.join(missing)}")
        else:
            warnings.append("未发现便利店 sheet，便利店订单将按 0 统计。")

        for name in sorted(sheet_set - ORDER_SHEETS):
            warnings.append(f"发现未纳入统计的附加表：{name}。")

        return ValidationResult(ok=not errors, errors=errors, warnings=warnings, sheet_names=sheet_names)

    joined_sheets = "、".join(sheet_names)
    if any("销售快报" in name or "快报明细" in name for name in sheet_names):
        errors.append("当前文件像是销售日报，不是系统导出的订单明细。请在订单明细入口上传原始订单明细文件。")
    elif any("交接班" in str(value) for value in sheet_names):
        errors.append("当前文件像是油交接班表，不是系统导出的订单明细。交接班数据请在页面录入。")
    else:
        errors.append(f"当前文件不是订单明细，缺少 sheet：{'、'.join(sorted(ORDER_CORE_SHEETS - sheet_set))}。已读取 sheet：{joined_sheets}")

    return ValidationResult(ok=False, errors=errors, warnings=warnings, sheet_names=sheet_names)


def load_order_workbook(path: str | Path) -> OrderWorkbook:
    workbook_path = Path(path)
    result = validate_order_workbook(workbook_path)
    if not result.ok:
        raise ValueError("；".join(result.errors))

    sheet_name_map = _normalized_sheet_name_map(_excel_sheet_names(workbook_path))

    return OrderWorkbook(
        path=str(workbook_path),
        fuel=_read_sheet(workbook_path, sheet_name_map["油品"], "油品"),
        recharge=_read_sheet(workbook_path, sheet_name_map["加油卡充值"], "加油卡充值"),
        store=(
            _read_sheet(workbook_path, sheet_name_map["便利店"], "便利店")
            if "便利店" in result.sheet_names
            else pd.DataFrame(columns=EMPTY_STORE_COLUMNS)
        ),
        sheet_names=result.sheet_names,
    )
