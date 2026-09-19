"""Order, shift-report, reference, and smart-import HTTP APIs."""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
from pathlib import Path
import re
import shutil
from typing import Any, Optional
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ..analytics import build_dashboard_summary
from ..analytics_query_service import AnalyticsQueryService
from ..business_days import AmbiguousBusinessDateError, split_order_workbook
from ..diagnostics import log_order_import_diagnostics
from ..database import ensure_runtime_dirs
from ..file_utils import order_upload_dir, rejected_upload_dir, safe_filename
from ..parser import exclude_invalid_order_rows, inspect_order_workbook, load_order_workbook, validate_order_workbook
from ..references import parse_customer_reference
from ..report_service import report_business_date
from ..shift_report_parser import load_shift_report, validate_shift_report
from ..smart_import import PreviewExpiredError, create_preview, load_preview, remove_preview, staged_path
from ..business_day_query_service import BusinessDayQueryService
from ..operation_log_repository import OperationLogService
from ..order_import_query_service import OrderImportQueryService
from ..order_import_workflow_service import OrderConflictError, OrderImportWorkflowService
from ..order_record_query_service import OrderRecordQueryService
from ..paths import uploads_dir
from ..reference_import_service import ReferenceImportService
from ..shift_report_import_service import ShiftReportImportService
from ..shift_report_query_service import ShiftReportQueryService
from ..station_settings_service import StationSettingsService
from ..upload_record_service import UploadRecordService
from .context import active_station, requested_station

router = APIRouter()
history_router = APIRouter()
_analytics_queries = AnalyticsQueryService()

class SmartImportSelection(BaseModel):
    file_id: str
    selected: bool = True
    reference_business_date: str | None = None
    order_business_date: str | None = None
    confirm_exclude_invalid_rows: bool = False


class SmartImportCommitRequest(BaseModel):
    preview_id: str
    selections: list[SmartImportSelection]
    confirm_date_mismatch: bool = False
    confirm_expected_date_mismatch: bool = False
    replace_order_conflicts: bool = False
    confirm_replacement_impact: bool = False
    replacement_reason: str = ""


UPLOAD_CHUNK_SIZE = 1024 * 1024


async def _spool_upload(file: UploadFile, suffix: str) -> tuple[Path, str, int]:
    """Persist an upload incrementally so request size does not become RAM size."""
    tmp_dir = uploads_dir() / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    target = tmp_dir / f"{uuid4().hex}{suffix}"
    digest = sha256()
    byte_count = 0
    try:
        with target.open("wb") as stream:
            while True:
                chunk = await file.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
                byte_count += len(chunk)
                stream.write(chunk)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target, digest.hexdigest(), byte_count


def _copy_spooled_upload(source: Path, target: Path) -> None:
    try:
        shutil.copy2(source, target)
    finally:
        source.unlink(missing_ok=True)


def _business_day_summary(business_date: str, station_name: str) -> dict | None:
    """Return the post-import summary without reaching into the business-day router."""
    workbook = OrderRecordQueryService().load_business_day_workbook(station_name, business_date)
    return asdict(build_dashboard_summary(workbook)) if workbook is not None else None

@router.post("/api/orders/validate")
async def validate_order_upload(file: UploadFile = File(...)) -> dict:
    ensure_runtime_dirs()
    suffix = Path(file.filename or "").suffix or ".xlsx"
    upload_id = uuid4().hex
    tmp_path, _file_hash, _byte_count = await _spool_upload(file, suffix)

    validation = validate_order_workbook(tmp_path)
    if not validation.ok:
        rejected_dir = rejected_upload_dir()
        rejected_dir.mkdir(parents=True, exist_ok=True)
        rejected_path = rejected_dir / f"{upload_id}_{safe_filename(file.filename, f'rejected{suffix}')}"
        _copy_spooled_upload(tmp_path, rejected_path)
        OperationLogService().add("order_upload_rejected", f"订单明细入口拒绝文件：{file.filename}", "warn")
        raise HTTPException(status_code=400, detail=validation.errors)

    workbook = load_order_workbook(tmp_path)
    business_date = report_business_date(workbook)
    archive_dir = order_upload_dir(business_date)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived_path = archive_dir / f"{upload_id}_{safe_filename(file.filename, f'order_details{suffix}')}"
    _copy_spooled_upload(tmp_path, archived_path)

    summary = build_dashboard_summary(workbook)
    summary_dict = asdict(summary)
    UploadRecordService().record(upload_id, file.filename, archived_path, business_date, asdict(validation), summary_dict)
    return {
        "upload_id": upload_id,
        "filename": file.filename,
        "validation": asdict(validation),
        "summary": summary_dict,
    }

