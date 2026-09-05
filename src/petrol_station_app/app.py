from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Optional
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .analytics import build_analytics_v2, build_dashboard_summary, build_operational_analytics
from .analytics_cache import load_analytics_v2, warm_async
from .customer_intelligence import build_customer_intelligence
from .build_info import BUILD_ID
from .business_days import AmbiguousBusinessDateError, split_order_workbook
from .diagnostics import log_order_import_diagnostics
from .parser import inspect_order_workbook, load_order_workbook, validate_order_workbook
from .paths import bundled_resource_dir
from .references import parse_customer_reference
from .reconciliation import build_reconciliation
from .report_models import build_handover_model, build_payment_model, build_sales_model
from .reports import (
    _auto_price_tier_rows,
    _classified_customer_rows,
    _classified_payment_rows,
    _classified_price_detail_rows,
    _num,
    _payment_columns_from_orders,
    _payment_columns_with_review,
    _pending_supplement_rows,
    _report_date,
    _return_oil_and_cash_values,
    _sales_by_oil,
    _sales_history_values,
    _shift_price_detail_rows,
    _shift_report_data,
    _shift_volume_comparison,
    _store_item_rows,
    generate_reports,
    price_detail_basis_signature,
)
from .shift import default_shift_input
from .shift_report_parser import load_shift_report, validate_shift_report
from .smart_import import PreviewExpiredError, create_preview, load_preview, remove_preview, staged_path
from .supplement_requirements import build_supplement_requirements, shift_report_cash_sales_amount
from .storage import delete_manual_supplement, manual_supplements_for_business_day, save_manual_supplement
from .storage import (
    ensure_runtime_dirs,
    analytics_business_days,
    business_days,
    business_day_history_metadata,
    business_day_state,
    backup_database,
    dashboard_history,
    customer_daily_metrics,
    latest_upload_record,
    latest_business_day,
    load_business_day_workbook,
    log_operation,
    operation_history,
    order_upload_dir,
    project_root,
    record_business_day_report_batch,
    record_report_batch,
    record_order_import,
    record_upload,
    rejected_upload_dir,
    record_reference_import,
    references_for_business_day,
    report_history,
    report_output_dir,
    runtime_dir,
    safe_filename,
    save_shift_handover,
    save_shift_draft,
    save_station_settings,
    station_settings,
    confirm_shift_takeover,
    return_shift_handover,
    shift_for_business_day,
    registered_report_file,
    latest_report_for_business_day,
    station_has_data,
    upload_days,
    upload_history_records,
    upload_record_for_date,
    upload_record,
    uploads_dir,
    business_day_data_flags,
    confirm_shift_report,
    delete_import_batch,
    delete_shift_report_import,
    list_import_batches,
    list_shift_report_imports,
    list_stations_with_counts,
    record_shift_report_import,
    shift_report_for_business_day,
    skip_shift_report,
    source_batches_for_business_day,
    existing_import_hashes,
    rebuild_order_business_days,
)


class ReportRequest(BaseModel):
    upload_id: Optional[str] = None
    business_date: Optional[str] = None
    mode: str = "preview"
    shift_input: dict = {}


class ShiftRequest(BaseModel):
    payload: dict


class SupplementRequest(BaseModel):
    data: dict
    recorded_by: str = ""
    reason: str = ""


class StationSettingsRequest(BaseModel):
    settings: dict


class RebuildOrderBusinessDaysRequest(BaseModel):
    confirm: bool = False


class ConfirmShiftReportRequest(BaseModel):
    confirmed_by: str = ""


class SmartImportSelection(BaseModel):
    file_id: str
    selected: bool = True
    reference_business_date: str | None = None
    order_business_date: str | None = None


class SmartImportCommitRequest(BaseModel):
    preview_id: str
    selections: list[SmartImportSelection]
    confirm_date_mismatch: bool = False
    confirm_expected_date_mismatch: bool = False


STATIC_DIR = bundled_resource_dir("static")


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_runtime_dirs()
    yield


app = FastAPI(title="加油站表单智能整理系统", lifespan=lifespan)


def _active_station() -> str:
    return str(station_settings()["active_station"])


@app.get("/api/health")
def health() -> dict:
    ensure_runtime_dirs()
    return {
        "status": "local-running",
        "mode": "windows-local",
        "service": "petrol-station-app",
        "build_id": BUILD_ID,
    }


@app.post("/api/system/open-data-dir")
def open_data_dir() -> dict:
    """在本机文件管理器中打开数据目录（本地单用户应用，服务端即本机）。"""
    ensure_runtime_dirs()
    target = runtime_dir()
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(target)])
        else:
            subprocess.Popen(["xdg-open", str(target)])
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"无法打开数据目录：{exc}") from exc
    log_operation("open_data_dir", str(target))
    return {"path": str(target)}


@app.get("/api/settings/station")
def get_station_settings() -> dict:
    return {"settings": station_settings()}


@app.put("/api/settings/station")
def put_station_settings(request: StationSettingsRequest) -> dict:
    try:
        return {"settings": save_station_settings(request.settings)}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/settings/rebuild-order-business-days")
