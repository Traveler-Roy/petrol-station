"""订单明细 Excel 的读取与结构/内容校验。

智能导入的预览、确认及同内容的再次预览共享进程内解析缓存（容量受限）；
以核对后的文件内容哈希为键，确认导入时再次校验磁盘文件哈希，
避免重复读取 Excel。缓存不跨进程、不跨内容，
任何复用前都必须重新核对文件哈希。
"""
from __future__ import annotations

import math
import threading
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from .models import OrderWorkbook, ValidationResult
from .order_status import recharge_status_warning


ORDER_CORE_SHEETS = {"油品", "加油卡充值"}
ORDER_SHEETS = ORDER_CORE_SHEETS | {"便利店"}
FUEL_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "应付金额", "实付金额", "订单状态", "枪号", "油号", "油量(升)"}
RECHARGE_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "应付金额", "实付金额"}
STORE_REQUIRED_COLUMNS = {"订单号", "支付时间", "支付方式", "商品名称", "数量"}
EMPTY_STORE_COLUMNS = ["订单号", "支付时间", "支付方式", "商品名称", "数量", "实付金额"]

REQUIRED_TEXT_COLUMNS = {
    "油品": ("订单号", "支付时间", "支付方式", "订单状态", "枪号", "油号"),
    "加油卡充值": ("订单号", "支付时间", "支付方式"),
    "便利店": ("订单号", "支付时间", "支付方式", "商品名称"),
}
REQUIRED_NUMERIC_COLUMNS = {
    "油品": ("应付金额", "实付金额", "油量(升)"),
    "加油卡充值": ("应付金额", "实付金额"),
    "便利店": ("数量",),
}
OPTIONAL_NUMERIC_COLUMNS = (
    "优惠金额", "本金支付", "赠金支付", "本次优惠价", "挂牌价", "单价/积分", "实付金额",
)

# F04：本系统已知的文本标识列。这些列强制按原始单元格类型读取，避免 pandas
# 列级数值推断把文本 "001" 变成 1、把 "013800000001" 变成浮点数而丢失前导零。
IDENTITY_COLUMNS = (
    "订单号",
    "商品条码",
    "客户子编号",
    "客户编号",
    "手机号",
    "卡号",
    "会员卡号",
    "油卡号",
    "充值卡号",
    "车牌号",
    "证件号",
    "身份证号",
)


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
    # header=None 先取 Excel 原始表头；否则 pandas 会把重复列自动改成
    # “实付金额.1”，使结构校验被绕过。
    raw_header = pd.read_excel(path, sheet_name=sheet_name, header=None, nrows=1)
    columns = _validated_header_columns(raw_header, label or str(sheet_name).strip())
    frame = pd.read_excel(path, sheet_name=sheet_name, dtype=_identity_dtypes(columns) or None)
    frame.columns = columns
    return _normalize_id_columns(frame).fillna("")


def _missing_columns(frame: pd.DataFrame, required: set[str]) -> list[str]:
    columns = {str(column).strip() for column in frame.columns}
    return sorted(required - columns)


def _id_text(value) -> str:
    """订单号等标识列统一转文本，避免长数字被 Excel/浮点显示为科学计数法。

    已由 Excel 自身存成数字的单元格按数值转文本（不承诺恢复前导零）；真正的
    文本单元格原样保留其前导零。
    """
    if value is None:
        return ""
    if isinstance(value, float):
        if math.isnan(value):
            return ""
        if value.is_integer():
            return str(int(value))
        return str(value).strip()
    return str(value).strip()


def _identity_dtypes(columns) -> dict[str, object]:
    """对存在的标识列强制 object 读取，保留文本/前导零。"""
    # dtype 映射必须使用 Excel 中的实际表头；同时用 strip 识别
    # 可兼容的表头外围空格。
    return {
        column: object
        for column in columns
        if str(column).strip() in IDENTITY_COLUMNS
    }


def _validated_header_columns(raw_header: pd.DataFrame, label: str) -> list[str]:
    if raw_header.empty:
        return []
    columns = ["" if _is_blank(value) else str(value).strip() for value in raw_header.iloc[0].tolist()]
    duplicate_columns = sorted({column for column in columns if column and columns.count(column) > 1})
    if duplicate_columns:
        raise ValueError(f"{label} sheet 存在重复字段：{'、'.join(duplicate_columns)}")
    return columns