@router.post("/api/orders/import")
async def import_order_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    replace_order_conflicts: bool = Form(False),
    confirm_replacement_impact: bool = Form(False),
    replacement_reason: str = Form(""),
) -> dict:
    ensure_runtime_dirs()
    if replace_order_conflicts and (not confirm_replacement_impact or not replacement_reason.strip()):
        raise HTTPException(status_code=422, detail="受控替换必须确认影响并填写替换原因。")
    station_name = (station or "").strip() or active_station(require_explicit=True)
    outcomes: list[dict] = []
    imported_days: set[str] = set()
    order_conflicts: list[dict[str, Any]] = []
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        tmp_path, file_hash, byte_count = await _spool_upload(file, suffix)
        incoming_dir = uploads_dir() / "incoming" / file_hash[:16]
        incoming_dir.mkdir(parents=True, exist_ok=True)
        stored_path = incoming_dir / safe_filename(file.filename, f"order_details{suffix}")
        _copy_spooled_upload(tmp_path, stored_path)
        validation, workbook = inspect_order_workbook(stored_path)
        if not validation.ok or workbook is None:
            rejected_dir = rejected_upload_dir()
            rejected_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(stored_path, rejected_dir / f"{uuid4().hex}_{safe_filename(file.filename, f'rejected{suffix}')}")
            outcomes.append({"filename": file.filename, "validation": asdict(validation), "imports": [], "status": "invalid"})
            continue
        boundary = StationSettingsService().get()["business_day_boundary"]
        try:
            split = split_order_workbook(workbook, boundary)
        except AmbiguousBusinessDateError:
            outcomes.append({
                "filename": file.filename, "validation": asdict(validation), "imports": [],
                "status": "needs_business_date",
                "message": "订单记录对应多个业务日且数量并列，请使用页面上的订单上传入口选择整张表归属的业务日。",
            })
            continue
        log_order_import_diagnostics(
            file_hash=file_hash,
            byte_count=byte_count,
            suffix=suffix,
            station_name=station_name,
            boundary=boundary,
            business_workbooks=split,
        )
        try:
            results = OrderImportWorkflowService().record(
                file.filename or stored_path.name, file_hash, stored_path, split, station_name,
                replace_conflicts=replace_order_conflicts,
                replacement_reason=replacement_reason,
            )
        except OrderConflictError as exc:
            order_conflicts.extend(exc.conflicts)
            outcomes.append({
                "filename": file.filename,
                "validation": asdict(validation),
                "imports": [],
                "status": "conflict",
                "message": str(exc),
                "conflicts": exc.conflicts,
                "impact": exc.impact,
            })
            continue
        imported_days.update(str(item["business_date"]) for item in results)
        outcomes.append({"filename": file.filename, "validation": asdict(validation), "imports": results, "status": "imported"})

    if not imported_days and order_conflicts:
        raise HTTPException(status_code=409, detail={
            "code": "order_conflict",
            "message": "订单号与已保存记录相同，但内容不同；本次未覆盖或忽略。",
            "conflicts": order_conflicts,
            "impact": next((item.get("impact") for item in outcomes if item.get("impact")), None),
        })
    if not imported_days and outcomes:
        raise HTTPException(status_code=400, detail=["没有可导入的订单明细，请检查文件格式。"])
    _analytics_queries.warm_v2(station_name)
    return {
        "files": outcomes,
        "business_days": [
            {**item, "summary": _business_day_summary(str(item["business_date"]), station_name)}
            for item in BusinessDayQueryService().days_with_orders(station_name, 120)
            if str(item["business_date"]) in imported_days
        ],
    }
