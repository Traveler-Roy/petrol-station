"""Business-day, supplements, shifts, dashboard, and preview HTTP APIs."""
from __future__ import annotations

from dataclasses import asdict
import math
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ..analytics import build_dashboard_summary, build_operational_analytics
from ..analytics_query_service import AnalyticsQueryService
from ..business_day_query_service import BusinessDayQueryService
from ..business_day_workflow_service import BusinessDayWorkflowService
from ..file_utils import business_date_text
from ..manual_supplement_query_service import ManualSupplementQueryService, ManualSupplementWriteService
from ..order_import_query_service import OrderImportQueryService
from ..order_record_query_service import OrderRecordQueryService
from ..parser import load_order_workbook
from ..paths import application_root
from ..reconciliation import build_reconciliation
from ..reference_import_service import ReferenceImportService
from ..report_batch_query_service import ReportBatchQueryService
from ..report_calculations import price_detail_basis_signature
from ..report_service import (
    assemble_report_input,
    handover_preview_model,
    order_payment_reference,
    payment_preview_model,
    sales_preview_model,
)
from ..revision_service import RevisionConflictError, RevisionService
from ..shift import default_shift_input
from ..shift_query_service import ShiftQueryService
from ..shift_report_import_service import ShiftReportImportService
from ..shift_report_query_service import ShiftReportQueryService
from ..shift_workflow_service import SHIFT_OBJECT_KEY, ShiftWorkflowService
from ..station_settings_service import StationSettingsService
from ..supplement_requirements import build_supplement_requirements
from ..upload_record_service import UploadRecordService
from .context import active_station

overview_router = APIRouter()
router = APIRouter()
_analytics_queries = AnalyticsQueryService()

class ShiftRequest(BaseModel):
    payload: dict
    expected_revision: Optional[int] = None


class SupplementRequest(BaseModel):
    data: dict
    recorded_by: str = ""
    reason: str = ""
    expected_revision: Optional[int] = None


class ConfirmShiftReportRequest(BaseModel):
    confirmed_by: str = ""


def _revision_conflict_response(exc: RevisionConflictError) -> JSONResponse:
    """F12：对象级并发冲突 409，带出当前修订号与服务端值供界面展示差异。"""
    return JSONResponse(
        status_code=409,
        content={
            "detail": {
                "code": "revision_conflict",
                "message": str(exc),
                "current_revision": exc.current_revision,
                "current_value": exc.current_value,
            }
        },
    )

def _business_day_report_payload(
    business_date: str, item: dict | None, include_files: bool = True
) -> dict:
    status = str((item or {}).get("status") or "none")
    needs_regeneration = bool((item or {}).get("needs_regeneration"))
    has_current_reports = bool(item and item.get("reports")) and not needs_regeneration and status == "valid"
    report_status = {
        "generated": has_current_reports,
        "report_basis": (item or {}).get("report_basis") or "orders_and_shift",
        "needs_regeneration": needs_regeneration,
    }
    if not include_files:
        return report_status
    report_status = {
        **report_status,
        "status": status,
        "failure_reason": str((item or {}).get("failure_reason") or ""),
    }
    if item is None or needs_regeneration or status != "valid":
        return {**report_status, "business_date": business_date, "files": {}}

    batch_id = Path(str(item.get("folder") or "")).name
    report_paths = item.get("report_paths") or {}
    files = {
        report_type: {
            "filename": filename,
            "download_url": f"/api/reports/file/{batch_id}/{filename}",
        }
        for report_type, filename in (item.get("reports") or {}).items()
        if report_type in report_paths
    }
    return {
        **report_status,
        "generated": bool(files),
        "business_date": business_date,
        "time": item.get("time") or "",
        "files": files,
    }
def _latest_business_day_report(business_date: str, station_name: str) -> dict:
    item = ReportBatchQueryService().latest_for_business_days(station_name, [business_date]).get(business_date_text(business_date))
    return _business_day_report_payload(business_date, item)


