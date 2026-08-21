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


def _id_text(value) -> str:
    """订单号等标识列统一转文本，避免长数字被 Excel/浮点显示为科学计数法。"""
    if value is None:
        return ""
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value).strip()
    return str(value).strip()


def _normalize_id_columns(frame: pd.DataFrame) -> pd.DataFrame:
    if "订单号" in frame.columns:
        frame = frame.copy()
        frame["订单号"] = frame["订单号"].map(_id_text)
    return frame


def inspect_order_workbook(path: str | Path) -> tuple[ValidationResult, OrderWorkbook | None]:
    """Validate and parse an order workbook in one Excel open/read pass."""
    workbook_path = Path(path)
    errors: list[str] = []
    warnings: list[str] = []

    try:
        with pd.ExcelFile(workbook_path) as excel_file:
            actual_sheet_names = [str(name) for name in excel_file.sheet_names]
            sheet_names = [name.strip() for name in actual_sheet_names]
            try:
                sheet_name_map = _normalized_sheet_name_map(actual_sheet_names)
            except ValueError as exc:
                return ValidationResult(ok=False, errors=[str(exc)], sheet_names=sheet_names), None

            sheet_names = list(sheet_name_map)
            sheet_set = set(sheet_names)
            if not ORDER_CORE_SHEETS.issubset(sheet_set):
                joined_sheets = "、".join(sheet_names)
                if any("销售快报" in name or "快报明细" in name for name in sheet_names):
                    errors.append("当前文件像是销售日报，不是系统导出的订单明细。请在订单明细入口上传原始订单明细文件。")
                elif any("交接班" in name for name in sheet_names):
                    errors.append("当前文件像是油交接班表，不是系统导出的订单明细。交接班数据请在页面录入。")
                else:
                    errors.append(f"当前文件不是订单明细，缺少 sheet：{'、'.join(sorted(ORDER_CORE_SHEETS - sheet_set))}。已读取 sheet：{joined_sheets}")
                return ValidationResult(ok=False, errors=errors, sheet_names=sheet_names), None

            frames: dict[str, pd.DataFrame] = {}
            required_by_sheet = {
                "油品": FUEL_REQUIRED_COLUMNS,
                "加油卡充值": RECHARGE_REQUIRED_COLUMNS,
                "便利店": STORE_REQUIRED_COLUMNS,
            }
            for label in ["油品", "加油卡充值", "便利店"]:
                if label not in sheet_set:
                    continue
                try:
                    frame = excel_file.parse(sheet_name=sheet_name_map[label]).fillna("")
                    columns = [str(column).strip() for column in frame.columns]
                    duplicates = sorted({column for column in columns if columns.count(column) > 1})
                    if duplicates:
                        raise ValueError(f"{label} sheet 存在重复字段：{'、'.join(duplicates)}")
                    frame.columns = columns
                    frames[label] = _normalize_id_columns(frame)
                except Exception as exc:
                    errors.append(f"无法读取{label} sheet：{exc}")
                    continue
                missing = _missing_columns(frame, required_by_sheet[label])
                if missing:
                    errors.append(f"{label} sheet 缺少字段：{'、'.join(missing)}")

            if "便利店" not in sheet_set:
                warnings.append("未发现便利店 sheet，便利店订单将按 0 统计。")
            for name in sorted(sheet_set - ORDER_SHEETS):
                warnings.append(f"发现未纳入统计的附加表：{name}。")

            validation = ValidationResult(ok=not errors, errors=errors, warnings=warnings, sheet_names=sheet_names)
            if not validation.ok:
                return validation, None
            return validation, OrderWorkbook(
                path=str(workbook_path),
                fuel=frames["油品"],
                recharge=frames["加油卡充值"],
                store=frames.get("便利店", pd.DataFrame(columns=EMPTY_STORE_COLUMNS)),
                sheet_names=sheet_names,
            )
    except Exception as exc:
        return ValidationResult(ok=False, errors=[f"无法读取 Excel 文件：{exc}"], sheet_names=[]), None


def validate_order_workbook(path: str | Path) -> ValidationResult:
    validation, _workbook = inspect_order_workbook(path)
    return validation


def load_order_workbook(path: str | Path) -> OrderWorkbook:
    validation, workbook = inspect_order_workbook(path)
    if not validation.ok or workbook is None:
        raise ValueError("；".join(validation.errors))
    return workbook