@router.post("/api/shift-reports/import")
async def import_shift_report_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    business_date: Optional[str] = Form(None),
) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or active_station(require_explicit=True)
    override_date = (business_date or "").strip() or None
    outcomes: list[dict] = []
    imported_days: set[str] = set()
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        tmp_path, file_hash, _byte_count = await _spool_upload(file, suffix)
        incoming_dir = uploads_dir() / "shift_reports" / file_hash[:16]
        incoming_dir.mkdir(parents=True, exist_ok=True)
        stored_path = incoming_dir / safe_filename(file.filename, f"shift_report{suffix}")
        _copy_spooled_upload(tmp_path, stored_path)
        validation = validate_shift_report(stored_path)
        if not validation.ok:
            rejected_dir = rejected_upload_dir()
            rejected_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(stored_path, rejected_dir / f"{uuid4().hex}_{safe_filename(file.filename, f'rejected{suffix}')}")
            outcomes.append({"filename": file.filename, "validation": asdict(validation), "import": None, "status": "invalid"})
            continue
        report = load_shift_report(stored_path)
        try:
            result = ShiftReportImportService().record(
                file.filename or stored_path.name,
                file_hash,
                stored_path,
                report,
                business_date=override_date,
                station_name=station_name,
            )
        except ValueError as exc:
            outcomes.append({
                "filename": file.filename, "validation": asdict(validation), "import": None,
                "status": "failed", "message": str(exc),
            })
            continue
        imported_days.add(str(result["business_date"]))
        outcomes.append({"filename": file.filename, "validation": asdict(validation), "import": result, "status": "imported"})

    if not imported_days and outcomes:
        raise HTTPException(status_code=400, detail=["没有可导入的综合班报表，请检查文件格式。"])
    return {"files": outcomes, "business_days": sorted(imported_days)}


@router.post("/api/references/import")
async def import_customer_references(
    business_date: str = Form(...),
    files: list[UploadFile] = File(...),
) -> dict:
    ensure_runtime_dirs()
    imported: list[dict] = []
    outcomes: list[dict] = []
    for file in files:
        suffix = Path(file.filename or "").suffix or ".xlsx"
        tmp_path, file_hash, _byte_count = await _spool_upload(file, suffix)
        target_dir = uploads_dir() / "references" / business_date / file_hash[:16]
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / safe_filename(file.filename, f"reference{suffix}")
        _copy_spooled_upload(tmp_path, target)
        try:
            reference = parse_customer_reference(target)
        except Exception as exc:
            outcomes.append({
                "filename": file.filename, "status": "failed",
                "message": f"无法导入客户历史表 {file.filename}：{str(exc).splitlines()[0][:300]}",
            })
            continue
        ReferenceImportService().record(business_date, file.filename or target.name, file_hash, target, reference, active_station(require_explicit=True))
        result = {"filename": file.filename, "report_type": reference["report_type"], "read_only": True}
        imported.append(result)
        outcomes.append({**result, "status": "imported"})
    if not imported and outcomes:
        raise HTTPException(status_code=400, detail={"message": "没有可导入的客户历史表。", "files": outcomes})
    return {"business_date": business_date, "references": imported, "files": outcomes}


def _smart_import_public_item(item: dict) -> dict:
    """Manifest already contains no workbook rows; do not expose local paths either."""
    return {
        key: item.get(key)
        for key in (
            "id", "filename", "kind", "original_kind", "status", "messages", "business_dates", "business_date_counts",
            "reassigned_order_count", "report_type", "file_hash", "byte_count", "suffix",
            "expected_business_date", "business_date_mismatch",
            "invalid_rows", "requires_row_exclusion",
        )
    }


@router.post("/api/smart-import/preview")
async def smart_import_preview(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    expected_business_date: Optional[str] = Form(None),
) -> dict:
    ensure_runtime_dirs()
    station_name = (station or "").strip() or active_station(require_explicit=True)
    expected_date = (expected_business_date or "").strip() or None
    if expected_date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", expected_date):
        raise HTTPException(status_code=422, detail="当前业务日格式无效。")
    boundary = str(StationSettingsService().get()["business_day_boundary"])
    incoming: list[tuple[str, Path]] = []
    hashes: set[str] = set()
    try:
        for file in files:
            suffix = Path(file.filename or "").suffix or ".xlsx"
            tmp_path, file_hash, _byte_count = await _spool_upload(file, suffix)
            incoming.append((file.filename or "upload.xlsx", tmp_path))
            hashes.add(file_hash)
        manifest = create_preview(
            incoming,
            station_name,
            boundary,
            OrderImportQueryService().existing_hashes(hashes, station_name),
            expected_business_date=expected_date,
        )
    finally:
        for _, tmp_path in incoming:
            tmp_path.unlink(missing_ok=True)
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