def _normalize_id_columns(frame: pd.DataFrame) -> pd.DataFrame:
    """标识列统一转文本：保留原始文本，纯数值单元格去掉无意义的小数尾。"""
    identity_present = [name for name in IDENTITY_COLUMNS if name in frame.columns]
    if not identity_present:
        return frame
    frame = frame.copy()
    for name in identity_present:
        frame[name] = frame[name].map(_id_text)
    return frame


def _is_blank(value) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return not str(value).strip()


def _finite_number(value) -> bool:
    if _is_blank(value) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (TypeError, ValueError):
        return False


def _blank_mask(series: pd.Series) -> pd.Series:
    """Vectorized _is_blank：缺失值或去除空白后为空的单元格。"""
    try:
        text = series.astype(str).str.strip()
    except (TypeError, ValueError):
        text = series.map(lambda value: str(value).strip())
    return series.isna() | (text == "")


def _finite_number_mask(series: pd.Series) -> pd.Series:
    """Vectorized _finite_number，与标量判定保持同一口径。

    标量实现对 datetime 调 float() 会抛 TypeError（视为非有限数值），
    因此 datetime64 列整体判否；布尔值同样判否。解析失败退回逐格标量判定。
    """
    if pd.api.types.is_datetime64_any_dtype(series):
        return pd.Series(False, index=series.index)
    try:
        blank = _blank_mask(series)
        is_bool = series.map(lambda value: isinstance(value, bool))
        numeric = pd.to_numeric(series, errors="coerce")
        finite = pd.Series(
            np.isfinite(numeric.to_numpy(dtype="float64", na_value=np.nan)),
            index=series.index,
        )
        return ~blank & ~is_bool & finite
    except (TypeError, ValueError):
        return series.map(_finite_number)


def _row_messages(label: str, excel_row: Any, row: Any) -> list[str]:
    """单行内容校验的消息列表，顺序与历史实现完全一致。"""
    columns = row.index
    current: list[str] = []

    def add(message: str) -> None:
        current.append(message)

    for column in REQUIRED_TEXT_COLUMNS.get(label, ()):
        if column in columns and _is_blank(row[column]):
            add(f"{label} sheet 第 {excel_row} 行的{column}为空")
    for column in REQUIRED_NUMERIC_COLUMNS.get(label, ()):
        if column in columns and not _finite_number(row[column]):
            add(f"{label} sheet 第 {excel_row} 行的{column}不是有限数值：{row[column]!r}")
    for column in OPTIONAL_NUMERIC_COLUMNS:
        if column in columns and column not in REQUIRED_NUMERIC_COLUMNS.get(label, ()):
            value = row[column]
            # 客户原表用 "-" 表示可选拆分项未提供，其语义与空值一致，
            # 不得转为 0，也不应当作非法数值拒绝整个现行样本。
            optional_missing = _is_blank(value) or str(value).strip() == "-"
            if not optional_missing and not _finite_number(value):
                add(f"{label} sheet 第 {excel_row} 行的{column}不是有限数值：{value!r}")
    if "支付时间" in columns and not _is_blank(row["支付时间"]):
        if pd.isna(pd.to_datetime(row["支付时间"], errors="coerce")):
            add(f"{label} sheet 第 {excel_row} 行的支付时间无法解析：{row['支付时间']!r}")
    if label == "油品" and "油量(升)" in columns and _finite_number(row["油量(升)"]):
        if float(row["油量(升)"]) < 0:
            add(f"{label} sheet 第 {excel_row} 行的油量(升)不能为负数：{row['油量(升)']!r}")
    return current