def rebuild_order_business_days_endpoint(request: RebuildOrderBusinessDaysRequest) -> dict:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="请确认后再重新分析已导入订单。")
    settings = station_settings()
    try:
        return rebuild_order_business_days(
            str(settings["active_station"]),
            str(settings["business_day_boundary"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/settings/stations")
def list_stations() -> dict:
    return {"stations": list_stations_with_counts()}


@app.delete("/api/settings/stations/{name}")
def delete_station(name: str) -> dict:
    settings = station_settings()
    if name not in settings["stations"]:
        raise HTTPException(status_code=404, detail="站点不存在。")
    if name == settings["active_station"]:
        raise HTTPException(status_code=400, detail="当前站点不可删除，请先切换到其他站点。")
    if len(settings["stations"]) <= 1:
        raise HTTPException(status_code=400, detail="至少保留一个站点。")
    if station_has_data(name):
        raise HTTPException(status_code=409, detail="该站点已有业务日数据，不能删除。")
    settings["stations"] = [item for item in settings["stations"] if item != name]
    return {"settings": save_station_settings(settings)}


@app.post("/api/orders/validate")
async def validate_order_upload(file: UploadFile = File(...)) -> dict:
    ensure_runtime_dirs()
    suffix = Path(file.filename or "").suffix or ".xlsx"
    upload_id = uuid4().hex

    tmp_dir = uploads_dir() / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = tmp_dir / f"{upload_id}{suffix}"
    file_bytes = await file.read()
    tmp_path.write_bytes(file_bytes)

    validation = validate_order_workbook(tmp_path)
    if not validation.ok:
        rejected_dir = rejected_upload_dir()
        rejected_dir.mkdir(parents=True, exist_ok=True)
        rejected_path = rejected_dir / f"{upload_id}_{safe_filename(file.filename, f'rejected{suffix}')}"
        rejected_path.write_bytes(file_bytes)
        log_operation("order_upload_rejected", f"订单明细入口拒绝文件：{file.filename}", "warn")
        raise HTTPException(status_code=400, detail=validation.errors)

    workbook = load_order_workbook(tmp_path)
    business_date = _report_date(workbook).date().isoformat()
    archive_dir = order_upload_dir(business_date)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived_path = archive_dir / f"{upload_id}_{safe_filename(file.filename, f'order_details{suffix}')}"
    archived_path.write_bytes(file_bytes)

    summary = build_dashboard_summary(workbook)
    summary_dict = asdict(summary)
    record_upload(upload_id, file.filename, asdict(validation), archived_path, business_date, summary_dict)
    return {
        "upload_id": upload_id,
        "filename": file.filename,
        "validation": asdict(validation),
        "summary": summary_dict,
    }


def _business_day_report_payload(
    business_date: str, item: dict | None, include_files: bool = True
) -> dict:
    needs_regeneration = bool((item or {}).get("needs_regeneration"))
    has_current_reports = bool(item and item.get("reports")) and not needs_regeneration
    report_status = {
        "generated": has_current_reports,
        "report_basis": (item or {}).get("report_basis") or "orders_and_shift",
        "needs_regeneration": needs_regeneration,
    }
    if not include_files:
        return report_status
    if item is None or needs_regeneration:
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
    item = latest_report_for_business_day(business_date, station_name)
    return _business_day_report_payload(business_date, item)


def _business_day_payload(
    business_date: str,
    station_name: str | None = None,
    include_analytics: bool = True,
) -> dict:
    station = station_name or _active_station()
    workbook = load_business_day_workbook(business_date, station)
    if workbook is None:
        raise HTTPException(status_code=404, detail="没有找到该业务日的结构化订单。")
    summary = asdict(build_dashboard_summary(workbook))

    previous_summary = None
    analytics = None
    if include_analytics:
        all_days = business_days(station)
        confirmed_days = [item for item in all_days if item.get("status") == "confirmed"]
        workbooks_by_date = {business_date: workbook}
        summaries_by_date = {business_date: summary}
        history = []
        member_workbooks = []
        for item in all_days:
            day = str(item["business_date"])
            day_workbook = workbooks_by_date.get(day)
            if day_workbook is None:
                day_workbook = load_business_day_workbook(day, station)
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

    references = references_for_business_day(business_date, station)
    shift = shift_for_business_day(business_date, station)
    supplements = manual_supplements_for_business_day(business_date, station)
    shift_report = shift_report_for_business_day(business_date, station)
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
    day_state = business_day_state(business_date, station)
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
        "source_batches": source_batches_for_business_day(business_date, station),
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
    the order-source guess and must be confirmed against the 富友 statement
    before a formal report. volume_dual exposes both 销量口径 so the UI can
    show 订单明细 and 班报泵码 side by side.
    """
    summary_value = summary if isinstance(summary, dict) else summary.__dict__
    preview: dict[str, Any] = {
        "by_payment_method": _payment_columns_from_orders(workbook),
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


def _preview_sales_history(business_date: str, station_name: str | None = None) -> dict:
    """Build report-only comparison fields from earlier locally archived order days.

    前日销量只取紧邻前一自然业务日；该日未导入时不冒充前日（返回空 previous_by_oil）。
    累计吨数仍统计全部更早历史 + 当日，口径自本地最早业务日起算。
    """
    station = station_name or _active_station()
    density = station_settings()["density"]
    prev_date = (datetime.strptime(business_date, "%Y-%m-%d") - timedelta(days=1)).strftime("%Y-%m-%d")
    earlier_days = sorted(
        str(item["business_date"])
        for item in analytics_business_days(station, cutoff=business_date)
        if str(item["business_date"]) < business_date
    )
    if not earlier_days:
        return {}

    cumulative_tons: dict[str, float] = {}
    previous_by_oil: dict[str, float] = {}
    for day in earlier_days:
        workbook = load_business_day_workbook(day, station)
        if workbook is None:
            continue
        summary = build_dashboard_summary(workbook)
        day_by_oil = {str(item["name"]): float(item["volume"]) for item in summary.oil_breakdown}
        if day == prev_date:
            previous_by_oil = day_by_oil
        for oil, volume in day_by_oil.items():
            cumulative_tons[oil] = round(cumulative_tons.get(oil, 0.0) + volume * density.get(oil, 0.75) / 1000, 4)

    if not previous_by_oil and not cumulative_tons:
        return {}
    return {
        "previous_by_oil": previous_by_oil,
        "previous_cumulative_tons_by_oil": cumulative_tons,
        "source": "本地订单业务日（累计自本地最早业务日起算）",
    }


@app.post("/api/orders/import")
async def import_order_files(files: list[UploadFile] = File(...), station: Optional[str] = Form(None)) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or _active_station()
    outcomes: list[dict] = []
    imported_days: set[str] = set()
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        file_bytes = await file.read()
        file_hash = sha256(file_bytes).hexdigest()
        incoming_dir = uploads_dir() / "incoming" / file_hash[:16]
        incoming_dir.mkdir(parents=True, exist_ok=True)
        stored_path = incoming_dir / safe_filename(file.filename, f"order_details{suffix}")
        stored_path.write_bytes(file_bytes)
        validation, workbook = inspect_order_workbook(stored_path)
        if not validation.ok or workbook is None:
            rejected_dir = rejected_upload_dir()
            rejected_dir.mkdir(parents=True, exist_ok=True)
            (rejected_dir / f"{uuid4().hex}_{safe_filename(file.filename, f'rejected{suffix}')}").write_bytes(file_bytes)
            outcomes.append({"filename": file.filename, "validation": asdict(validation), "imports": []})
            continue
        boundary = station_settings()["business_day_boundary"]
        try:
            split = split_order_workbook(workbook, boundary)
        except AmbiguousBusinessDateError as exc:
            raise HTTPException(
                status_code=422,
                detail="订单记录对应多个业务日且数量并列，请使用页面上的订单上传入口选择整张表归属的业务日。",
            ) from exc
        log_order_import_diagnostics(
            file_hash=file_hash,
            byte_count=len(file_bytes),
            suffix=suffix,
            station_name=station_name,
            boundary=boundary,
            business_workbooks=split,
        )
        results = record_order_import(file.filename or stored_path.name, file_hash, stored_path, split, station_name)
        imported_days.update(str(item["business_date"]) for item in results)
        outcomes.append({"filename": file.filename, "validation": asdict(validation), "imports": results})

    if not imported_days and outcomes:
        raise HTTPException(status_code=400, detail=["没有可导入的订单明细，请检查文件格式。"])
    _warm_v2_analytics(station_name)
    return {
        "files": outcomes,
        "business_days": [
            {**item, "summary": _business_day_payload(str(item["business_date"]), station_name)["summary"]}
            for item in business_days(station_name)
            if str(item["business_date"]) in imported_days
        ],
    }


@app.post("/api/shift-reports/import")
async def import_shift_report_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    business_date: Optional[str] = Form(None),
) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or _active_station()
    override_date = (business_date or "").strip() or None
    outcomes: list[dict] = []
    imported_days: set[str] = set()
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        file_bytes = await file.read()
        file_hash = sha256(file_bytes).hexdigest()
        incoming_dir = uploads_dir() / "shift_reports" / file_hash[:16]
        incoming_dir.mkdir(parents=True, exist_ok=True)
        stored_path = incoming_dir / safe_filename(file.filename, f"shift_report{suffix}")
        stored_path.write_bytes(file_bytes)
        validation = validate_shift_report(stored_path)
        if not validation.ok:
            rejected_dir = rejected_upload_dir()
            rejected_dir.mkdir(parents=True, exist_ok=True)
            (rejected_dir / f"{uuid4().hex}_{safe_filename(file.filename, f'rejected{suffix}')}").write_bytes(file_bytes)
            outcomes.append({"filename": file.filename, "validation": asdict(validation), "import": None})
            continue
        report = load_shift_report(stored_path)
        try:
            result = record_shift_report_import(
                file.filename or stored_path.name,
                file_hash,
                stored_path,
                report,
                business_date=override_date,
                station_name=station_name,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        imported_days.add(str(result["business_date"]))
        outcomes.append({"filename": file.filename, "validation": asdict(validation), "import": result})

    if not imported_days and outcomes:
        raise HTTPException(status_code=400, detail=["没有可导入的综合班报表，请检查文件格式。"])
    return {"files": outcomes, "business_days": sorted(imported_days)}


@app.post("/api/references/import")
async def import_customer_references(
    business_date: str = Form(...),
    files: list[UploadFile] = File(...),
) -> dict:
    ensure_runtime_dirs()
    imported: list[dict] = []
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        content = await file.read()
        file_hash = sha256(content).hexdigest()
        target_dir = uploads_dir() / "references" / business_date / file_hash[:16]
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / safe_filename(file.filename, f"reference{suffix}")
        target.write_bytes(content)
        try:
            reference = parse_customer_reference(target)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"无法导入客户历史表 {file.filename}：{exc}") from exc
        record_reference_import(business_date, file.filename or target.name, file_hash, target, reference, _active_station())
        imported.append({"filename": file.filename, "report_type": reference["report_type"], "read_only": True})
    return {"business_date": business_date, "references": imported}


def _smart_import_public_item(item: dict) -> dict:
    """Manifest already contains no workbook rows; do not expose local paths either."""
    return {
        key: item.get(key)
        for key in (
            "id", "filename", "kind", "original_kind", "status", "messages", "business_dates", "business_date_counts",
            "reassigned_order_count", "report_type", "file_hash", "byte_count", "suffix",
            "expected_business_date", "business_date_mismatch",
        )
    }


@app.post("/api/smart-import/preview")
async def smart_import_preview(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    expected_business_date: Optional[str] = Form(None),
) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or _active_station()
    expected_date = (expected_business_date or "").strip() or None
    if expected_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected_date):
        raise HTTPException(status_code=422, detail="当前业务日格式无效。")
    boundary = str(station_settings()["business_day_boundary"])
    incoming: list[tuple[str, bytes]] = [(file.filename or "upload.xlsx", await file.read()) for file in files]
    hashes = {sha256(content).hexdigest() for _, content in incoming}
    manifest = create_preview(
        incoming,
        station_name,
        boundary,
        existing_import_hashes(hashes, station_name),
        expected_business_date=expected_date,
    )
    order_dates = sorted({day for item in manifest["files"] if item["kind"] == "order" and item["status"] == "ready" for day in item["business_dates"]})
    shift_dates = sorted({day for item in manifest["files"] if item["kind"] == "shift_report" and item["status"] == "ready" for day in item["business_dates"]})
    duplicate_shift_dates = sorted({
        day for item in manifest["files"]
        if item["kind"] == "duplicate" and item.get("report_type") == "shift_report"
        for day in item["business_dates"]
    })
    return {
        "preview_id": manifest["preview_id"], "station": station_name, "boundary": boundary,
        "expected_business_date": expected_date,
        "files": [_smart_import_public_item(item) for item in manifest["files"]],
        "order_business_dates": order_dates, "shift_business_dates": shift_dates,
        "duplicate_shift_business_dates": duplicate_shift_dates,
        "requires_date_acknowledgement": bool(order_dates and shift_dates and set(order_dates) != set(shift_dates)),
    }


def _copy_smart_import_source(source: Path, kind: str, business_date: str, file_hash: str, filename: str) -> Path:
    suffix = source.suffix or ".xlsx"
    if kind == "order":
        target_dir = uploads_dir() / "incoming" / file_hash[:16]
    elif kind == "shift_report":
        target_dir = uploads_dir() / "shift_reports" / file_hash[:16]
    else:
        target_dir = uploads_dir() / "references" / business_date / file_hash[:16]
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / safe_filename(filename, f"{kind}{suffix}")
    shutil.copy2(source, target)
    return target


@app.post("/api/smart-import/commit")
def smart_import_commit(request: SmartImportCommitRequest) -> dict:
    ensure_runtime_dirs()
    try:
        root, manifest = load_preview(request.preview_id)
    except PreviewExpiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    station_name, boundary = str(manifest["station"]), str(manifest["boundary"])
    choice = {item.file_id: item for item in request.selections}
    selected = [item for item in manifest["files"] if choice.get(item["id"], SmartImportSelection(file_id=item["id"], selected=False)).selected]
    resolved_order_dates: dict[str, str] = {}
    order_date_errors: dict[str, str] = {}
    for item in selected:
        if item["kind"] != "order":
            continue
        selected_item = choice[item["id"]]
        if item["status"] == "ready":
            resolved_order_dates[item["id"]] = str(item["business_dates"][0])
        elif item["status"] == "needs_business_date":
            date = (selected_item.order_business_date or "").strip()
            if date not in item.get("business_dates", []):
                order_date_errors[item["id"]] = "请选择列表中的业务日，整张订单表只会归入该日期。"
            else:
                resolved_order_dates[item["id"]] = date
    if order_date_errors:
        raise HTTPException(status_code=422, detail=next(iter(order_date_errors.values())))
    order_dates = set(resolved_order_dates.values())
    shift_dates = {day for item in selected if item["kind"] == "shift_report" and item["status"] == "ready" for day in item["business_dates"]}
    if order_dates and shift_dates and order_dates != shift_dates and not request.confirm_date_mismatch:
        raise HTTPException(status_code=409, detail="订单明细与综合班报的业务日不一致，请确认后分别导入。")
    expected_date = str(manifest.get("expected_business_date") or "")
    expected_date_mismatch = bool(expected_date and any(day != expected_date for day in shift_dates))
    if expected_date_mismatch and not request.confirm_expected_date_mismatch:
        raise HTTPException(
            status_code=409,
            detail=f"当前业务日为 {expected_date}，所选班报属于 {'、'.join(sorted(shift_dates))}；请确认后导入班报实际业务日。",
        )
    # Validate every selected reference before any file is persisted.  A bad
    # reference is a per-file skip; it must not turn a valid mixed batch into
    # a half-written HTTP error response.
    expected_dates = order_dates | shift_dates
    reference_errors: dict[str, str] = {}
    writable_count = 0
    for item in selected:
        if item["kind"] == "order" and item["id"] in resolved_order_dates:
            writable_count += 1
        elif item["kind"] == "shift_report" and item["status"] == "ready":
            writable_count += 1
        elif item["kind"] == "reference":
            selected_item = choice[item["id"]]
            date = (selected_item.reference_business_date or "").strip()
            if not __import__("re").fullmatch(r"\d{4}-\d{2}-\d{2}", date):
                reference_errors[item["id"]] = "请选择 YYYY-MM-DD 格式的业务日。"
            elif date not in expected_dates and load_business_day_workbook(date, station_name) is None:
                reference_errors[item["id"]] = "只能关联已有订单或本次导入的业务日。"
            else:
                writable_count += 1
    has_selected_duplicate = any(
        item.get("kind") == "duplicate"
        and choice.get(item["id"])
        and choice[item["id"]].selected
        for item in selected
    )
    if not writable_count and not has_selected_duplicate:
        reason = next(iter(reference_errors.values()), "没有可导入的文件。")
        raise HTTPException(status_code=422, detail=reason)
    files: list[dict] = []
    imported_dates: set[str] = set()
    successful_order_dates: set[str] = set()
    successful_shift_dates: set[str] = set()
    for item in manifest["files"]:
        selected_item = choice.get(item["id"])
        if not selected_item or not selected_item.selected or item["status"] == "skipped":
            files.append({**_smart_import_public_item(item), "status": "skipped"})
            continue
        try:
            if item["id"] in reference_errors:
                files.append({**_smart_import_public_item(item), "status": "skipped", "messages": [reference_errors[item["id"]]]})
                continue
            source = staged_path(root, item)
            if item["kind"] == "order" and item["id"] in resolved_order_dates:
                resolved_date = resolved_order_dates[item["id"]]
                target = _copy_smart_import_source(source, "order", resolved_date, item["file_hash"], item["filename"])
                workbook = load_order_workbook(target)
                split = split_order_workbook(workbook, boundary, business_date_override=resolved_date)
                log_order_import_diagnostics(
                    file_hash=item["file_hash"], byte_count=item["byte_count"], suffix=item["suffix"],
                    station_name=station_name, boundary=boundary, business_workbooks=split,
                )
                result = record_order_import(item["filename"], item["file_hash"], target, split, station_name)
                dates = {str(entry["business_date"]) for entry in result}
                successful_order_dates.update(dates)
                imported_dates.update(dates)
                files.append({**_smart_import_public_item(item), "status": "imported", "business_dates": [resolved_date], "imports": result})
            elif item["kind"] == "shift_report" and item["status"] == "ready":
                date = str(item["business_dates"][0])
                target = _copy_smart_import_source(source, "shift_report", date, item["file_hash"], item["filename"])
                report = load_shift_report(target)
                result = record_shift_report_import(item["filename"], item["file_hash"], target, report, station_name=station_name)
                successful_shift_dates.add(str(result["business_date"]))
                imported_dates.add(str(result["business_date"]))
                files.append({**_smart_import_public_item(item), "status": "imported", "import": result})
            elif item["kind"] == "reference":
                date = (selected_item.reference_business_date or "").strip()
                target = _copy_smart_import_source(source, "reference", date, item["file_hash"], item["filename"])
                record_reference_import(date, item["filename"], item["file_hash"], target, parse_customer_reference(target), station_name)
                imported_dates.add(date)
                files.append({**_smart_import_public_item(item), "status": "imported", "business_dates": [date], "read_only": True})
            else:
                files.append({**_smart_import_public_item(item), "status": "skipped"})
        except HTTPException:
            raise
        except Exception as exc:
            files.append({**_smart_import_public_item(item), "status": "skipped", "messages": [f"导入失败：{str(exc).splitlines()[0][:300]}"]})
    waiting = sorted(day for day in successful_shift_dates if day not in successful_order_dates and load_business_day_workbook(day, station_name) is None)
    imported_count = sum(1 for item in files if item["status"] == "imported")
    if imported_count:
        _warm_v2_analytics(station_name)
    try:
        remove_preview(request.preview_id)
    except PermissionError as exc:
        # The records above are already durable.  A transient Windows file
        # lock during temporary-preview cleanup must not turn that success
        # into an HTTP 500 response.
        log_operation(
            "smart_import_preview_cleanup_deferred",
            f"导入已完成，临时预览文件稍后清理：{exc}",
            "warn",
        )
    return {
        "files": files, "imported_count": imported_count, "skipped_count": len(files) - imported_count,
        "order_business_dates": sorted(successful_order_dates), "business_dates": sorted(imported_dates),
        "waiting_for_order": bool(waiting), "waiting_for_order_dates": waiting,
    }


@app.delete("/api/smart-import/previews/{preview_id}")
def cancel_smart_import_preview(preview_id: str) -> dict:
    """Cancel is idempotent: a stale browser may cancel an already-cleaned preview."""
    try:
        remove_preview(preview_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"preview_id": preview_id, "cancelled": True}


@app.get("/api/business-days")
def list_business_days() -> dict:
    return {"days": business_days(_active_station())}


@app.get("/api/business-day-history")
def get_business_day_history() -> dict:
    station = _active_station()
    metadata = business_day_history_metadata(station)
    report_by_date: dict[str, dict] = {}
    for item in report_history(station):
        report_by_date.setdefault(str(item.get("business_date") or ""), item)

    days = []
    for item in metadata:
        business_date = str(item["business_date"])
        workbook = load_business_day_workbook(business_date, station)
        days.append(
            {
                **item,
                "summary": asdict(build_dashboard_summary(workbook)) if workbook is not None else None,
                "latest_report": _business_day_report_payload(
                    business_date, report_by_date.get(business_date), include_files=False
                ),
            }
        )
    return {"boundary": str(station_settings()["business_day_boundary"]), "days": days}


@app.get("/api/imports")
def list_imports() -> dict:
    station = _active_station()
    batches = list_import_batches(station)
    for batch in batches:
        batch["kind"] = "order"
    shift_batches = [
        {
            **item,
            "kind": "shift_report",
            "business_dates": [item["business_date"]],
        }
        for item in list_shift_report_imports(station)
    ]
    merged = sorted([*batches, *shift_batches], key=lambda item: str(item["created_at"]), reverse=True)
    all_dates = sorted({day for batch in merged for day in batch["business_dates"]})
    flags = business_day_data_flags(all_dates, station)
    for batch in merged:
        batch["day_flags"] = {day: flags[day] for day in batch["business_dates"]}
    return {"batches": merged}


@app.delete("/api/imports/{batch_id}")
def delete_import(batch_id: str) -> dict:
    station = _active_station()
    if batch_id.startswith("shiftreport_"):
        result = delete_shift_report_import(batch_id, station)
        if result is None:
            raise HTTPException(status_code=404, detail="导入批次不存在。")
        flags = business_day_data_flags([result["business_date"]], station)
        return {
            **result,
            "kind": "shift_report",
            "business_dates": [
                {"business_date": result["business_date"], **flags.get(result["business_date"], {"has_shift": False, "has_reports": False})}
            ],
        }
    result = delete_import_batch(batch_id, station)
    if result is None:
        raise HTTPException(status_code=404, detail="导入批次不存在。")
    _warm_v2_analytics(station)
    flags = business_day_data_flags([item["business_date"] for item in result["business_dates"]], station)
    return {
        **result,
        "business_dates": [
            {**item, **flags.get(item["business_date"], {"has_shift": False, "has_reports": False})}
            for item in result["business_dates"]
        ],
    }


@app.get("/api/business-days/{business_date}")
def get_business_day(business_date: str, include_analytics: bool = True) -> dict:
    return _business_day_payload(business_date, include_analytics=include_analytics)


@app.get("/api/business-days/{business_date}/history-detail")
def get_business_day_history_detail(business_date: str) -> dict:
    """Return a manageable history detail even when only a shift report remains."""
    station = _active_station()
    workbook = load_business_day_workbook(business_date, station)
    if workbook is not None:
        return _business_day_payload(business_date, station, include_analytics=False)
    sources = source_batches_for_business_day(business_date, station)
    if not sources:
        raise HTTPException(status_code=404, detail="该业务日已没有订单或班报来源。")
    day_state = business_day_state(business_date, station)
    return {
        "business_date": business_date,
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "summary": None,
        "previous_summary": None,
        "references": references_for_business_day(business_date, station),
        "supplements": manual_supplements_for_business_day(business_date, station),
        "shift_report": shift_report_for_business_day(business_date, station),
        "source_batches": sources,
        "latest_report": _latest_business_day_report(business_date, station),
        "reconciliation": [],
        "analytics": None,
    }


_SUPPLEMENT_CATEGORIES = {"non_oil", "price_detail", "recharge_adjustment", "payment_review", "return_oil", "classified_sales"}

@app.post("/api/business-days/{business_date}/confirm-shift-report")
def confirm_shift_report_endpoint(business_date: str, request: ConfirmShiftReportRequest | None = None) -> dict:
    try:
        result = confirm_shift_report(business_date, (request.confirmed_by if request else ""), _active_station())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _warm_v2_analytics(_active_station())
    return result


@app.post("/api/business-days/{business_date}/skip-shift-report")
def skip_shift_report_endpoint(business_date: str) -> dict:
    try:
        return skip_shift_report(business_date, _active_station())
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/business-days/{business_date}/supplements")
def get_manual_supplements(business_date: str) -> dict:
    station = _active_station()
    supplements = manual_supplements_for_business_day(business_date, station)
    workbook = load_business_day_workbook(business_date, station)
    requirements: list[dict[str, Any]] = []
    payment_preview: dict[str, Any] | None = None
    if workbook is not None:
        requirements = build_supplement_requirements(
            workbook,
            build_dashboard_summary(workbook),
            shift_report_for_business_day(business_date, station),
            supplements,
            shift_for_business_day(business_date, station),
        )
        payment_preview = _payment_preview(
            workbook,
            build_dashboard_summary(workbook),
            shift_report_for_business_day(business_date, station),
            supplements,
        )
    return {
        "business_date": business_date,
        "supplements": supplements,
        "supplement_requirements": requirements,
        "payment_preview": payment_preview,
    }


@app.put("/api/business-days/{business_date}/supplements/{category}")
def put_manual_supplement(business_date: str, category: str, request: SupplementRequest) -> dict:
    if category not in _SUPPLEMENT_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"不支持的补录类别：{category}")
    if category == "payment_review" and not _valid_payment_review({"data": request.data}):
        raise HTTPException(
            status_code=400,
            detail="收款对账无效：请勾选“无需修改，按系统值”，或至少填写一项现金、富友或充值退款的非负实际金额。",
        )
    data = request.data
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
        station = _active_station()
        workbook = load_business_day_workbook(business_date, station)
        if workbook is None:
            raise HTTPException(status_code=404, detail="该业务日没有可用订单数据，无法确认人工快报依据。")
        saved_shift = shift_for_business_day(business_date, station)
        shift_report = shift_report_for_business_day(business_date, station)
        supplements = manual_supplements_for_business_day(business_date, station)
        shift_input = _assemble_shift_input(
            business_date, station, "preview", workbook, saved_shift, shift_report, supplements, [],
        )
        data = {**data, "basis_signature": price_detail_basis_signature(workbook, shift_input)}
    try:
        supplement = save_manual_supplement(
            business_date,
            category,
            data,
            recorded_by=request.recorded_by,
            reason=request.reason,
            station_name=_active_station(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"business_date": business_date, "supplement": supplement}


@app.delete("/api/business-days/{business_date}/supplements/{category}")
def delete_manual_supplement_endpoint(business_date: str, category: str) -> dict:
    if category not in _SUPPLEMENT_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"不支持的补录类别：{category}")
    deleted = delete_manual_supplement(business_date, category, _active_station())
    if not deleted:
        raise HTTPException(status_code=404, detail="该补录不存在，无需删除。")
    return {"business_date": business_date, "deleted": category}


def get_shift_payload(business_date: str, saved: dict | None = None) -> dict:
    station = _active_station()
    template = default_shift_input(station_settings())
    saved = saved or shift_for_business_day(business_date, station)
    if not saved:
        return {**template, "business_date": business_date, "status": "draft", "business_day_status": "open"}
    saved_guns = {int(row["gun_no"]): row for row in saved.get("gun_rows", [])}
    saved_tanks = list(saved.get("tank_rows", []))
    return {
        **template,
        **saved,
        "gun_rows": [{**row, **saved_guns.get(int(row["gun_no"]), {})} for row in template["gun_rows"]],
        "tank_rows": saved_tanks or template["tank_rows"],
    }


@app.get("/api/shifts/{business_date}")
def get_shift(business_date: str) -> dict:
    return get_shift_payload(business_date)


@app.put("/api/shifts/{business_date}/draft")
def save_shift_draft_endpoint(business_date: str, request: ShiftRequest) -> dict:
    try:
        return get_shift_payload(business_date, save_shift_draft(business_date, request.payload, _active_station()))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.put("/api/shifts/{business_date}/handover")
def submit_shift_handover(business_date: str, request: ShiftRequest) -> dict:
    return get_shift_payload(business_date, save_shift_handover(business_date, request.payload, _active_station()))


@app.post("/api/shifts/{business_date}/takeover")
def submit_shift_takeover(business_date: str, request: ShiftRequest) -> dict:
    try:
        return get_shift_payload(business_date, confirm_shift_takeover(business_date, request.payload, _active_station()))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/shifts/{business_date}/return")
def return_shift_handover_endpoint(business_date: str, request: ShiftRequest) -> dict:
    try:
        return get_shift_payload(business_date, return_shift_handover(business_date, request.payload, _active_station()))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _dashboard_payload(upload: dict) -> dict:
    workbook_path = project_root() / str(upload["stored_path"])
    if not workbook_path.exists():
        raise HTTPException(status_code=404, detail="订单明细原始文件不存在，请重新上传。")
    workbook = load_order_workbook(workbook_path)
    summary = upload.get("summary") or asdict(build_dashboard_summary(workbook))
    history = dashboard_history()
    member_workbooks = []
    member_records = upload_history_records()
    for record in member_records:
        historical_path = project_root() / str(record["stored_path"])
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


@app.get("/api/dashboard/current")
def dashboard_current() -> dict:
    upload = latest_upload_record()
    if not upload:
        return {"upload_id": None, "filename": "", "business_date": "", "summary": None, "analytics": None}
    return _dashboard_payload(upload)


@app.get("/api/dashboard/days")
def dashboard_days() -> dict:
    return {"days": upload_days()}


@app.get("/api/dashboard/day/{business_date}")
def dashboard_day(business_date: str) -> dict:
    upload = upload_record_for_date(business_date)
    if not upload:
        raise HTTPException(status_code=404, detail="没有找到该日期的订单明细。")
    return _dashboard_payload(upload)


def _assemble_shift_input(
    business_date: str,
    station: str,
    mode: str,
    workbook: Any,
    saved_shift: dict[str, Any] | None,
    shift_report: dict[str, Any] | None,
    supplements: dict[str, dict[str, Any]],
    requirements: list[dict[str, Any]],
    extra_shift_input: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the shared report input used by preview models and xlsx exports."""
    shift_input = default_shift_input(station_settings())
    shift_input["station_name"] = station
    if mode == "formal" and saved_shift:
        shift_input.update(saved_shift)
    else:
        shift_input.update(extra_shift_input or {})
    classified_data = (supplements.get("classified_sales") or {}).get("data") or {}
    # Legacy persisted records omitted confirmed; explicit drafts never become report facts.
    classified_confirmed = classified_data.get("confirmed", classified_data.get("status", "confirmed") == "confirmed") is True
    shift_input["classified_sales_supplement"] = classified_data if classified_confirmed else {}
    classified_rows = shift_input["classified_sales_supplement"].get("rows") or []
    return_oil_record = supplements.get("return_oil") or {}
    shift_input["return_oil_supplement"] = dict(return_oil_record.get("data") or {})
    if classified_rows:
        classified_returns: dict[str, float] = {}
        for row in classified_rows:
            oil = str(row.get("oil") or "").strip()
            classified_returns[oil] = round(classified_returns.get(oil, 0.0) + _num(row.get("returned")), 2)
        shift_input["return_oil_supplement"]["rows"] = [
            {"oil": oil, "liters": liters} for oil, liters in classified_returns.items()
        ]
    if shift_report:
        shift_input["shift_report"] = shift_report
        # Resolve confirmed classified returns before constructing gun and sales models.
        returned_by_oil = {
            str(item.get("oil") or "").strip(): item.get("liters")
            for item in (shift_input["return_oil_supplement"].get("rows") or [])
            if str(item.get("oil") or "").strip() and item.get("liters") not in (None, "")
        }
        returned_by_gun = {
            int(row["gun_no"]): row.get("returned_liters")
            for row in (saved_shift or {}).get("gun_rows", [])
            if row.get("gun_no") is not None and row.get("returned_liters") not in (None, "")
        }
        imported_guns = {
            int(row["gun_no"]): {
                "gun_no": int(row["gun_no"]),
                "oil": row.get("oil"),
                "start_meter": row.get("start_volume"),
                "end_meter": row.get("end_volume"),
                "returned_liters": None,
            }
            for row in shift_report.get("guns", [])
            if row.get("gun_no") is not None
        }
        saved_guns = {
            int(row["gun_no"]): row
            for row in (saved_shift or {}).get("gun_rows", [])
            if row.get("gun_no") is not None
        }
        shift_input["saved_gun_rows"] = list(saved_guns.values())
        shift_input["gun_rows"] = [
            {**row, **saved_guns.get(gun_no, {})}
            for gun_no, row in sorted(imported_guns.items())
        ]
        oil_written: set[str] = set()
        for row in shift_input.get("gun_rows", []):
            gun_no = row.get("gun_no")
            oil = str(row.get("oil") or "").strip()
            if oil in returned_by_oil:
                # 按油品补录映射到该油品第一把枪，其余枪清空避免重复计入
                row["returned_liters"] = None if oil in oil_written else returned_by_oil[oil]
                oil_written.add(oil)
            elif gun_no is not None and int(gun_no) in returned_by_gun:
                row["returned_liters"] = returned_by_gun[int(gun_no)]
        # 综合班报“罐号”是按油品汇总的系统槽位，不是现场实体罐号。
        # 实体罐始终以站点 tank_map 为骨架，仅叠加同一 (罐号, 品种) 的人工读数。
        configured_tanks = default_shift_input(station_settings())["tank_rows"]
        saved_tanks = list((saved_shift or {}).get("tank_rows") or [])
        shift_input["tank_rows"] = saved_tanks or configured_tanks
        shift_input["shift_report_tank_reference"] = list(shift_report.get("tanks") or [])
    # 前日销量/增减/累计：预览和正式报表都注入本地历史（累计自本地最早业务日起算）
    shift_input["sales_history"] = _preview_sales_history(business_date, station)
    shift_input["non_oil_supplement"] = (supplements.get("non_oil") or {}).get("data") or {}
    shift_input["payment_review_supplement"] = (supplements.get("payment_review") or {}).get("data") or {}
    shift_input["system_shift_report_basis"] = bool(shift_report and not return_oil_record and not classified_rows)
    # 今日工作中的人员字段进入交接班表签字区；完整交接班保存值仍具有更高优先级。
    return_oil_data = shift_input["return_oil_supplement"]
    if not shift_input.get("handover_leader") and return_oil_data.get("handover_person"):
        shift_input["handover_leader"] = str(return_oil_data["handover_person"]).strip()
    if not shift_input.get("bookkeeper") and return_oil_record.get("recorded_by"):
        shift_input["bookkeeper"] = str(return_oil_record["recorded_by"]).strip()
    # 交班表现金只能来自人工补录或已保存交接班，不能用班报现金销售合计代替。
    if shift_input.get("cash_actual") in (None, "") and saved_shift and saved_shift.get("cash_actual") is not None:
        shift_input["cash_actual"] = saved_shift["cash_actual"]
    shift_input["shift_report_cash_sales_amount"] = shift_report_cash_sales_amount(shift_report)
    price_detail_data = (supplements.get("price_detail") or {}).get("data") or {}
    shift_input["price_detail_rows"] = price_detail_data.get("rows") or []
    shift_input["price_detail_basis_signature"] = price_detail_data.get("basis_signature")
    shift_input["supplement_requirements"] = requirements
    shift_input["business_date"] = business_date
    shift_input["report_mode"] = mode
    return shift_input


def _payment_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_payment_model(
        workbook,
        shift_input,
        payment_columns_with_review=_payment_columns_with_review,
        payment_columns_from_orders=_payment_columns_from_orders,
        shift_report_data=_shift_report_data,
        return_oil_and_cash_values=_return_oil_and_cash_values,
        store_item_rows=_store_item_rows,
        pending_supplement_rows=_pending_supplement_rows,
        num=_num,
    )


def _sales_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_sales_model(
        workbook,
        shift_input,
        sales_history_values=_sales_history_values,
        shift_volume_comparison=_shift_volume_comparison,
        shift_price_detail_rows=_shift_price_detail_rows,
        auto_price_tier_rows=_auto_price_tier_rows,
        shift_report_data=_shift_report_data,
        num=_num,
        classified_price_detail_rows=_classified_price_detail_rows,
    )


def _handover_preview_model(workbook: Any, shift_input: dict[str, Any]) -> dict[str, Any]:
    return build_handover_model(
        workbook,
        shift_input,
        shift_report_data=_shift_report_data,
        classified_payment_rows=_classified_payment_rows,
        classified_customer_rows=_classified_customer_rows,
        sales_by_oil=_sales_by_oil,
        num=_num,
    )


@app.get("/api/business-days/{business_date}/report-preview")
def get_report_preview(business_date: str) -> dict:
    station = _active_station()
    workbook = load_business_day_workbook(business_date, station)
    if workbook is None:
        raise HTTPException(status_code=404, detail="该业务日没有可用订单数据。")
    saved_shift = shift_for_business_day(business_date, station)
    shift_report = shift_report_for_business_day(business_date, station)
    supplements = manual_supplements_for_business_day(business_date, station)
    requirements = build_supplement_requirements(
        workbook, build_dashboard_summary(workbook), shift_report, supplements, saved_shift,
    )
    shift_input = _assemble_shift_input(
        business_date,
        station,
        "preview",
        workbook,
        saved_shift,
        shift_report,
        supplements,
        requirements,
    )
    day_state = business_day_state(business_date, station)
    return {
        "business_date": business_date,
        "station_name": station,
        "data_status": "latest",
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "supplements": supplements,
        "supplement_requirements": requirements,
        "tank_rows": shift_input.get("tank_rows") or [],
        "payment": _payment_preview_model(workbook, shift_input),
        "sales": _sales_preview_model(workbook, shift_input),
        "handover": _handover_preview_model(workbook, shift_input),
    }


@app.post("/api/reports/generate")
def generate_report_files(request: ReportRequest) -> dict:
    ensure_runtime_dirs()
    if request.business_date:
        station = _active_station()
        workbook = load_business_day_workbook(request.business_date, station)
        if workbook is None:
            raise HTTPException(status_code=404, detail="该业务日没有可用订单数据。")
        mode = request.mode if request.mode in {"preview", "formal"} else "preview"
        saved_shift = shift_for_business_day(request.business_date, station)
        shift_report = shift_report_for_business_day(request.business_date, station)
        day_state = business_day_state(request.business_date, station)
        report_basis = "orders_only" if day_state["shift_report_mode"] == "skipped" else "orders_and_shift"
        if mode == "formal":
            # formal 门槛：班报确认（业务日置 confirmed）或旧的交接班 confirmed 任一即可
            day_status = day_state["status"]
            shift_confirmed = bool(saved_shift and saved_shift.get("status") == "confirmed")
            if not (shift_confirmed or day_status == "confirmed" or report_basis == "orders_only"):
                raise HTTPException(status_code=409, detail="正式报表需要确认班报；如当天不上传班报，请先明确选择仅订单数据出报。")
        supplements = manual_supplements_for_business_day(request.business_date, station)
        requirements = build_supplement_requirements(
            workbook, build_dashboard_summary(workbook), shift_report, supplements, saved_shift,
        )
        report_warnings: list[str] = []
        payment_review_missing = any(
            item.get("key") == "payment_review" and item.get("status") == "missing"
            for item in requirements
        )
        if mode == "formal" and payment_review_missing:
            # 对账属于财务风险提示，不再作为生成门槛。未确认时保留系统推导值，
            # 其他已保存补录（尤其非油品渠道金额）仍独立进入正式报表。
            report_warnings.append(
                "油品销售/会员充值的现金·富友尚未人工对账，本次按系统参考值生成；"
                "非油品销售的人工补录已照常采用。"
            )
        shift_input = _assemble_shift_input(
            request.business_date,
            station,
            mode,
            workbook,
            saved_shift,
            shift_report,
            supplements,
            requirements,
            request.shift_input,
        )
        output_dir = report_output_dir(request.business_date, shift_input.get("station_name"))
        database_backup = backup_database()
        generated = generate_reports(workbook, shift_input, output_dir)
        manifest = {
            "business_date": request.business_date,
            "station_name": shift_input.get("station_name"),
            "mode": mode,
            "report_basis": report_basis,
            "shift_status": saved_shift.get("status") if saved_shift else "not_started",
            "supplements": supplements,
            "supplement_requirements": requirements,
            "warnings": report_warnings,
            "database_backup": str(database_backup.resolve()) if database_backup else None,
            "reports": {key: path.name for key, path in generated.items()},
        }
        manifest_path = output_dir / "manifest.json"
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
        record_business_day_report_batch(request.business_date, generated, station, report_basis)
        log_operation("reports_generated", f"{request.business_date} 已生成{ '正式' if mode == 'formal' else '预览'}报表")
        return {
            "batch_id": output_dir.name,
            "mode": mode,
            "report_basis": report_basis,
            "warnings": report_warnings,
            "archive": {"absolute_dir": str(output_dir.resolve()), "relative_dir": str(output_dir.relative_to(project_root()))},
            "manifest_path": str(manifest_path.resolve()),
            "files": [
                {"type": key, "filename": path.name, "path": str(path.resolve()), "download_url": f"/api/reports/file/{output_dir.name}/{path.name}"}
                for key, path in generated.items()
            ],
        }

    upload = upload_record(request.upload_id)
    if not upload:
        raise HTTPException(status_code=404, detail="没有找到对应的订单明细上传记录，请重新上传。")

    workbook_path = project_root() / str(upload["stored_path"])
    if not workbook_path.exists():
        raise HTTPException(status_code=404, detail="订单明细原始文件不存在，请重新上传。")

    workbook = load_order_workbook(workbook_path)
    shift_input = default_shift_input(station_settings())
    shift_input["station_name"] = _active_station()
    shift_input.update(request.shift_input or {})
    # Legacy uploads have an archived business date. Keep reports bound to that
    # date instead of allowing request data or today's boundary to reclassify it.
    shift_input["business_date"] = str(upload["business_date"])
    output_dir = report_output_dir(str(upload["business_date"]), shift_input.get("station_name"))
    generated = generate_reports(workbook, shift_input, output_dir)
    record_report_batch(request.upload_id, generated, _active_station())
    try:
        relative_dir = str(output_dir.relative_to(project_root()))
    except ValueError:
        relative_dir = str(output_dir)
    return {
        "archive": {
            "relative_dir": relative_dir,
            "absolute_dir": str(output_dir.resolve()),
        },
        "reports": {
            key: f"/api/reports/download/{request.upload_id}/{path.name}"
            for key, path in generated.items()
        },
        "report_paths": {key: str(path.resolve()) for key, path in generated.items()},
    }


@app.get("/api/reports/download/{upload_id}/{filename}")
def download_report(upload_id: str, filename: str) -> FileResponse:
    try:
        path = registered_report_file(filename, _active_station(), upload_id=upload_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status_code=404, detail="报表文件不存在。")
    return FileResponse(path, filename=filename)


@app.get("/api/reports/file/{batch_id}/{filename}")
def download_report_file(batch_id: str, filename: str) -> FileResponse:
    try:
        path = registered_report_file(filename, _active_station(), batch_id=batch_id)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if path is None:
        raise HTTPException(status_code=404, detail="没有找到指定报表批次中的文件。")
    return FileResponse(path, filename=filename)


@app.get("/api/reports/history")
def list_report_history() -> dict:
    ensure_runtime_dirs()
    return {"reports": report_history(_active_station())}


@app.get("/api/logs")
def list_operation_logs() -> dict:
    ensure_runtime_dirs()
    return {"operations": operation_history()}


# ---------------------------------------------------------------------------
# 经营分析：有订单的业务日直接纳入统计，本地模式返回原始客户信息。

_V2_SEGMENTS = {
    "core",
    "important_keep",
    "important_develop",
    "potential",
    "dormant",
    "low_frequency_low_value",
    "general",
}
_V2_SORT_KEYS = {
    "rfm_score",
    "r",
    "f",
    "m",
    "amount",
    "orders",
    "active_days",
    "last_business_date",
    "average_ticket",
}


def _parse_v2_cutoff(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.strip()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        raise HTTPException(status_code=422, detail="cutoff 必须是 YYYY-MM-DD 格式的有效日期。")
    try:
        return datetime.strptime(text, "%Y-%m-%d").date().isoformat()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="cutoff 必须是 YYYY-MM-DD 格式的有效日期。") from exc


def _load_v2_analytics(station: str, requested_cutoff: str | None) -> dict:
    # 进程内 LRU 记忆化：数据修订签名未变时复用上次构建结果，避免翻页/搜索全量重算。
    return load_analytics_v2(station, requested_cutoff, _build_v2_analytics)


def _build_customer_intelligence(station: str, requested_cutoff: str | None) -> dict:
    return build_customer_intelligence(customer_daily_metrics(station, cutoff=requested_cutoff), requested_cutoff)


def _load_customer_intelligence(station: str, requested_cutoff: str | None) -> dict:
    # RFM V4 reads the incremental fact table rather than replaying each
    # historical workbook. It deliberately has its own cache namespace.
    return load_analytics_v2(
        station,
        requested_cutoff,
        _build_customer_intelligence,
        namespace="customer-intelligence-v5-actions",
    )


def _warm_v2_analytics(station: str) -> None:
    """数据写入成功后后台预热默认 cutoff 的分析结果。"""
    warm_async(station, _build_v2_analytics)


def _build_v2_analytics(station: str, requested_cutoff: str | None) -> dict:
    # 经营分析以订单明细为事实来源：只要业务日已有结构化订单就纳入。
    # 班报是否上传/确认影响对账和报表，不应让当天经营与客户数据从分析中消失。
    days = analytics_business_days(station, cutoff=requested_cutoff)
    usable_meta = list(days)
    if requested_cutoff is None:
        latest = max((item["business_date"] for item in usable_meta), default=None)
        requested_cutoff = latest or date.today().isoformat()
    latest_available = max((item["business_date"] for item in usable_meta), default=None)
    effective_cutoff = min(requested_cutoff, latest_available) if latest_available else requested_cutoff

    order_days: list[tuple[str, Any]] = []
    for item in usable_meta:
        if item["business_date"] > requested_cutoff:
            continue
        workbook = load_business_day_workbook(item["business_date"], station)
        if workbook is not None:
            order_days.append((item["business_date"], workbook))
    return build_analytics_v2(order_days, [], effective_cutoff, requested_cutoff=requested_cutoff)


def _v2_list_item(customer: dict) -> dict:
    return {
        # 本地部署版：客户分析直接展示原始导出字段，方便站内核对订单。
        "customer_id": customer["business_id"],
        "phone": customer.get("latest_phone") or "",
        "segments": list(customer["segments"]),
        "active_days": customer["active_days"],
        "recent_active_days": customer["recent_active_days"],
        "orders": customer["orders"],
        "fuel_paid_amount": customer["fuel_paid_amount"],
        "volume_liters": customer["volume_liters"],
        "average_ticket": customer["average_ticket"],
        "first_business_date": customer["first_business_date"],
        "last_business_date": customer["last_business_date"],
    }


def _customer_intelligence_overview(result: dict) -> dict:
    return {
        "model": result["model"],
        "action_summary": result["action_summary"],
        "platform_account_count": result["model"]["platform_account_count"],
    }


@app.get("/api/analytics/overview")
def analytics_v2_overview(cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _load_v2_analytics(_active_station(), requested)
    output = {key: value for key, value in result.items() if key != "_customers"}
    intelligence = _load_customer_intelligence(_active_station(), requested)
    output["customer_intelligence"] = _customer_intelligence_overview(intelligence)
    return output


@app.get("/api/analytics/customer-actions")
def analytics_customer_actions(
    action: str,
    cutoff: Optional[str] = None,
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    if action not in {"repurchase", "maintain", "churn"}:
        raise HTTPException(status_code=422, detail=f"未知客户行动类型：{action}")
    result = _load_customer_intelligence(_active_station(), requested)
    return {
        "action": action,
        "summary": result["action_summary"][action],
        "items": result["action_lists"][action],
        "model_summary": result["model"],
    }


@app.get("/api/analytics/customer-search")
def analytics_customer_search(
    q: str,
    cutoff: Optional[str] = None,
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    needle = q.strip().lower()
    if not needle:
        raise HTTPException(status_code=422, detail="请输入客户编号、手机号、卡号或车牌。")
    result = _load_customer_intelligence(_active_station(), requested)
    personal = list(result["customer_index"].values())
    matched = [
        customer for customer in personal
        if any(needle in str(customer.get(field, "")).lower() for field in ("customer_id", "phone", "card", "plate"))
    ]
    matched.sort(
        key=lambda customer: (
            0 if customer["customer_id"].lower() == needle else 1,
            -customer["priority"],
            customer["customer_id"],
        )
    )
    return {"query": q.strip(), "items": matched[:20], "total": len(matched), "limit": 20}


@app.get("/api/analytics/customers")
def analytics_v2_customers(
    cutoff: Optional[str] = None,
    segment: Optional[str] = None,
    tag: Optional[str] = None,
    account_type: str = "personal",
    search: Optional[str] = None,
    sort_by: str = "rfm_score",
    sort_order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    if segment is not None and segment not in _V2_SEGMENTS:
        raise HTTPException(status_code=422, detail=f"未知客户分层：{segment}")
    if account_type not in {"personal", "platform"}:
        raise HTTPException(status_code=422, detail="account_type 仅支持 personal/platform。")
    if account_type == "platform" and segment is not None:
        raise HTTPException(status_code=422, detail="疑似平台账户不参与 RFM 分层。")
    if sort_by not in _V2_SORT_KEYS:
        raise HTTPException(status_code=422, detail=f"不支持的排序字段：{sort_by}")
    if sort_order not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_order 仅支持 asc/desc。")
    result = _load_customer_intelligence(_active_station(), requested)
    if tag is not None and tag not in result["fact_tags"]:
        raise HTTPException(status_code=422, detail=f"未知事实标签：{tag}")
    if account_type == "platform":
        customers = list(result["platform_accounts"])
    elif segment is not None:
        customers = list(result["customers"].get(segment, []))
    else:
        customers = list(result["customer_index"].values())
    if tag:
        customers = [customer for customer in customers if tag in customer.get("fact_tags", [])]
    if search:
        needle = search.strip().lower()
        customers = [
            customer for customer in customers
            if any(needle in str(customer.get(field, "")).lower() for field in ("customer_id", "phone", "card", "plate"))
        ]

    sort_getters = {
        "rfm_score": lambda customer: customer.get("priority", customer.get("max_daily_orders", 0)),
        "r": lambda customer: customer.get("rfm", {}).get("r", 0),
        "f": lambda customer: customer.get("rfm", {}).get("f", 0),
        "m": lambda customer: customer.get("rfm", {}).get("m", 0),
        "amount": lambda customer: customer["fuel_paid_amount"],
        "orders": lambda customer: customer["orders"],
        "active_days": lambda customer: customer["active_days"],
        "last_business_date": lambda customer: customer["last_business_date"],
        "average_ticket": lambda customer: customer["fuel_paid_amount"] / max(customer["orders"], 1),
    }
    customers = sorted(
        customers,
        key=lambda customer: (sort_getters[sort_by](customer), customer["customer_id"]),
        reverse=sort_order == "desc",
    )
    total = len(customers)
    start = (page - 1) * page_size
    return {
        "items": customers[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "cutoff": requested or result["model"]["analysis_to"],
        "account_type": account_type,
        "selected_segment": segment,
        "selected_tag": tag,
        "model_summary": result["model"],
        "segments": result["segments"],
        "fact_tags": result["fact_tags"],
        "platform_account_count": result["model"]["platform_account_count"],
    }


@app.get("/api/analytics/customers/{customer_id:path}")
def analytics_v2_customer_detail(customer_id: str, cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _load_v2_analytics(_active_station(), requested)
    intelligence = _load_customer_intelligence(_active_station(), requested)
    customers = result["_customers"]
    target = next((customer for customer in customers if customer["business_id"] == customer_id), None)
    personal_profile = intelligence["customer_index"].get(customer_id)
    platform_profile = intelligence["platform_index"].get(customer_id)
    if target is None:
        raise HTTPException(status_code=404, detail="没有找到该客户。")

    links = []
    for other in customers:
        if other["business_id"] == target["business_id"]:
            continue
        signals = []
        if target["phones"] & other["phones"]:
            signals.append("phone")
        if target["cards"] & other["cards"]:
            signals.append("card")
        if target["plates"] & other["plates"]:
            signals.append("plate")
        if signals:
            links.append({"customer_id": other["business_id"], "signals": signals})

    recent_change = {
        "fuel_paid_amount": {
            "recent": target["recent_fuel_paid_amount"],
            "previous": target["previous_fuel_paid_amount"],
            "absolute_change": round(target["recent_fuel_paid_amount"] - target["previous_fuel_paid_amount"], 2),
            "relative_change": (
                None
                if target["previous_fuel_paid_amount"] == 0
                else round(
                    (target["recent_fuel_paid_amount"] - target["previous_fuel_paid_amount"])
                    / target["previous_fuel_paid_amount"],
                    4,
                )
            ),
        },
        "orders": {
            "recent": target["recent_orders"],
            "previous": target["previous_orders"],
            "absolute_change": target["recent_orders"] - target["previous_orders"],
            "relative_change": (
                None
                if target["previous_orders"] == 0
                else round((target["recent_orders"] - target["previous_orders"]) / target["previous_orders"], 4)
            ),
        },
    }
    profile = personal_profile or platform_profile or {}
    return {
        "customer_id": target["business_id"],
        "account_type": "platform" if platform_profile else "personal",
        "phone": target.get("latest_phone") or "",
        "card": target.get("latest_card") or "",
        "plate": target.get("latest_plate") or "",
        "active_days": target["active_days"],
        "orders": target["orders"],
        "fuel_paid_amount": target["fuel_paid_amount"],
        "volume_liters": target["volume_liters"],
        "average_ticket": target["average_ticket"],
        "average_volume_per_order": target["average_volume_per_order"],
        "first_business_date": target["first_business_date"],
        "last_business_date": target["last_business_date"],
        "favorite_oil": target["favorite_oil"],
        "favorite_payment": target["favorite_payment"],
        "common_time_range": target["common_time_range"],
        "discount_amount": target["discount_amount"],
        "discount_rate": target["discount_rate"],
        "recharge_signal": {"has_recharge": target["recharge_amount"] > 0, "recharge_amount": target["recharge_amount"]},
        "rfm_segment": profile.get("rfm_segment"),
        "rfm_segment_label": profile.get("rfm_segment_label", ""),
        "rfm": profile.get("rfm"),
        "rfm_reason": profile.get("rfm_reason", ""),
        "fact_tags": profile.get("fact_tags", []),
        "fact_tag_labels": profile.get("fact_tag_labels", []),
        "platform_signals": profile.get("signals", []),
        "action_type": profile.get("action_type", ""),
        "action_label": profile.get("action_label", ""),
        "action_reason": profile.get("action_reason", ""),
        "suggested_action": profile.get("suggested_action", ""),
        "customer_intelligence": profile,
        "recent_change": recent_change,
        "data_completeness": {
            "has_phone": bool(target["phones"]),
            "has_card": bool(target["cards"]),
            "has_plate": bool(target["plates"]),
            "cutoff": result["data_quality"]["cutoff"],
            "identified_coverage_rate": result["data_quality"]["identified_coverage_rate"],
        },
        "possible_identity_links": links,
    }


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