def _business_day_payload(
    business_date: str,
    station_name: str | None = None,
    include_analytics: bool = True,
) -> dict:
    station = station_name or active_station()
    workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
    if workbook is None:
        raise HTTPException(status_code=404, detail="没有找到该业务日的结构化订单。")
    summary = asdict(build_dashboard_summary(workbook))

    previous_summary = None
    analytics = None
    if include_analytics:
        all_days = BusinessDayQueryService().days_with_orders(station, 120)
        confirmed_days = [item for item in all_days if item.get("status") == "confirmed"]
        workbooks_by_date = {business_date: workbook}
        summaries_by_date = {business_date: summary}
        history = []
        member_workbooks = []
        for item in all_days:
            day = str(item["business_date"])
            day_workbook = workbooks_by_date.get(day)
            if day_workbook is None:
                day_workbook = OrderRecordQueryService().load_business_day_workbook(station, day)
                if day_workbook is None:
                    continue
                workbooks_by_date[day] = day_workbook
            day_summary = summaries_by_date.get(day)
            if day_summary is None:
                day_summary = asdict(build_dashboard_summary(day_workbook))
                summaries_by_date[day] = day_summary
            member_workbooks.append(day_workbook)
            history.append({"business_date": day, "summary": day_summary})

        earlier_days = sorted(day for day in summaries_by_date if day < business_date)
        previous_summary = summaries_by_date[earlier_days[-1]] if earlier_days else None
        analytics = build_operational_analytics(
            workbook,
            history,
            member_workbooks=member_workbooks,
            member_business_days=len(all_days),
            pending_days=max(0, len(all_days) - len(confirmed_days)),
        )

    references = ReferenceImportService().for_business_day(business_date, station)
    shift = ShiftQueryService().for_business_day(business_date, station, SHIFT_OBJECT_KEY)
    supplements = ManualSupplementQueryService().supplements_for_business_day(station, business_date)
    shift_report = ShiftReportQueryService().for_business_day(business_date, station)
    if shift_report is not None:
        gross_volume = float((shift_report.get("gun_total") or {}).get("volume") or 0)
        order_volume = float(summary.get("total_volume_liters") or 0)
        shift_report["meter_gross_volume"] = gross_volume
        shift_report["missed_volume_guns"] = [
            row for row in shift_report.get("guns", []) if float(row.get("missed_volume") or 0) > 0
        ]
        shift_report["comparison"] = {
            "meter_gross_volume": gross_volume,
            "order_volume": order_volume,
            "delta_liters": round(gross_volume - order_volume, 2),
        }
    day_state = BusinessDayQueryService().state(station, business_date)
    supplement_requirements = build_supplement_requirements(
        workbook, summary, shift_report, supplements, shift,
    )
    return {
        "business_date": business_date,
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "summary": summary,
        "previous_summary": previous_summary,
        "references": references,
        "supplements": supplements,
        "supplement_requirements": supplement_requirements,
        "payment_preview": _payment_preview(workbook, summary, shift_report, supplements),
        "shift_report": shift_report,
        "source_batches": OrderImportQueryService().source_batches(business_date, station),
        "latest_report": _latest_business_day_report(business_date, station),
        "reconciliation": build_reconciliation(summary, references, shift, supplements, shift_report),
        "analytics": analytics,
    }


_PAYMENT_REVIEW_FIELDS = ("fuel_cash", "fuel_fuyou", "recharge_cash", "recharge_fuyou", "recharge_refund")