def _unparseable_payment_mask(frame: pd.DataFrame) -> pd.Series:
    """Vectorized 支付时间可解析性预筛（空白单元格不在此列校验范围内）。

    向量化格式推断对异常格式比逐格 dateutil 更严格；一旦出现疑似不可
    解析的单元格，整列退回标量判定，保证与历史校验口径逐格一致。
    """
    series = frame["支付时间"]
    try:
        parsed = pd.to_datetime(series, errors="coerce")
    except (TypeError, ValueError):
        parsed = None
    if parsed is None:
        return series.map(
            lambda value: not _is_blank(value)
            and pd.isna(pd.to_datetime(value, errors="coerce"))
        )
    suspected = (~_blank_mask(series) & parsed.isna()).to_numpy(copy=True)
    if not suspected.any():
        return pd.Series(suspected, index=series.index)
    values = series.to_numpy()
    for position in np.flatnonzero(suspected):
        if not pd.isna(pd.to_datetime(values[position], errors="coerce")):
            suspected[position] = False
    return pd.Series(suspected, index=series.index)


def _failing_row_mask(label: str, frame: pd.DataFrame) -> pd.Series:
    """向量化预筛：True = 该行按标量规则至少会产生一条内容错误。"""
    columns = frame.columns
    failing = pd.Series(False, index=frame.index)
    for column in REQUIRED_TEXT_COLUMNS.get(label, ()):
        if column in columns:
            failing = failing | _blank_mask(frame[column])
    for column in REQUIRED_NUMERIC_COLUMNS.get(label, ()):
        if column in columns:
            failing = failing | ~_finite_number_mask(frame[column])
    for column in OPTIONAL_NUMERIC_COLUMNS:
        if column in columns and column not in REQUIRED_NUMERIC_COLUMNS.get(label, ()):
            series = frame[column]
            not_missing = ~_blank_mask(series) & (
                series.map(lambda v: str(v).strip()) != "-"
            )
            failing = failing | (not_missing & ~_finite_number_mask(series))
    if "支付时间" in columns:
        failing = failing | _unparseable_payment_mask(frame)
    if label == "油品" and "油量(升)" in columns:
        volume = frame["油量(升)"]
        with np.errstate(invalid="ignore"):
            try:
                negative = pd.to_numeric(volume, errors="coerce") < 0
            except (TypeError, ValueError):
                negative = volume.map(lambda v: _finite_number(v) and float(v) < 0)
        failing = failing | (_finite_number_mask(volume) & negative.fillna(False))
    return failing


def _row_content_errors(label: str, frame: pd.DataFrame) -> tuple[list[str], list[dict]]:
    """在导入前拒绝会被后续 coerce 成 0 或被持久化静默跳过的行。

    先用向量化预筛定位可疑行，再对可疑行走逐行标量判定生成与历史
    实现完全一致的消息文本与行号；无可疑行时不再逐行遍历。
    """
    errors: list[str] = []
    row_errors: list[dict] = []
    if frame.empty:
        return errors, row_errors
    failing = _failing_row_mask(label, frame)
    if not bool(failing.any()):
        return errors, row_errors
    for index, row in frame[failing].iterrows():
        excel_row = int(index) + 2 if isinstance(index, int) else str(index)
        current = _row_messages(label, excel_row, row)
        errors.extend(current)
        if current:
            row_errors.append({
                "sheet": label, "excel_row": excel_row, "row_index": int(index), "errors": current,
            })
    return errors, row_errors


def inspect_order_workbook(path: str | Path) -> tuple[ValidationResult, OrderWorkbook | None]:
    """Validate and parse an order workbook in one Excel open/read pass."""
    workbook_path = Path(path)
    errors: list[str] = []
    row_errors: list[dict] = []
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
                    # F04：先按表头确定标识列，再以 object 读取这些列，阻止
                    # pandas 列级数值推断把文本 "001"/"0138..." 变成数字。
                    raw_header = excel_file.parse(
                        sheet_name=sheet_name_map[label], header=None, nrows=1,
                    )
                    columns = _validated_header_columns(raw_header, label)
                    identity_dtypes = _identity_dtypes(columns)
                    frame = excel_file.parse(
                        sheet_name=sheet_name_map[label],
                        dtype=identity_dtypes or None,
                    )
                    frame.columns = columns
                    # 先规范化标识列（object → 文本，空值 → ""），再填充其余列，
                    # 避免在 object 列上 fillna 触发 pandas 的降型 FutureWarning。
                    frame = _normalize_id_columns(frame).fillna("")
                    frames[label] = frame
                except Exception as exc:
                    errors.append(f"无法读取{label} sheet：{exc}")
                    continue
                missing = _missing_columns(frame, required_by_sheet[label])
                if missing:
                    errors.append(f"{label} sheet 缺少字段：{'、'.join(missing)}")
                else:
                    content_errors, content_rows = _row_content_errors(label, frame)
                    errors.extend(content_errors)
                    row_errors.extend(content_rows)

            if "加油卡充值" in frames:
                status_warning = recharge_status_warning(frames["加油卡充值"])
                if status_warning:
                    warnings.append(status_warning)
            if "便利店" not in sheet_set:
                warnings.append("未发现便利店 sheet，便利店订单将按 0 统计。")
            for name in sorted(sheet_set - ORDER_SHEETS):
                warnings.append(f"发现未纳入统计的附加表：{name}。")

            validation = ValidationResult(
                ok=not errors, errors=errors, warnings=warnings,
                sheet_names=sheet_names, row_errors=row_errors,
            )
            structural_error_count = len(errors) - sum(len(item["errors"]) for item in row_errors)
            if structural_error_count:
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