@router.post("/api/smart-import/commit")
def smart_import_commit(request: SmartImportCommitRequest) -> dict:
    ensure_runtime_dirs()
    try:
        root, manifest = load_preview(request.preview_id)
    except PreviewExpiredError as exc:
        raise HTTPException(status_code=410, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    station_name, boundary = str(manifest["station"]), str(manifest["boundary"])
    if request.replace_order_conflicts and (
        not request.confirm_replacement_impact or not request.replacement_reason.strip()
    ):
        raise HTTPException(status_code=422, detail="受控替换必须确认影响并填写替换原因。")
    selected_station = requested_station()
    if selected_station and selected_station != station_name:
        raise HTTPException(
            status_code=409,
            detail="当前请求的站点与预览批次不一致，请返回对应站点重新预览后再提交。",
        )
    choice = {item.file_id: item for item in request.selections}
    selected = [item for item in manifest["files"] if choice.get(item["id"], SmartImportSelection(file_id=item["id"], selected=False)).selected]
    resolved_order_dates: dict[str, str] = {}
    order_date_errors: dict[str, str] = {}
    for item in selected:
        if item["kind"] != "order":
            continue
        selected_item = choice[item["id"]]
        if item["status"] in ("ready", "needs_row_exclusion"):
            resolved_order_dates[item["id"]] = str(item["business_dates"][0])
        elif item["status"] == "needs_business_date":
            date = (selected_item.order_business_date or "").strip()
            if date not in item.get("business_dates", []):
                order_date_errors[item["id"]] = "请选择列表中的业务日，整张订单表只会归入该日期。"
            else:
                resolved_order_dates[item["id"]] = date
    if order_date_errors:
        raise HTTPException(status_code=422, detail=next(iter(order_date_errors.values())))
    unconfirmed_exclusions = [
        item for item in selected
        if item.get("requires_row_exclusion")
        and not choice[item["id"]].confirm_exclude_invalid_rows
    ]
    if unconfirmed_exclusions:
        raise HTTPException(status_code=422, detail="请先确认排除已列出的异常订单行。")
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
            elif date not in expected_dates and OrderRecordQueryService().load_business_day_workbook(station_name, date) is None:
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
                if item.get("requires_row_exclusion"):
                    validation, parsed_workbook = inspect_order_workbook(target)
                    if parsed_workbook is None or not validation.row_errors:
                        raise ValueError("异常行清单与当前文件不一致，请重新预览。")
                    if validation.row_errors != item.get("invalid_rows"):
                        raise ValueError("异常行清单已变化，请重新预览后确认。")
                    workbook = exclude_invalid_order_rows(parsed_workbook, validation.row_errors)
                else:
                    workbook = load_order_workbook(target)
                split = split_order_workbook(workbook, boundary, business_date_override=resolved_date)
                log_order_import_diagnostics(
                    file_hash=item["file_hash"], byte_count=item["byte_count"], suffix=item["suffix"],
                    station_name=station_name, boundary=boundary, business_workbooks=split,
                )
                result = OrderImportWorkflowService().record(
                    item["filename"], item["file_hash"], target, split, station_name,
                    replace_conflicts=request.replace_order_conflicts,
                    replacement_reason=request.replacement_reason,
                    excluded_rows=item.get("invalid_rows") if item.get("requires_row_exclusion") else None,
                )
                dates = {str(entry["business_date"]) for entry in result}
                successful_order_dates.update(dates)
                imported_dates.update(dates)
                files.append({**_smart_import_public_item(item), "status": "imported", "business_dates": [resolved_date], "imports": result})
            elif item["kind"] == "shift_report" and item["status"] == "ready":
                date = str(item["business_dates"][0])
                target = _copy_smart_import_source(source, "shift_report", date, item["file_hash"], item["filename"])
                report = load_shift_report(target)
                result = ShiftReportImportService().record(item["filename"], item["file_hash"], target, report, None, station_name=station_name)
                successful_shift_dates.add(str(result["business_date"]))
                imported_dates.add(str(result["business_date"]))
                files.append({**_smart_import_public_item(item), "status": "imported", "import": result})
            elif item["kind"] == "reference":
                date = (selected_item.reference_business_date or "").strip()
                target = _copy_smart_import_source(source, "reference", date, item["file_hash"], item["filename"])
                ReferenceImportService().record(date, item["filename"], item["file_hash"], target, parse_customer_reference(target), station_name)
                imported_dates.add(date)
                files.append({**_smart_import_public_item(item), "status": "imported", "business_dates": [date], "read_only": True})
            else:
                files.append({**_smart_import_public_item(item), "status": "skipped"})
        except HTTPException:
            raise
        except OrderConflictError as exc:
            files.append({
                **_smart_import_public_item(item),
                "status": "conflict",
                "messages": [str(exc)],
                "conflicts": exc.conflicts,
                "impact": exc.impact,
            })
        except Exception as exc:
            files.append({**_smart_import_public_item(item), "status": "skipped", "messages": [f"导入失败：{str(exc).splitlines()[0][:300]}"]})
    waiting = sorted(day for day in successful_shift_dates if day not in successful_order_dates and OrderRecordQueryService().load_business_day_workbook(station_name, day) is None)
    imported_count = sum(1 for item in files if item["status"] == "imported")
    if imported_count:
        _analytics_queries.warm_v2(station_name)
    has_order_conflict = any(item["status"] == "conflict" for item in files)
    try:
        if not has_order_conflict:
            remove_preview(request.preview_id)
    except PermissionError as exc:
        # The records above are already durable.  A transient Windows file
        # lock during temporary-preview cleanup must not turn that success
        # into an HTTP 500 response.
        OperationLogService().add(
            "smart_import_preview_cleanup_deferred",
            f"导入已完成，临时预览文件稍后清理：{exc}",
            "warn",
        )
    return {
        "files": files, "imported_count": imported_count, "skipped_count": len(files) - imported_count,
        "order_business_dates": sorted(successful_order_dates), "business_dates": sorted(imported_dates),
        "waiting_for_order": bool(waiting), "waiting_for_order_dates": waiting,
        "replacement_required": has_order_conflict,
    }


@router.delete("/api/smart-import/previews/{preview_id}")
def cancel_smart_import_preview(preview_id: str) -> dict:
    """Cancel is idempotent: a stale browser may cancel an already-cleaned preview."""
    try:
        remove_preview(preview_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"preview_id": preview_id, "cancelled": True}


@history_router.get("/api/imports")
def list_imports() -> dict:
    station = active_station()
    batches = OrderImportQueryService().list_batches(station)
    for batch in batches:
        batch["kind"] = "order"
    shift_batches = [
        {
            **item,
            "kind": "shift_report",
            "business_dates": [item["business_date"]],
        }
        for item in ShiftReportQueryService().list_imports(station)
    ]
    merged = sorted([*batches, *shift_batches], key=lambda item: str(item["created_at"]), reverse=True)
    all_dates = sorted({day for batch in merged for day in batch["business_dates"]})
    flags = BusinessDayQueryService().data_flags(station, all_dates)
    for batch in merged:
        batch["day_flags"] = {day: flags[day] for day in batch["business_dates"]}
    return {"batches": merged}


@history_router.delete("/api/imports/{batch_id}")
def delete_import(batch_id: str) -> dict:
    station = active_station(require_explicit=True)
    if batch_id.startswith("shiftreport_"):
        result = ShiftReportImportService().delete(batch_id, station)
        if result is None:
            raise HTTPException(status_code=404, detail="导入批次不存在。")
        flags = BusinessDayQueryService().data_flags(station, [result["business_date"]])
        return {
            **result,
            "kind": "shift_report",
            "business_dates": [
                {"business_date": result["business_date"], **flags.get(result["business_date"], {"has_shift": False, "has_reports": False})}
            ],
        }
    result = OrderImportWorkflowService().delete(batch_id, station)
    if result is None:
        raise HTTPException(status_code=404, detail="导入批次不存在。")
    _analytics_queries.warm_v2(station)
    flags = BusinessDayQueryService().data_flags(station, [item["business_date"] for item in result["business_dates"]])
    return {
        **result,
        "business_dates": [
            {**item, **flags.get(item["business_date"], {"has_shift": False, "has_reports": False})}
            for item in result["business_dates"]
        ],
    }