def _valid_payment_review(record: dict[str, Any] | None) -> bool:
    """Server-side check that a payment_review supplement is a real confirmation.

    Dictionary membership is not enough — a malformed or empty record must not
    be presented as a completed review. A valid record either explicitly
    confirms "no change" (with no overriding amounts) or supplies at least one
    amount, and every supplied amount must be finite and non-negative.
    """
    if not isinstance(record, dict):
        return False
    data = record.get("data")
    if not isinstance(data, dict):
        return False
    supplied = [data.get(field) for field in _PAYMENT_REVIEW_FIELDS if data.get(field) not in (None, "")]
    if data.get("confirmed_without_changes") is True:
        return not supplied
    if not supplied:
        return False
    try:
        return all(math.isfinite(float(value)) and float(value) >= 0 for value in supplied)
    except (TypeError, ValueError):
        return False


_NON_OIL_CHANNELS = ("现金", "富友", "易宝", "会员卡", "电汇")

_SUPPLEMENT_OILS = {"92#", "95#", "0#"}


def _require_finite_number(
    value: Any,
    label: str,
    *,
    minimum: float | None = None,
    integer: bool = False,
) -> float:
    """F07：补录数值必须有限、可解析，按字段要求限制范围/整数。"""
    if isinstance(value, bool) or value in (None, ""):
        raise ValueError(f"{label}需为数字。")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label}需为数字。") from None
    if not math.isfinite(number):
        raise ValueError(f"{label}需为有限数字。")
    if minimum is not None and number < minimum:
        raise ValueError(f"{label}需不小于 {minimum:g}。")
    if integer and number != int(number):
        raise ValueError(f"{label}需为整数。")
    return number


def _canonicalize_price_detail_data(data: Any) -> dict[str, Any]:
    """人工快报单价明细：油品、单价、销量、车流量的服务端校验。"""
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValueError("快报单价明细格式不正确。")
    if not data["rows"]:
        raise ValueError("快报单价明细至少需要一行数据。")
    if len(data["rows"]) > 100:
        raise ValueError("快报单价明细最多允许 100 行。")
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(data["rows"], start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index} 行快报明细格式不正确。")
        oil = str(raw.get("oil") or "").strip()
        if oil not in _SUPPLEMENT_OILS:
            raise ValueError(f"第 {index} 行油品需为 92#、95# 或 0#。")
        row = {
            **raw,
            "oil": oil,
            "unit_price": _require_finite_number(raw.get("unit_price"), f"第 {index} 行单价", minimum=0),
            "today_volume": _require_finite_number(raw.get("today_volume"), f"第 {index} 行今日销量", minimum=0),
        }
        traffic = raw.get("traffic_count")
        if traffic in (None, ""):
            row["traffic_count"] = traffic
        else:
            row["traffic_count"] = int(_require_finite_number(traffic, f"第 {index} 行车流量", minimum=0, integer=True))
        for field, label in (("previous_volume", "前日销量"), ("cumulative_tons", "累计吨数")):
            value = raw.get(field)
            if value in (None, "", "待导入历史"):
                row[field] = value
            else:
                row[field] = _require_finite_number(value, f"第 {index} 行{label}", minimum=0)
        rows.append(row)
    return {**data, "rows": rows}


def _canonicalize_return_oil_data(data: Any) -> dict[str, Any]:
    """回罐与交接补录：升数非负、现金非负、油品合法。"""
    if not isinstance(data, dict):
        raise ValueError("回罐补录格式不正确。")
    raw_rows = data.get("rows", [])
    if raw_rows is None:
        raw_rows = []
    if not isinstance(raw_rows, list):
        raise ValueError("回罐补录明细格式不正确。")
    normalized = dict(data)
    rows: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_rows, start=1):
        if not isinstance(raw, dict):
            raise ValueError(f"第 {index} 行回罐记录格式不正确。")
        oil = str(raw.get("oil") or "").strip()
        if oil not in _SUPPLEMENT_OILS:
            raise ValueError(f"第 {index} 行回罐油品需为 92#、95# 或 0#。")
        rows.append({**raw, "oil": oil, "liters": _require_finite_number(raw.get("liters"), f"第 {index} 行回罐升数", minimum=0)})
    normalized["rows"] = rows
    if data.get("cash_actual") not in (None, ""):
        normalized["cash_actual"] = _require_finite_number(data.get("cash_actual"), "交班现金", minimum=0)
    return normalized


