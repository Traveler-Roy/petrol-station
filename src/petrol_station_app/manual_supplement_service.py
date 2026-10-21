"""Business rules and application workflows for manual supplements.

This module deliberately has no HTTP dependency.  It turns user supplied
supplement facts into canonical persisted facts and assembles the supplement
view used by the business-day API.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any

from .analytics import build_dashboard_summary
from .business_date_policy import BusinessDatePolicy
from .manual_supplement_query_service import (
    ManualSupplementQueryService,
    ManualSupplementWriteService,
    SupplementMutationValidationError,
)
from .order_record_query_service import OrderRecordQueryService
from .report_calculations import price_detail_basis_signature
from .report_service import assemble_report_input, order_payment_reference
from .revision_service import RevisionConflictError
from .shift_query_service import ShiftQueryService
from .shift_report_query_service import ShiftReportQueryService
from .shift_workflow_service import SHIFT_OBJECT_KEY
from .supplement_requirements import build_supplement_requirements


class SupplementValidationError(ValueError):
    """The submitted supplement cannot become a domain fact."""


class SupplementNotFoundError(ValueError):
    """A supplement operation requires an order-backed business day."""


_PAYMENT_REVIEW_FIELDS = (
    "fuel_cash",
    "fuel_fuyou",
    "recharge_cash",
    "recharge_fuyou",
    "recharge_refund",
)
_NON_OIL_CHANNELS = ("现金", "富友", "易宝", "会员卡", "电汇")
_SUPPLEMENT_OILS = {"92#", "95#", "0#"}
_CLASSIFIED_SALES_FIELDS = ("cash", "ic_card", "bank_card", "third_party", "other")
_REPORT_SIGNATURE_FIELDS = ("handover_leader", "takeover_leader", "cashier", "bookkeeper")
SUPPLEMENT_CATEGORIES = frozenset(
    {
        "non_oil",
        "price_detail",
        "recharge_adjustment",
        "payment_review",
        "return_oil",
        "classified_sales",
        "report_signatures",
    }
)


def _error(message: str) -> SupplementValidationError:
    return SupplementValidationError(message)


def _require_finite_number(
    value: Any, label: str, *, minimum: float | None = None, integer: bool = False
) -> float:
    if isinstance(value, bool) or value in (None, ""):
        raise _error(f"{label}需为数字。")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise _error(f"{label}需为数字。") from None
    if not math.isfinite(number):
        raise _error(f"{label}需为有限数字。")
    if minimum is not None and number < minimum:
        raise _error(f"{label}需不小于 {minimum:g}。")
    if integer and number != int(number):
        raise _error(f"{label}需为整数。")
    return number


def _reject_non_finite_values(value: Any, label: str) -> None:
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _error(f"{label}包含非有限数字。")
    elif isinstance(value, dict):
        for key, item in value.items():
            _reject_non_finite_values(item, f"{label}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_non_finite_values(item, f"{label}[{index}]")


def _valid_payment_review(record: dict[str, Any] | None) -> bool:
    if not isinstance(record, dict) or not isinstance(record.get("data"), dict):
        return False
    data = record["data"]
    supplied = [
        data.get(field)
        for field in _PAYMENT_REVIEW_FIELDS
        if data.get(field) not in (None, "")
    ]
    if data.get("confirmed_without_changes") is True:
        return not supplied
    if not supplied:
        return False
    try:
        return all(
            math.isfinite(float(value)) and float(value) >= 0 for value in supplied
        )
    except (TypeError, ValueError):
        return False


def _canonicalize_price_detail_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise _error("快报单价明细格式不正确。")
    if not data["rows"]:
        raise _error("快报单价明细至少需要一行数据。")
    if len(data["rows"]) > 100:
        raise _error("快报单价明细最多允许 100 行。")
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(data["rows"], 1):
        if not isinstance(raw, dict):
            raise _error(f"第 {index} 行快报明细格式不正确。")
        oil = str(raw.get("oil") or "").strip()
        if oil not in _SUPPLEMENT_OILS:
            raise _error(f"第 {index} 行油品需为 92#、95# 或 0#。")
        row = {
            "oil": oil,
            "unit_price": _require_finite_number(
                raw.get("unit_price"), f"第 {index} 行单价", minimum=0
            ),
            "today_volume": _require_finite_number(
                raw.get("today_volume"), f"第 {index} 行今日销量", minimum=0
            ),
        }
        traffic = raw.get("traffic_count")
        row["traffic_count"] = (
            traffic
            if traffic in (None, "")
            else int(
                _require_finite_number(
                    traffic, f"第 {index} 行车流量", minimum=0, integer=True
                )
            )
        )
        for field, label in (("previous_volume", "前日销量"),):
            value = raw.get(field)
            row[field] = (
                value
                if value in (None, "", "待导入历史")
                else _require_finite_number(value, f"第 {index} 行{label}", minimum=0)
            )
        rows.append(row)
    return {"rows": rows}


def _canonicalize_return_oil_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _error("回罐补录格式不正确。")
    raw_rows = data.get("rows", [])
    if raw_rows is None:
        raw_rows = []
    if not isinstance(raw_rows, list):
        raise _error("回罐补录明细格式不正确。")
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_rows, 1):
        if not isinstance(raw, dict):
            raise _error(f"第 {index} 行回罐记录格式不正确。")
        oil = str(raw.get("oil") or "").strip()
        if oil not in _SUPPLEMENT_OILS:
            raise _error(f"第 {index} 行回罐油品需为 92#、95# 或 0#。")
        rows.append(
            {
                **raw,
                "oil": oil,
                "liters": _require_finite_number(
                    raw.get("liters"), f"第 {index} 行回罐升数", minimum=0
                ),
            }
        )
    normalized = {**data, "rows": rows}
    if data.get("cash_actual") not in (None, ""):
        normalized["cash_actual"] = _require_finite_number(
            data.get("cash_actual"), "交班现金", minimum=0
        )
    return normalized


def _canonicalize_report_signatures_data(data: Any) -> dict[str, str]:
    if not isinstance(data, dict) or not data or any(field not in _REPORT_SIGNATURE_FIELDS for field in data):
        raise _error("报表签字人员格式不正确。")
    normalized: dict[str, str] = {}
    for field, value in data.items():
        if not isinstance(value, str):
            raise _error("报表签字人员姓名需为文字。")
        name = value.strip()
        if len(name) > 50 or any(ord(character) < 32 or ord(character) == 127 for character in name):
            raise _error("报表签字人员姓名最多50字，不能包含换行或控制字符。")
        normalized[field] = name
    return normalized


def _canonicalize_non_oil_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict):
        raise _error("非油品补录格式不正确。")

    def amount(value: Any, field: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise _error(f"非油品{field}需为数字。") from None
        if not math.isfinite(number) or number < 0:
            raise _error(f"非油品{field}需为非负数字。")
        return round(number, 2)

    normalized = dict(data)
    amounts = data.get("amounts")
    if amounts is not None:
        if not isinstance(amounts, dict):
            raise _error("非油品分项格式不正确。")
        channel_amounts: dict[str, float] = {}
        for name, raw in amounts.items():
            channel = str(name).strip()
            if channel not in _NON_OIL_CHANNELS:
                raise _error(f"不支持的非油品收款渠道：{name}")
            value = amount(raw, channel)
            if value > 0:
                channel_amounts[channel] = value
        total = round(sum(channel_amounts.values()), 2)
        supplied = data.get("cash_amount")
        if supplied not in (None, "") and amount(supplied, "合计") != total:
            raise _error("非油品合计金额必须等于各渠道分项之和。")
        normalized.update(
            {"amounts": channel_amounts, "cash_amount": total, "payment_method": "分项"}
        )
        if total == 0 and data.get("manual_confirmed") is not True:
            raise _error("零元非油品补录需明确确认当天无非油销售。")
        return normalized
    normalized["cash_amount"] = amount(data.get("cash_amount", 0), "金额")
    if normalized["cash_amount"] == 0 and data.get("manual_confirmed") is not True:
        raise _error("零元非油品补录需明确确认当天无非油销售。")
    return normalized


def _canonicalize_classified_sales_data(data: Any) -> dict[str, Any]:
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise _error("分类收款明细格式不正确。")
    if not data["rows"]:
        raise _error("分类收款明细至少需要一行数据。")
    if len(data["rows"]) > 100:
        raise _error("分类收款明细最多允许 100 行。")

    def number(value: Any, label: str, *, positive: bool = False) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise _error(f"{label}需为数字。") from None
        if not math.isfinite(result) or result < 0 or (positive and result <= 0):
            raise _error(f"{label}需为{'正数' if positive else '非负数字'}。")
        return round(result, 2)

    confirmed = data.get("confirmed", data.get("status", "confirmed") == "confirmed")
    if not isinstance(confirmed, bool) or data.get("status", "confirmed") not in (
        "draft",
        "confirmed",
    ):
        raise _error("分类收款明细确认状态不正确。")
    imbalance_note = str(data.get("imbalance_note") or "").strip()
    rows: list[dict[str, Any]] = []
    for index, row in enumerate(data["rows"], 1):
        if not isinstance(row, dict):
            raise _error(f"分类收款明细第 {index} 行格式不正确。")
        oil = str(row.get("oil") or "").strip()
        if oil not in _SUPPLEMENT_OILS:
            raise _error(f"分类收款明细第 {index} 行油品需为 92#、95# 或 0#。")
        normalized = {
            "oil": oil,
            "unit_price": number(
                row.get("unit_price"), f"第 {index} 行单价", positive=True
            ),
            "returned": number(row.get("returned", 0), f"第 {index} 行回罐"),
        }
        # 客户实际表按“总走字+回罐”录入，净销量=总走字-回罐；
        # 旧格式只给净销量时，用 回罐+净销量 推导总走字，保持旧数据口径不变。
        if row.get("walk_volume") not in (None, ""):
            walk = number(row.get("walk_volume"), f"第 {index} 行总走字数")
            if normalized["returned"] > walk:
                raise _error(f"分类收款明细第 {index} 行回罐不能大于总走字数。")
            normalized["net_volume"] = round(walk - normalized["returned"], 2)
        elif row.get("net_volume") not in (None, ""):
            normalized["net_volume"] = number(
                row.get("net_volume"), f"第 {index} 行净销量"
            )
        else:
            raise _error(f"分类收款明细第 {index} 行需填写总走字数或净销量。")
        normalized["walk_volume"] = round(
            normalized["returned"] + normalized["net_volume"], 2
        )
        for field in _CLASSIFIED_SALES_FIELDS:
            normalized[field] = number(row.get(field, 0), f"第 {index} 行渠道升数")
        normalized["channel_difference"] = round(
            sum(normalized[field] for field in _CLASSIFIED_SALES_FIELDS)
            - normalized["net_volume"],
            2,
        )
        if (
            confirmed
            and normalized["returned"] <= 0
            and normalized["net_volume"] <= 0
            and not any(normalized[field] > 0 for field in _CLASSIFIED_SALES_FIELDS)
        ):
            raise _error(f"分类收款明细第 {index} 行没有销量或回罐数据。")
        if (
            confirmed
            and abs(normalized["channel_difference"]) > 0.01
            and not imbalance_note
        ):
            raise _error(
                f"分类收款明细第 {index} 行渠道合计与净销量不平衡，"
                "请暂存或填写差异原因后确认。"
            )
        rows.append(normalized)
    return {
        "status": "confirmed" if confirmed else "draft",
        "confirmed": confirmed,
        "rows": rows,
        "note": str(data.get("note") or "").strip(),
        "imbalance_note": imbalance_note,
        "revision_reason": str(data.get("revision_reason") or "").strip(),
    }


class ManualSupplementService:
    """Application boundary for supplement validation, persistence and views."""

    def __init__(self, *, require_active_station: bool = False):
        self.require_active_station = require_active_station

    def payment_preview(
        self,
        workbook: Any,
        summary: Any,
        shift_report: dict[str, Any] | None,
        supplements: dict[str, dict[str, Any]],
    ) -> dict[str, Any]:
        summary_value = summary if isinstance(summary, dict) else asdict(summary)
        preview: dict[str, Any] = {
            "by_payment_method": order_payment_reference(workbook),
            "payment_review": (supplements.get("payment_review") or {}).get("data")
            or {},
            "volume_dual": None,
        }
        meter_liters = float(
            ((shift_report or {}).get("gun_total") or {}).get("volume") or 0
        )
        if shift_report is not None and meter_liters:
            order_liters = float(summary_value.get("total_volume_liters") or 0)
            preview["volume_dual"] = {
                "order_liters": round(order_liters, 2),
                "meter_liters": round(meter_liters, 2),
                "delta": round(meter_liters - order_liters, 2),
            }
        return preview

    def view(self, station_name: str, business_date: str) -> dict[str, Any]:
        snapshot = ManualSupplementQueryService().snapshot(
            station_name, business_date
        )
        supplements = snapshot['supplements']
        workbook = OrderRecordQueryService().load_business_day_workbook(
            station_name, business_date
        )
        requirements: list[dict[str, Any]] = []
        payment_preview: dict[str, Any] | None = None
        if workbook is not None:
            summary = build_dashboard_summary(workbook)
            shift_report = ShiftReportQueryService().for_business_day(
                business_date, station_name
            )
            requirements = build_supplement_requirements(
                workbook,
                summary,
                shift_report,
                supplements,
                ShiftQueryService().for_business_day(
                    business_date, station_name, SHIFT_OBJECT_KEY
                ),
                station_name=station_name,
            )
            payment_preview = self.payment_preview(
                workbook, summary, shift_report, supplements
            )
        return {
            "business_date": business_date,
            "supplements": supplements,
            "supplement_revisions": snapshot['supplement_revisions'],
            "mutation_permissions": BusinessDatePolicy().permissions(business_date),
            "supplement_requirements": requirements,
            "payment_preview": payment_preview,
        }

    def save(
        self,
        station_name: str,
        business_date: str,
        category: str,
        data: Any,
        *,
        recorded_by: str = "",
        reason: str = "",
        expected_revision: int | None = None,
    ) -> dict[str, Any]:
        if category not in SUPPLEMENT_CATEGORIES:
            raise SupplementValidationError(f"不支持的补录类别：{category}")
        if category == "payment_review" and not _valid_payment_review({"data": data}):
            raise SupplementValidationError(
                "收款对账无效：请勾选“无需修改，按系统值”，或至少填写一项现金、富友或充值退款的非负实际金额。"
            )
        _reject_non_finite_values(data, "补录")
        normalized = data
        if category == "non_oil":
            normalized = _canonicalize_non_oil_data(data)
        elif category == "classified_sales":
            normalized = _canonicalize_classified_sales_data(data)
        elif category == "return_oil":
            normalized = _canonicalize_return_oil_data(data)
        elif category == "report_signatures":
            normalized = _canonicalize_report_signatures_data(data)
        elif category == "price_detail":
            normalized = _canonicalize_price_detail_data(data)
            workbook = OrderRecordQueryService().load_business_day_workbook(
                station_name, business_date
            )
            if workbook is None:
                raise SupplementNotFoundError(
                    "该业务日没有可用订单数据，无法确认人工快报依据。"
                )
            saved_shift = ShiftQueryService().for_business_day(
                business_date, station_name, SHIFT_OBJECT_KEY
            )
            shift_report = ShiftReportQueryService().for_business_day(
                business_date, station_name
            )
            supplements = ManualSupplementQueryService().supplements_for_business_day(
                station_name, business_date
            )
            shift_input = assemble_report_input(
                business_date,
                station_name,
                "preview",
                workbook,
                saved_shift,
                shift_report,
                supplements,
                [],
            )
            normalized = {
                **normalized,
                "basis_signature": price_detail_basis_signature(workbook, shift_input),
            }
        try:
            supplement = ManualSupplementWriteService(require_active_station=self.require_active_station).save(
                business_date,
                category,
                normalized,
                recorded_by=recorded_by,
                reason=reason,
                station_name=station_name,
                expected_revision=expected_revision,
            )
        except RevisionConflictError:
            raise
        except SupplementMutationValidationError as exc:
            raise SupplementValidationError(str(exc)) from exc
        except ValueError as exc:
            raise SupplementNotFoundError(str(exc)) from exc
        return {"business_date": business_date, "supplement": supplement}

    def delete(
        self, station_name: str, business_date: str, category: str, *, expected_revision=None, reason=''
    ) -> dict[str, Any]:
        if category not in SUPPLEMENT_CATEGORIES:
            raise SupplementValidationError(f"不支持的补录类别：{category}")
        try:
            deleted = ManualSupplementWriteService(require_active_station=self.require_active_station).delete(
                business_date, category, station_name, expected_revision=expected_revision, reason=reason)
        except SupplementMutationValidationError as exc:
            raise SupplementValidationError(str(exc)) from exc
        if not deleted:
            raise SupplementNotFoundError("该补录不存在，无需删除。")
        return {"business_date": business_date, "deleted": category}
