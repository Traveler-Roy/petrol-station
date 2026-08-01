from __future__ import annotations

from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date, datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Optional
from uuid import uuid4

from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .analytics import build_analytics_v2, build_dashboard_summary, build_operational_analytics
from .analytics_cache import load_analytics_v2, warm_async
from .build_info import BUILD_ID
from .business_days import split_order_workbook
from .diagnostics import log_order_import_diagnostics
from .parser import load_order_workbook, validate_order_workbook
from .paths import bundled_resource_dir
from .references import parse_customer_reference
from .reconciliation import build_reconciliation
from .reports import _report_date, generate_reports
from . import security
from .shift import default_shift_input
from .shift_report_parser import load_shift_report, validate_shift_report
from .smart_import import PreviewExpiredError, create_preview, load_preview, remove_preview, staged_path
from .storage import manual_supplements_for_business_day, save_manual_supplement
from .storage import (
    ensure_runtime_dirs,
    analytics_business_days,
    business_days,
    business_day_history_metadata,
    business_day_state,
    backup_database,
    dashboard_history,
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
    reports_dir,
    runtime_dir,
    safe_filename,
    save_shift_handover,
    save_shift_draft,
    save_station_settings,
    station_settings,
    confirm_shift_takeover,
    return_shift_handover,
    shift_for_business_day,
    latest_report_file,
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
    import_hash_exists,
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


class PinSetupRequest(BaseModel):
    pin: str


class PinVerifyRequest(BaseModel):
    pin: str


class PinResetRequest(BaseModel):
    station_name: str


class SmartImportSelection(BaseModel):
    file_id: str
    selected: bool = True
    reference_business_date: str | None = None


class SmartImportCommitRequest(BaseModel):
    preview_id: str
    selections: list[SmartImportSelection]
    confirm_date_mismatch: bool = False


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
    counts = {item["station_name"]: item["business_day_count"] for item in list_stations_with_counts()}
    if counts.get(name, 0) > 0:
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
    report_status = {
        "generated": bool(item and item.get("reports")),
        "report_basis": (item or {}).get("report_basis") or "orders_and_shift",
        "needs_regeneration": bool((item or {}).get("needs_regeneration")),
    }
    if not include_files:
        return report_status
    if item is None:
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
    item = next(
        (
            row
            for row in report_history(station_name)
            if str(row.get("business_date")) == business_date
        ),
        None,
    )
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
    return {
        "business_date": business_date,
        "business_day_status": day_state["status"],
        "shift_report_mode": day_state["shift_report_mode"],
        "summary": summary,
        "previous_summary": previous_summary,
        "references": references,
        "supplements": supplements,
        "shift_report": shift_report,
        "source_batches": source_batches_for_business_day(business_date, station),
        "latest_report": _latest_business_day_report(business_date, station),
        "reconciliation": build_reconciliation(summary, references, shift, supplements, shift_report),
        "analytics": analytics,
    }


def _preview_sales_history(business_date: str, station_name: str | None = None) -> dict:
    """Build report-only comparison fields from earlier locally archived order days."""
    station = station_name or _active_station()
    density = station_settings()["density"]
    earlier_days = sorted(
        str(item["business_date"])
        for item in business_days(station)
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
        previous_by_oil = day_by_oil
        for oil, volume in day_by_oil.items():
            cumulative_tons[oil] = round(cumulative_tons.get(oil, 0.0) + volume * density.get(oil, 0.75) / 1000, 4)

    if not previous_by_oil:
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
        validation = validate_order_workbook(stored_path)
        if not validation.ok:
            rejected_dir = rejected_upload_dir()
            rejected_dir.mkdir(parents=True, exist_ok=True)
            (rejected_dir / f"{uuid4().hex}_{safe_filename(file.filename, f'rejected{suffix}')}").write_bytes(file_bytes)
            outcomes.append({"filename": file.filename, "validation": asdict(validation), "imports": []})
            continue
        workbook = load_order_workbook(stored_path)
        boundary = station_settings()["business_day_boundary"]
        split = split_order_workbook(workbook, boundary)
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
        for key in ("id", "filename", "kind", "status", "messages", "business_dates", "report_type", "file_hash", "byte_count", "suffix")
    }


@app.post("/api/smart-import/preview")
async def smart_import_preview(files: list[UploadFile] = File(...), station: Optional[str] = Form(None)) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or _active_station()
    boundary = str(station_settings()["business_day_boundary"])
    incoming: list[tuple[str, bytes]] = [(file.filename or "upload.xlsx", await file.read()) for file in files]
    hashes = {sha256(content).hexdigest() for _, content in incoming}
    manifest = create_preview(
        incoming, station_name, boundary,
        {file_hash for file_hash in hashes if import_hash_exists(file_hash, station_name)},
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
    order_dates = {day for item in selected if item["kind"] == "order" and item["status"] == "ready" for day in item["business_dates"]}
    shift_dates = {day for item in selected if item["kind"] == "shift_report" and item["status"] == "ready" for day in item["business_dates"]}
    if order_dates and shift_dates and order_dates != shift_dates and not request.confirm_date_mismatch:
        raise HTTPException(status_code=409, detail="订单明细与综合班报的业务日不一致，请确认后分别导入。")
    # Validate every selected reference before any file is persisted.  A bad
    # reference is a per-file skip; it must not turn a valid mixed batch into
    # a half-written HTTP error response.
    expected_dates = order_dates | shift_dates
    reference_errors: dict[str, str] = {}
    writable_count = 0
    for item in selected:
        if item["kind"] in {"order", "shift_report"} and item["status"] == "ready":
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
    if not writable_count:
        reason = next(iter(reference_errors.values()), "没有可导入的文件。")
        raise HTTPException(status_code=422, detail=reason)
    files: list[dict] = []
    imported_dates: set[str] = set()
    successful_order_dates: set[str] = set()
    successful_shift_dates: set[str] = set()
    for item in manifest["files"]:
        selected_item = choice.get(item["id"])
        if not selected_item or not selected_item.selected or item["status"] in {"skipped", "needs_business_date"} and item["kind"] != "reference":
            files.append({**_smart_import_public_item(item), "status": "skipped"})
            continue
        try:
            if item["id"] in reference_errors:
                files.append({**_smart_import_public_item(item), "status": "skipped", "messages": [reference_errors[item["id"]]]})
                continue
            source = staged_path(root, item)
            if item["kind"] == "order" and item["status"] == "ready":
                target = _copy_smart_import_source(source, "order", item["business_dates"][0], item["file_hash"], item["filename"])
                workbook = load_order_workbook(target)
                split = split_order_workbook(workbook, boundary)
                log_order_import_diagnostics(
                    file_hash=item["file_hash"], byte_count=item["byte_count"], suffix=item["suffix"],
                    station_name=station_name, boundary=boundary, business_workbooks=split,
                )
                result = record_order_import(item["filename"], item["file_hash"], target, split, station_name)
                dates = {str(entry["business_date"]) for entry in result}
                successful_order_dates.update(dates)
                imported_dates.update(dates)
                files.append({**_smart_import_public_item(item), "status": "imported", "imports": result})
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
        if workbook is None:
            continue
        days.append(
            {
                **item,
                "summary": asdict(build_dashboard_summary(workbook)),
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


_SUPPLEMENT_CATEGORIES = {"non_oil", "price_detail", "recharge_adjustment", "payment_review", "return_oil"}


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
    return {
        "business_date": business_date,
        "supplements": manual_supplements_for_business_day(business_date, _active_station()),
    }


@app.put("/api/business-days/{business_date}/supplements/{category}")
def put_manual_supplement(business_date: str, category: str, request: SupplementRequest) -> dict:
    if category not in _SUPPLEMENT_CATEGORIES:
        raise HTTPException(status_code=400, detail=f"不支持的补录类别：{category}")
    try:
        supplement = save_manual_supplement(
            business_date,
            category,
            request.data,
            recorded_by=request.recorded_by,
            reason=request.reason,
            station_name=_active_station(),
        )
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"business_date": business_date, "supplement": supplement}


def get_shift_payload(business_date: str, saved: dict | None = None) -> dict:
    station = _active_station()
    template = default_shift_input(station_settings())
    saved = saved or shift_for_business_day(business_date, station)
    if not saved:
        return {**template, "business_date": business_date, "status": "draft", "business_day_status": "open"}
    saved_guns = {int(row["gun_no"]): row for row in saved.get("gun_rows", [])}
    saved_tanks = {(int(row["tank_no"]), str(row["oil"])): row for row in saved.get("tank_rows", [])}
    return {
        **template,
        **saved,
        "gun_rows": [{**row, **saved_guns.get(int(row["gun_no"]), {})} for row in template["gun_rows"]],
        "tank_rows": [
            {**row, **saved_tanks.get((int(row["tank_no"]), str(row["oil"])), {})}
            for row in template["tank_rows"]
        ],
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
            day_status = next(
                (item.get("status") for item in business_days(station) if str(item["business_date"]) == request.business_date),
                "open",
            )
            shift_confirmed = bool(saved_shift and saved_shift.get("status") == "confirmed")
            if not (shift_confirmed or day_status == "confirmed" or report_basis == "orders_only"):
                raise HTTPException(status_code=409, detail="正式报表需要确认班报；如当天不上传班报，请先明确选择仅订单数据出报。")
        shift_input = default_shift_input(station_settings())
        shift_input["station_name"] = station
        if mode == "formal" and saved_shift:
            shift_input.update(saved_shift)
        else:
            shift_input.update(request.shift_input or {})
        supplements = manual_supplements_for_business_day(request.business_date, station)
        if shift_report:
            shift_input["shift_report"] = shift_report
            # 回罐补录：优先按油品补录（manual_supplements/return_oil），无补录时回退旧的按枪录入
            returned_by_oil = {
                str(item.get("oil") or "").strip(): item.get("liters")
                for item in (((supplements.get("return_oil") or {}).get("data") or {}).get("rows") or [])
                if str(item.get("oil") or "").strip() and item.get("liters") not in (None, "")
            }
            returned_by_gun = {
                int(row["gun_no"]): row.get("returned_liters")
                for row in (saved_shift or {}).get("gun_rows", [])
                if row.get("gun_no") is not None and row.get("returned_liters") not in (None, "")
            }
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
        # 前日销量/增减/累计：预览和正式报表都注入本地历史（累计自本地最早业务日起算）
        shift_input["sales_history"] = _preview_sales_history(request.business_date, station)
        shift_input["non_oil_supplement"] = (supplements.get("non_oil") or {}).get("data") or {}
        shift_input["return_oil_supplement"] = (supplements.get("return_oil") or {}).get("data") or {}
        # 交班现金：return_oil 补录优先，其次交接班保存的现金（preview 模式 saved_shift 未合并进 shift_input）
        if shift_input.get("cash_actual") in (None, "") and saved_shift and saved_shift.get("cash_actual") is not None:
            shift_input["cash_actual"] = saved_shift["cash_actual"]
        shift_input["price_detail_rows"] = (supplements.get("price_detail") or {}).get("data", {}).get("rows") or []
        shift_input["business_date"] = request.business_date
        shift_input["report_mode"] = mode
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
    path = latest_report_file(upload_id, filename)
    if path is None:
        matches = list(reports_dir().glob(f"**/{filename}"))
        path = matches[0] if matches else None
    if path is None:
        raise HTTPException(status_code=404, detail="报表文件不存在。")
    return FileResponse(path, filename=filename)


@app.get("/api/reports/file/{batch_id}/{filename}")
def download_report_file(batch_id: str, filename: str) -> FileResponse:
    matches = list(reports_dir().glob(f"**/{batch_id}/{filename}"))
    if len(matches) != 1:
        raise HTTPException(status_code=404, detail="没有找到指定报表批次中的文件。")
    return FileResponse(matches[0], filename=filename)


@app.get("/api/reports/history")
def list_report_history() -> dict:
    ensure_runtime_dirs()
    return {"reports": report_history(_active_station())}


@app.get("/api/logs")
def list_operation_logs() -> dict:
    ensure_runtime_dirs()
    return {"operations": operation_history()}


# ---------------------------------------------------------------------------
# 经营分析 V2：正式指标只基于已确认业务日，客户标识一律脱敏输出。

_V2_SEGMENTS = {"stable_high_value", "single_high_spend", "active_repeat", "churn_attention", "new_customer"}
_V2_SORT_KEYS = {"amount", "orders", "active_days", "last_business_date", "average_ticket"}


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


def _v2_mask(business_id: str) -> str:
    return "C-" + sha256(business_id.encode("utf-8")).hexdigest()[:10]


def _load_v2_analytics(station: str, requested_cutoff: str | None) -> dict:
    # 进程内 LRU 记忆化：数据修订签名未变时复用上次构建结果，避免翻页/搜索全量重算。
    return load_analytics_v2(station, requested_cutoff, _build_v2_analytics)


def _warm_v2_analytics(station: str) -> None:
    """数据写入成功后后台预热默认 cutoff 的分析结果。"""
    warm_async(station, _build_v2_analytics)


def _build_v2_analytics(station: str, requested_cutoff: str | None) -> dict:
    # 查询本身限定 <= requested，不读取未来业务日；confirmed 与 unconfirmed 分开加载。
    days = analytics_business_days(station, cutoff=requested_cutoff)
    confirmed_meta = [item for item in days if item["status"] == "confirmed"]
    temporary_meta = [item for item in days if item["status"] != "confirmed"]
    if requested_cutoff is None:
        latest = max((item["business_date"] for item in confirmed_meta), default=None)
        requested_cutoff = latest or date.today().isoformat()
    latest_confirmed = max((item["business_date"] for item in confirmed_meta), default=None)
    effective_cutoff = min(requested_cutoff, latest_confirmed) if latest_confirmed else requested_cutoff

    confirmed: list[tuple[str, Any]] = []
    for item in confirmed_meta:
        if item["business_date"] > requested_cutoff:
            continue
        workbook = load_business_day_workbook(item["business_date"], station)
        if workbook is not None:
            confirmed.append((item["business_date"], workbook))
    temporary: list[tuple[str, Any]] = []
    for item in temporary_meta:
        if item["business_date"] > requested_cutoff:
            continue
        workbook = load_business_day_workbook(item["business_date"], station)
        if workbook is not None:
            temporary.append((item["business_date"], workbook))
    return build_analytics_v2(confirmed, temporary, effective_cutoff, requested_cutoff=requested_cutoff)


def _resolve_v2_business_id(result: dict, customer_id: str) -> str | None:
    """把路由上的客户标识解析回原始客户子编号。

    列表与详情只暴露脱敏 C- 标识；前端持有的就是脱敏 ID，因此详情与手机号
    查询必须同时接受原始子编号（向后兼容）和脱敏 C- 标识。脱敏标识是
    sha256 截断，不可逆推原始子编号，本身可以安全地出现在 URL 中。
    """
    for customer in result["_customers"]:
        if customer["business_id"] == customer_id:
            return customer["business_id"]
    for customer in result["_customers"]:
        if _v2_mask(customer["business_id"]) == customer_id:
            return customer["business_id"]
    return None


def _v2_list_item(customer: dict) -> dict:
    return {
        "customer_id": _v2_mask(customer["business_id"]),
        "segments": list(customer["segments"]),
        "active_days": customer["active_days"],
        "orders": customer["orders"],
        "fuel_paid_amount": customer["fuel_paid_amount"],
        "volume_liters": customer["volume_liters"],
        "average_ticket": customer["average_ticket"],
        "first_business_date": customer["first_business_date"],
        "last_business_date": customer["last_business_date"],
    }


@app.get("/api/analytics/overview")
def analytics_v2_overview(cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _load_v2_analytics(_active_station(), requested)
    return {key: value for key, value in result.items() if key != "_customers"}


@app.get("/api/analytics/customers")
def analytics_v2_customers(
    cutoff: Optional[str] = None,
    segment: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: str = "amount",
    sort_order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    if segment is not None and segment not in _V2_SEGMENTS:
        raise HTTPException(status_code=422, detail=f"未知客户分层：{segment}")
    if sort_by not in _V2_SORT_KEYS:
        raise HTTPException(status_code=422, detail=f"不支持的排序字段：{sort_by}")
    if sort_order not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_order 仅支持 asc/desc。")
    result = _load_v2_analytics(_active_station(), requested)
    customers = result["_customers"]
    if segment is not None:
        customers = [customer for customer in customers if segment in customer["segments"]]
    if search:
        needle = search.strip().lower()
        customers = [customer for customer in customers if needle in customer["business_id"].lower()]

    sort_getters = {
        "amount": lambda customer: customer["fuel_paid_amount"],
        "orders": lambda customer: customer["orders"],
        "active_days": lambda customer: customer["active_days"],
        "last_business_date": lambda customer: customer["last_business_date"],
        "average_ticket": lambda customer: customer["average_ticket"],
    }
    customers = sorted(
        customers,
        key=lambda customer: (sort_getters[sort_by](customer), customer["business_id"]),
        reverse=sort_order == "desc",
    )
    total = len(customers)
    start = (page - 1) * page_size
    items = [_v2_list_item(customer) for customer in customers[start : start + page_size]]
    return {
        "items": items,
        "total": total,
        "page": page,
        "page_size": page_size,
        "cutoff": result["data_quality"]["cutoff"],
        "thresholds": result["thresholds"],
        "segment_availability": {
            name: {"available": info["available"], "count": info["count"]}
            for name, info in result["customer_segments"].items()
        },
    }


@app.get("/api/analytics/customers/{customer_id:path}")
def analytics_v2_customer_detail(customer_id: str, cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _load_v2_analytics(_active_station(), requested)
    customers = result["_customers"]
    resolved_id = _resolve_v2_business_id(result, customer_id)
    target = next((customer for customer in customers if customer["business_id"] == resolved_id), None)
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
            links.append({"customer_id": _v2_mask(other["business_id"]), "signals": signals})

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
    return {
        "customer_id": _v2_mask(target["business_id"]),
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
        "segments": list(target["segments"]),
        "segment_reasons": target["segment_reasons"],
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


# ---------------------------------------------------------------------------
# 敏感信息受控访问：站长 PIN、短时授权、本机管理重置。


def _bearer_token(request: Request) -> str:
    scheme, _, value = str(request.headers.get("authorization") or "").partition(" ")
    if scheme.lower() != "bearer":
        return ""
    return value.strip()


@app.get("/api/security/pin/status")
def pin_status_endpoint() -> dict:
    return security.pin_status()


@app.post("/api/security/pin/setup")
def pin_setup_endpoint(request: PinSetupRequest) -> dict:
    try:
        security.setup_pin(request.pin, _active_station())
    except security.PinFormatError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except security.PinAlreadyConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"configured": True}


@app.post("/api/security/pin/verify")
def pin_verify_endpoint(request: PinVerifyRequest) -> dict:
    try:
        return security.verify_pin(request.pin, _active_station())
    except security.PinNotConfiguredError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except security.PinLockedError as exc:
        raise HTTPException(status_code=423, detail=str(exc)) from exc
    except security.PinInvalidError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc


@app.delete("/api/security/pin/authorization")
def pin_authorization_revoke_endpoint(request: Request) -> dict:
    token = _bearer_token(request)
    if not token or not security.revoke_authorization(token):
        raise HTTPException(status_code=401, detail="授权不存在或已失效。")
    return {"revoked": True}


@app.post("/api/security/pin/reset")
def pin_reset_endpoint(request: PinResetRequest, raw_request: Request) -> dict:
    """仅接受启动器管理模式签发的一次性本机管理 token，网页无法自行创建。"""
    try:
        security.reset_pin(_bearer_token(raw_request), request.station_name, _active_station())
    except security.AdminTokenError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except security.StationConfirmationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"reset": True}


@app.post("/api/analytics/customers/{customer_id:path}/phone/reveal")
def analytics_v2_customer_phone_reveal(customer_id: str, request: Request) -> JSONResponse:
    """短时授权内查看单个客户最近一次手机号；成功/拒绝/锁定/未找到均写审计。"""
    station = _active_station()
    token = _bearer_token(request)
    if not token or not security.validate_authorization(token, station):
        locked = security.pin_status()["locked"]
        security.record_audit(
            actor="anonymous",
            station_name=station,
            action="phone_reveal",
            result="locked" if locked else "denied",
            customer_business_id=customer_id,
        )
        detail = "PIN 已临时锁定，请稍后再验证。" if locked else "缺少有效授权，请先通过 PIN 验证。"
        raise HTTPException(status_code=401, detail=detail)
    phone = security.latest_customer_phone(station, customer_id)
    resolved_id = customer_id
    if phone is None and customer_id.startswith("C-"):
        # 前端只持有列表返回的脱敏 C- 标识；先按原始子编号直查，未命中再解析脱敏标识。
        resolved = _resolve_v2_business_id(_load_v2_analytics(station, None), customer_id)
        if resolved is not None:
            resolved_id = resolved
            phone = security.latest_customer_phone(station, resolved_id)
    if phone is None:
        security.record_audit(
            actor="station_manager",
            station_name=station,
            action="phone_reveal",
            result="not_found",
            customer_business_id=customer_id,
        )
        raise HTTPException(status_code=404, detail="没有找到该客户的手机号。")
    security.record_audit(
        actor="station_manager",
        station_name=station,
        action="phone_reveal",
        result="success",
        customer_business_id=resolved_id,
    )
    return JSONResponse(
        {"customer_id": _v2_mask(resolved_id), "phone": phone},
        headers={"Cache-Control": "no-store"},
    )


_ADMIN_PIN_RESET_PAGE = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>PIN 本机管理重置</title>
<style>
body { font-family: "Microsoft YaHei", sans-serif; max-width: 560px; margin: 48px auto; padding: 0 16px; color: #222; }
.warning { background: #fff4e5; border: 1px solid #e8a33d; border-radius: 8px; padding: 12px 16px; margin-bottom: 24px; }
label { display: block; margin: 16px 0 8px; font-weight: 600; }
input { width: 100%; padding: 8px; box-sizing: border-box; font-size: 14px; }
button { margin-top: 20px; padding: 10px 24px; font-size: 15px; background: #b3261e; color: #fff; border: 0; border-radius: 6px; cursor: pointer; }
#result { margin-top: 20px; white-space: pre-wrap; }
</style>
</head>
<body>
<h1>PIN 本机管理重置</h1>
<div class="warning">
<strong>风险提示：</strong>本页面由本机管理模式一次性打开。任何能物理接触本机的人都可能重置站长 PIN
并查看客户手机号。请确认当前操作者是站长本人，完成后立即关闭本页面。
</div>
<p>重置后原 PIN 立即失效、全部已签发的授权被撤销，需要重新设置 PIN。本操作会写入安全审计。</p>
<label for="station">请输入当前站点完整名称以确认身份：</label>
<input id="station" type="text" autocomplete="off" placeholder="当前站点名称">
<button id="submit" type="button">确认重置 PIN</button>
<div id="result"></div>
<script>
(function () {
  var token = decodeURIComponent((location.hash || "").replace(/^#/, ""));
  var result = document.getElementById("result");
  if (!token) {
    result.textContent = "缺少本机管理 token，请通过桌面启动器的管理模式重新打开本页面。";
    document.getElementById("submit").disabled = true;
    return;
  }
  document.getElementById("submit").addEventListener("click", function () {
    var station = document.getElementById("station").value.trim();
    if (!station) { result.textContent = "请先输入当前站点完整名称。"; return; }
    fetch("/api/security/pin/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json", "Authorization": "Bearer " + token },
      body: JSON.stringify({ station_name: station })
    }).then(function (response) {
      return response.json().then(function (body) { return { ok: response.ok, body: body }; });
    }).then(function (outcome) {
      result.textContent = outcome.ok
        ? "PIN 已重置，全部授权已撤销。请关闭本页面并重新设置 PIN。"
        : "重置失败：" + (outcome.body.detail || "未知错误");
    }).catch(function () { result.textContent = "重置请求失败，请检查本机服务状态。"; });
  });
})();
</script>
</body>
</html>
"""


@app.get("/admin/pin-reset", response_class=HTMLResponse)
def admin_pin_reset_page() -> str:
    """本机管理重置页；一次性 token 只经 URL 片段传递，不进入服务端日志。"""
    return _ADMIN_PIN_RESET_PAGE


if STATIC_DIR.exists():
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