def _reject_non_finite_values(value: Any, label: str) -> None:
    """通用兜底：拒绝 NaN/Infinity，避免写入非法 JSON 数值。"""
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"{label}包含非有限数字。")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            _reject_non_finite_values(item, f"{label}.{key}")
    elif isinstance(value, list):
        for index, item in enumerate(value):
            _reject_non_finite_values(item, f"{label}[{index}]")


def _canonicalize_non_oil_data(data: Any) -> dict[str, Any]:
    """Validate and canonicalize the non-oil supplement before it is persisted.

    Only canonical channel names are accepted, every amount must be finite and
    non-negative, and cash_amount is recomputed as the channel sum — a client
    cannot persist a breakdown whose total disagrees with the parts, which
    would otherwise corrupt the report totals.
    """
    if not isinstance(data, dict):
        raise ValueError("非油品补录格式不正确。")

    def parse_amount(value: Any, field: str) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"非油品{field}需为数字。") from None
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"非油品{field}需为非负数字。")
        return round(number, 2)

    normalized = dict(data)
    amounts = data.get("amounts")
    if amounts is not None:
        if not isinstance(amounts, dict):
            raise ValueError("非油品分项格式不正确。")
        channel_amounts: dict[str, float] = {}
        for name, raw in amounts.items():
            channel = str(name).strip()
            if channel not in _NON_OIL_CHANNELS:
                raise ValueError(f"不支持的非油品收款渠道：{name}")
            value = parse_amount(raw, channel)
            if value > 0:
                channel_amounts[channel] = value
        channel_total = round(sum(channel_amounts.values()), 2)
        # 客户若同时传了 cash_amount，必须与分项合计一致，否则视为伪造/串改
        supplied_total = data.get("cash_amount")
        if supplied_total not in (None, "") and parse_amount(supplied_total, "合计") != channel_total:
            raise ValueError("非油品合计金额必须等于各渠道分项之和。")
        normalized["amounts"] = channel_amounts
        normalized["cash_amount"] = channel_total
        normalized["payment_method"] = "分项"
        if channel_total == 0 and data.get("manual_confirmed") is not True:
            raise ValueError("零元非油品补录需明确确认当天无非油销售。")
        return normalized

    # 兼容旧的单金额 + 单一收款方式补录
    normalized["cash_amount"] = parse_amount(data.get("cash_amount", 0), "金额")
    if normalized["cash_amount"] == 0 and data.get("manual_confirmed") is not True:
        raise ValueError("零元非油品补录需明确确认当天无非油销售。")
    return normalized


_CLASSIFIED_SALES_FIELDS = ("cash", "ic_card", "bank_card", "third_party", "other")