def exclude_invalid_order_rows(workbook: OrderWorkbook, row_errors: list[dict]) -> OrderWorkbook:
    """Return a copy excluding exactly the rows disclosed by validation."""
    by_sheet: dict[str, set[int]] = {}
    for issue in row_errors:
        by_sheet.setdefault(str(issue["sheet"]), set()).add(int(issue["row_index"]))

    def cleaned(frame: pd.DataFrame, sheet: str) -> pd.DataFrame:
        return frame.drop(index=list(by_sheet.get(sheet, set())), errors="ignore").reset_index(drop=True).copy()

    return OrderWorkbook(
        path=workbook.path,
        fuel=cleaned(workbook.fuel, "油品"),
        recharge=cleaned(workbook.recharge, "加油卡充值"),
        store=cleaned(workbook.store, "便利店"),
        sheet_names=list(workbook.sheet_names),
    )


def validate_order_workbook(path: str | Path) -> ValidationResult:
    validation, _workbook = inspect_order_workbook(path)
    return validation


def load_order_workbook(path: str | Path) -> OrderWorkbook:
    validation, workbook = inspect_order_workbook(path)
    if not validation.ok or workbook is None:
        raise ValueError("；".join(validation.errors))
    return workbook


_WORKBOOK_PARSE_CACHE: "OrderedDict[str, tuple[ValidationResult, OrderWorkbook]]" = OrderedDict()
_WORKBOOK_PARSE_CACHE_LOCK = threading.Lock()
_WORKBOOK_PARSE_CACHE_LIMIT = 4
_WORKBOOK_PARSE_CACHE_MAX_CELLS = 1_000_000


def cache_order_workbook_parse(
    file_hash: str,
    validation: ValidationResult,
    workbook: OrderWorkbook,
) -> None:
    """按内容哈希缓存解析结果，供确认导入复用；超容量按 LRU 淘汰。"""
    if not file_hash:
        return
    cells = sum(
        len(frame) * len(frame.columns)
        for frame in (workbook.fuel, workbook.recharge, workbook.store)
    )
    if cells > _WORKBOOK_PARSE_CACHE_MAX_CELLS:
        return
    with _WORKBOOK_PARSE_CACHE_LOCK:
        _WORKBOOK_PARSE_CACHE[file_hash] = (validation, workbook)
        _WORKBOOK_PARSE_CACHE.move_to_end(file_hash)
        while len(_WORKBOOK_PARSE_CACHE) > _WORKBOOK_PARSE_CACHE_LIMIT:
            _WORKBOOK_PARSE_CACHE.popitem(last=False)


def get_cached_order_workbook_parse(
    file_hash: str,
) -> tuple[ValidationResult, OrderWorkbook] | None:
    with _WORKBOOK_PARSE_CACHE_LOCK:
        cached = _WORKBOOK_PARSE_CACHE.get(file_hash)
        if cached is not None:
            _WORKBOOK_PARSE_CACHE.move_to_end(file_hash)
        return cached


def clear_order_workbook_parse_cache() -> None:
    """清空解析缓存（测试与运维调试用）。"""
    with _WORKBOOK_PARSE_CACHE_LOCK:
        _WORKBOOK_PARSE_CACHE.clear()