def _canonicalize_classified_sales_data(data: Any) -> dict[str, Any]:
    """Validate customer-confirmed classified sales facts before persistence."""
    if not isinstance(data, dict) or not isinstance(data.get("rows"), list):
        raise ValueError("分类收款明细格式不正确。")
    if not data["rows"]:
        raise ValueError("分类收款明细至少需要一行数据。")
    if len(data["rows"]) > 100:
        raise ValueError("分类收款明细最多允许 100 行。")

    def number(value: Any, label: str, *, positive: bool = False) -> float:
        try:
            result = float(value)
        except (TypeError, ValueError):
            raise ValueError(f"{label}需为数字。") from None
        if not math.isfinite(result) or result < 0 or (positive and result <= 0):
            raise ValueError(f"{label}需为{'正数' if positive else '非负数字'}。")
        return round(result, 2)

    confirmed = data.get("confirmed", data.get("status", "confirmed") == "confirmed")
    if not isinstance(confirmed, bool) or data.get("status", "confirmed") not in ("draft", "confirmed"):
        raise ValueError("分类收款明细确认状态不正确。")
    imbalance_note = str(data.get("imbalance_note") or "").strip()
    normalized_rows = []
    for index, row in enumerate(data["rows"], 1):
        if not isinstance(row, dict):
            raise ValueError(f"分类收款明细第 {index} 行格式不正确。")
        oil = str(row.get("oil") or "").strip()
        if oil not in {"92#", "95#", "0#"}:
            raise ValueError(f"分类收款明细第 {index} 行油品需为 92#、95# 或 0#。")
        normalized = {
            "oil": oil,
            "unit_price": number(row.get("unit_price"), f"第 {index} 行单价", positive=True),
            "returned": number(row.get("returned", 0), f"第 {index} 行回罐"),
        }
        # 新口径由客户填写回罐和净销量，总走字数始终由两者相加派生。
        # 兼容旧补录：旧记录没有 net_volume 时仍可由 walk_volume-returned 恢复。
        if row.get("net_volume") in (None, ""):
            legacy_walk = number(row.get("walk_volume"), f"第 {index} 行总走字数")
            if normalized["returned"] > legacy_walk:
                raise ValueError(f"分类收款明细第 {index} 行回罐不能大于总走字数。")
            normalized["net_volume"] = round(legacy_walk - normalized["returned"], 2)
        else:
            normalized["net_volume"] = number(row.get("net_volume"), f"第 {index} 行净销量")
        normalized["walk_volume"] = round(normalized["returned"] + normalized["net_volume"], 2)
        for field in _CLASSIFIED_SALES_FIELDS:
            normalized[field] = number(row.get(field, 0), f"第 {index} 行渠道升数")
        if confirmed and normalized["returned"] <= 0 and normalized["net_volume"] <= 0 and not any(normalized[field] > 0 for field in _CLASSIFIED_SALES_FIELDS):
            raise ValueError(f"分类收款明细第 {index} 行没有销量或回罐数据。")
        normalized["channel_difference"] = round(sum(normalized[field] for field in _CLASSIFIED_SALES_FIELDS) - normalized["net_volume"], 2)
        if confirmed and abs(normalized["channel_difference"]) > 0.01 and not imbalance_note:
            raise ValueError(f"分类收款明细第 {index} 行渠道合计与净销量不平衡，请暂存或填写差异原因后确认。")
        normalized_rows.append(normalized)
    return {
        "status": "confirmed" if confirmed else "draft",
        "confirmed": confirmed,
        "rows": normalized_rows,
        "note": str(data.get("note") or "").strip(),
        "imbalance_note": imbalance_note,
        "revision_reason": str(data.get("revision_reason") or "").strip(),
    }


def _payment_preview(
    workbook: Any,
    summary: Any,
    shift_report: dict[str, Any] | None,
    supplements: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Assemble the 现金·富友对账 preview: system reference split + dual-volume.

    The by_payment_method values are the *system reference* — 现金/富友 follow
    the order-source guess; unreviewed values remain explicitly marked in
    formal reports. volume_dual exposes both 销量口径 so the UI can
    show 订单明细 and 班报泵码 side by side.
    """
    summary_value = summary if isinstance(summary, dict) else summary.__dict__
    preview: dict[str, Any] = {
        "by_payment_method": order_payment_reference(workbook),
        "payment_review": (supplements.get("payment_review") or {}).get("data") or {},
        "volume_dual": None,
    }
    meter_liters = float(((shift_report or {}).get("gun_total") or {}).get("volume") or 0)
    if shift_report is not None and meter_liters:
        order_liters = float(summary_value.get("total_volume_liters") or 0)
        preview["volume_dual"] = {
            "order_liters": round(order_liters, 2),
            "meter_liters": round(meter_liters, 2),
            "delta": round(meter_liters - order_liters, 2),
        }
    return preview


@overview_router.get("/api/business-days")
def list_business_days() -> dict:
    return {"days": BusinessDayQueryService().days_with_orders(active_station(), 120)}


@overview_router.get("/api/business-day-history")
def get_business_day_history() -> dict:
    station = active_station()
    metadata = BusinessDayQueryService().history_metadata(station, 120)
    report_by_date: dict[str, dict] = {}
    for item in ReportBatchQueryService().history(station):
        report_by_date.setdefault(str(item.get("business_date") or ""), item)

    days = []
    for item in metadata:
        business_date = str(item["business_date"])
        workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
        days.append(
            {
                **item,
                "summary": asdict(build_dashboard_summary(workbook)) if workbook is not None else None,
                "latest_report": _business_day_report_payload(
                    business_date, report_by_date.get(business_date), include_files=False
                ),
            }
        )
    return {"boundary": str(StationSettingsService().get()["business_day_boundary"]), "days": days}


@router.get("/api/business-days/{business_date}")
def get_business_day(business_date: str, include_analytics: bool = True) -> dict:
    return _business_day_payload(business_date, include_analytics=include_analytics)


@router.get("/api/business-days/{business_date}/history-detail")
def get_business_day_history_detail(business_date: str) -> dict:
    """Return a manageable history detail even when only a shift report remains."""
    station = active_station()
    workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
    if workbook is not None:
        return _business_day_payload(business_date, station, include_analytics=False)
    sources = OrderImportQueryService().source_batches(business_date, station)
    if not sources:
        raise HTTPException(status_code=404, detail="该业务日已没有订单或班报来源。")
    day_state = BusinessDayQueryService().state(station, business_date)
    return {
        "business_date": business_date,
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "summary": None,
        "previous_summary": None,
        "references": ReferenceImportService().for_business_day(business_date, station),
        "supplements": ManualSupplementQueryService().supplements_for_business_day(station, business_date),
        "shift_report": ShiftReportQueryService().for_business_day(business_date, station),
        "source_batches": sources,
        "latest_report": _latest_business_day_report(business_date, station),
        "reconciliation": [],
        "analytics": None,
    }


@router.get("/api/business-days/{business_date}/revisions")
def get_business_day_revisions(business_date: str) -> dict:
    station = active_station()
    return {
        "business_date": business_date,
        "station_name": station,
        "revisions": RevisionService().fact_history(station, business_date),
    }


_SUPPLEMENT_CATEGORIES = {"non_oil", "price_detail", "recharge_adjustment", "payment_review", "return_oil", "classified_sales"}

@router.post("/api/business-days/{business_date}/confirm-shift-report")
def confirm_shift_report_endpoint(business_date: str, request: ConfirmShiftReportRequest | None = None) -> dict:
    station = active_station(require_explicit=True)
    try:
        result = ShiftReportImportService().confirm(business_date, (request.confirmed_by if request else ""), station)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _analytics_queries.warm_v2(station)
    return result


@router.post("/api/business-days/{business_date}/skip-shift-report")
def skip_shift_report_endpoint(business_date: str) -> dict:
    try:
        return BusinessDayWorkflowService().skip_shift_report(active_station(require_explicit=True), business_date)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/supplements")
def get_manual_supplements(business_date: str) -> dict:
    station = active_station()
    supplements = ManualSupplementQueryService().supplements_for_business_day(station, business_date)
    workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
    requirements: list[dict[str, Any]] = []
    payment_preview: dict[str, Any] | None = None
    if workbook is not None:
        requirements = build_supplement_requirements(
            workbook,
            build_dashboard_summary(workbook),
            ShiftReportQueryService().for_business_day(business_date, station),
            supplements,
            ShiftQueryService().for_business_day(business_date, station, SHIFT_OBJECT_KEY),
        )
        payment_preview = _payment_preview(
            workbook,
            build_dashboard_summary(workbook),
            ShiftReportQueryService().for_business_day(business_date, station),
            supplements,
        )
    return {
        "business_date": business_date,
        "supplements": supplements,
        "supplement_requirements": requirements,
        "payment_preview": payment_preview,
    }


@router.put("/api/business-days/{business_date}/supplements/{category}")
def put_manual_supplement(business_date: str, category: str, request: SupplementRequest) -> dict:
    if category not in _SUPPLEMENT_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"不支持的补录类别：{category}")
    station = active_station(require_explicit=True)
    if category == "payment_review" and not _valid_payment_review({"data": request.data}):
        raise HTTPException(
            status_code=400,
            detail="收款对账无效：请勾选“无需修改，按系统值”，或至少填写一项现金、富友或充值退款的非负实际金额。",
        )
    data = request.data
    try:
        # F07：所有类别先做通用非有限数兜底，再按类别做字段级校验。
        _reject_non_finite_values(data, "补录")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if category == "non_oil":
        try:
            data = _canonicalize_non_oil_data(request.data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if category == "classified_sales":
        try:
            data = _canonicalize_classified_sales_data(request.data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    if category == "price_detail":
        try:
            data = _canonicalize_price_detail_data(data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
        if workbook is None:
            raise HTTPException(status_code=404, detail="该业务日没有可用订单数据，无法确认人工快报依据。")
        saved_shift = ShiftQueryService().for_business_day(business_date, station, SHIFT_OBJECT_KEY)
        shift_report = ShiftReportQueryService().for_business_day(business_date, station)
        supplements = ManualSupplementQueryService().supplements_for_business_day(station, business_date)
        shift_input = assemble_report_input(
            business_date, station, "preview", workbook, saved_shift, shift_report, supplements, [],
        )
        data = {**data, "basis_signature": price_detail_basis_signature(workbook, shift_input)}
    if category == "return_oil":
        try:
            data = _canonicalize_return_oil_data(data)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    try:
        supplement = ManualSupplementWriteService().save(
            business_date,
            category,
            data,
            recorded_by=request.recorded_by,
            reason=request.reason,
            station_name=station,
            expected_revision=request.expected_revision,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"business_date": business_date, "supplement": supplement}


@router.delete("/api/business-days/{business_date}/supplements/{category}")
def delete_manual_supplement_endpoint(business_date: str, category: str) -> dict:
    if category not in _SUPPLEMENT_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"不支持的补录类别：{category}")
    deleted = ManualSupplementWriteService().delete(business_date, category, active_station(require_explicit=True))
    if not deleted:
        raise HTTPException(status_code=404, detail="该补录不存在，无需删除。")
    return {"business_date": business_date, "deleted": category}


def get_shift_payload(business_date: str, saved: dict | None = None) -> dict:
    station = active_station()
    template = default_shift_input(StationSettingsService().get())
    saved = saved or ShiftQueryService().for_business_day(business_date, station, SHIFT_OBJECT_KEY)
    if not saved:
        return {**template, "business_date": business_date, "status": "draft", "business_day_status": "open", "revision": 0}
    saved_guns = {int(row["gun_no"]): row for row in saved.get("gun_rows", [])}
    saved_tanks = list(saved.get("tank_rows", []))
    return {
        **template,
        **saved,
        "gun_rows": [{**row, **saved_guns.get(int(row["gun_no"]), {})} for row in template["gun_rows"]],
        "tank_rows": saved_tanks or template["tank_rows"],
    }


@router.get("/api/shifts/{business_date}")
def get_shift(business_date: str) -> dict:
    return get_shift_payload(business_date)


@router.put("/api/shifts/{business_date}/draft")
def save_shift_draft_endpoint(business_date: str, request: ShiftRequest) -> dict:
    station = active_station(require_explicit=True)
    try:
        return get_shift_payload(
            business_date,
            ShiftWorkflowService().save_draft(business_date, request.payload, station, expected_revision=request.expected_revision),
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/api/shifts/{business_date}/handover")
def submit_shift_handover(business_date: str, request: ShiftRequest) -> dict:
    station = active_station(require_explicit=True)
    try:
        return get_shift_payload(
            business_date,
            ShiftWorkflowService().save_handover(business_date, request.payload, station, expected_revision=request.expected_revision),
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/shifts/{business_date}/takeover")
def submit_shift_takeover(business_date: str, request: ShiftRequest) -> dict:
    station = active_station(require_explicit=True)
    try:
        return get_shift_payload(
            business_date,
            ShiftWorkflowService().confirm_takeover(business_date, request.payload, station, expected_revision=request.expected_revision),
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/shifts/{business_date}/return")
def return_shift_handover_endpoint(business_date: str, request: ShiftRequest) -> dict:
    station = active_station(require_explicit=True)
    try:
        return get_shift_payload(
            business_date,
            ShiftWorkflowService().return_handover(business_date, request.payload, station, expected_revision=request.expected_revision),
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _dashboard_payload(upload: dict) -> dict:
    workbook_path = application_root() / str(upload["stored_path"])
    if not workbook_path.exists():
        raise HTTPException(status_code=404, detail="订单明细原始文件不存在，请重新上传。")
    workbook = load_order_workbook(workbook_path)
    summary = upload.get("summary") or asdict(build_dashboard_summary(workbook))
    history = UploadRecordService().dashboard_history()
    member_workbooks = []
    member_records = UploadRecordService().history_records()
    for record in member_records:
        historical_path = application_root() / str(record["stored_path"])
        if historical_path.exists():
            try:
                member_workbooks.append(load_order_workbook(historical_path))
            except Exception:
                continue
    if not member_workbooks:
        member_workbooks = [workbook]
    return {
        "upload_id": upload["upload_id"],
        "filename": upload.get("filename", ""),
        "business_date": upload["business_date"],
        "summary": summary,
        "analytics": build_operational_analytics(
            workbook,
            history,
            member_workbooks=member_workbooks,
            member_business_days=len(member_records) or 1,
        ),
    }


@router.get("/api/dashboard/current")
def dashboard_current() -> dict:
    upload = UploadRecordService().latest()
    if not upload:
        return {"upload_id": None, "filename": "", "business_date": "", "summary": None, "analytics": None}
    return _dashboard_payload(upload)


@router.get("/api/dashboard/days")
def dashboard_days() -> dict:
    return {"days": UploadRecordService().days()}


@router.get("/api/dashboard/day/{business_date}")
def dashboard_day(business_date: str) -> dict:
    upload = UploadRecordService().for_business_date(business_date)
    if not upload:
        raise HTTPException(status_code=404, detail="没有找到该日期的订单明细。")
    return _dashboard_payload(upload)


@router.get("/api/business-days/{business_date}/report-preview")
def get_report_preview(business_date: str) -> dict:
    station = active_station()
    workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
    if workbook is None:
        raise HTTPException(status_code=404, detail="该业务日没有可用订单数据。")
    saved_shift = ShiftQueryService().for_business_day(business_date, station, SHIFT_OBJECT_KEY)
    shift_report = ShiftReportQueryService().for_business_day(business_date, station)
    supplements = ManualSupplementQueryService().supplements_for_business_day(station, business_date)
    requirements = build_supplement_requirements(
        workbook, build_dashboard_summary(workbook), shift_report, supplements, saved_shift,
    )
    shift_input = assemble_report_input(
        business_date,
        station,
        "preview",
        workbook,
        saved_shift,
        shift_report,
        supplements,
        requirements,
    )
    day_state = BusinessDayQueryService().state(station, business_date)
    return {
        "business_date": business_date,
        "station_name": station,
        "data_status": "latest",
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "supplements": supplements,
        "supplement_requirements": requirements,
        "shift_revision": int((saved_shift or {}).get("revision", 0)),
        "tank_rows": shift_input.get("tank_rows") or [],
        "payment": payment_preview_model(workbook, shift_input),
        "sales": sales_preview_model(workbook, shift_input),
        "handover": handover_preview_model(workbook, shift_input),
    }
