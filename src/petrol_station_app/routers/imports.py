"""HTTP adapters for streamed import uploads and import-history operations."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from starlette.concurrency import run_in_threadpool

from ..order_import_application_service import (
    ImportApplicationError,
    OrderImportApplicationService,
    StagedUpload,
)
from ..paths import uploads_dir
from ..smart_import_workflow_service import (
    SmartImportUpload,
    SmartImportWorkflowError,
    SmartImportWorkflowService,
)
from .context import active_station, requested_station

router = APIRouter()
history_router = APIRouter()
_imports = OrderImportApplicationService()
_smart_imports = SmartImportWorkflowService()
UPLOAD_CHUNK_SIZE = 1024 * 1024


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


async def _spool_upload(file: UploadFile, suffix: str) -> tuple[Path, str, int]:
    """HTTP/infrastructure adapter: stream request bytes to a temporary file."""
    tmp_dir = uploads_dir() / "tmp"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    target = tmp_dir / f"{uuid4().hex}{suffix}"
    digest = sha256()
    byte_count = 0
    completed = False
    try:
        with target.open("wb") as stream:
            while True:
                chunk = await file.read(UPLOAD_CHUNK_SIZE)
                if not chunk:
                    break
                digest.update(chunk)
                byte_count += len(chunk)
                stream.write(chunk)
        completed = True
        return target, digest.hexdigest(), byte_count
    finally:
        if not completed:
            target.unlink(missing_ok=True)


async def _staged_upload(file: UploadFile) -> StagedUpload:
    suffix = Path(file.filename or "").suffix or ".xlsx"
    path, file_hash, byte_count = await _spool_upload(file, suffix)
    return StagedUpload(file.filename, path, file_hash, byte_count)


def _discard_staged_uploads(uploads: list[StagedUpload]) -> None:
    """Remove request-owned temporary files that were not handed to a service."""
    for upload in uploads:
        upload.path.unlink(missing_ok=True)


async def _stage_upload_batch(files: list[UploadFile]) -> list[StagedUpload]:
    """Stage a complete request or remove every temporary file on failure."""
    uploads: list[StagedUpload] = []
    completed = False
    try:
        for file in files:
            uploads.append(await _staged_upload(file))
        completed = True
        return uploads
    finally:
        if not completed:
            _discard_staged_uploads(uploads)


def _raise_import_error(exc: ImportApplicationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


def _raise_smart_import_error(exc: SmartImportWorkflowError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/api/orders/validate")
async def validate_order_upload(file: UploadFile = File(...)) -> dict:
    try:
        upload = await _staged_upload(file)
        station_name = active_station()
        return await run_in_threadpool(_imports.validate_order, upload, station_name)
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/orders/import")
async def import_order_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    replace_order_conflicts: bool = Form(False),
    confirm_replacement_impact: bool = Form(False),
    replacement_reason: str = Form(""),
) -> dict:
    try:
        station_name = (station or "").strip() or active_station(require_explicit=True)
        _imports.validate_order_import_request(
            replace_conflicts=replace_order_conflicts,
            confirm_replacement_impact=confirm_replacement_impact,
            replacement_reason=replacement_reason,
        )
        uploads = await _stage_upload_batch(files)
        return await run_in_threadpool(
            _imports.import_orders,
            station_name,
            uploads,
            replace_conflicts=replace_order_conflicts,
            confirm_replacement_impact=confirm_replacement_impact,
            replacement_reason=replacement_reason,
        )
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/shift-reports/import")
async def import_shift_report_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    business_date: Optional[str] = Form(None),
) -> dict:
    try:
        station_name = (station or "").strip() or active_station(require_explicit=True)
        uploads = await _stage_upload_batch(files)
        return _imports.import_shift_reports(
            station_name, uploads, (business_date or "").strip() or None
        )
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/references/import")
async def import_customer_references(
    business_date: str = Form(...), files: list[UploadFile] = File(...)
) -> dict:
    try:
        station_name = active_station(require_explicit=True)
        uploads = await _stage_upload_batch(files)
        return _imports.import_references(station_name, business_date, uploads)
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/smart-import/preview")
async def smart_import_preview(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    expected_business_date: Optional[str] = Form(None),
) -> dict:
    try:
        station_name = (station or "").strip() or active_station(require_explicit=True)
        expected_date = _smart_imports.validate_preview_request(expected_business_date)
        uploads = await _stage_upload_batch(files)
        smart_uploads = [
            SmartImportUpload(
                item.filename or "upload.xlsx",
                item.path,
                item.file_hash,
                item.byte_count,
            )
            for item in uploads
        ]
        return await run_in_threadpool(
            _smart_imports.preview, station_name, expected_date, smart_uploads
        )
    except SmartImportWorkflowError as exc:
        _raise_smart_import_error(exc)


@router.post("/api/smart-import/commit")
def smart_import_commit(request: SmartImportCommitRequest) -> dict:
    payload = {
        "preview_id": request.preview_id,
        "selections": [item.dict() for item in request.selections],
        "confirm_date_mismatch": request.confirm_date_mismatch,
        "confirm_expected_date_mismatch": request.confirm_expected_date_mismatch,
        "replace_order_conflicts": request.replace_order_conflicts,
        "confirm_replacement_impact": request.confirm_replacement_impact,
        "replacement_reason": request.replacement_reason,
    }
    try:
        return _smart_imports.commit(payload, requested_station())
    except SmartImportWorkflowError as exc:
        _raise_smart_import_error(exc)


@router.delete("/api/smart-import/previews/{preview_id}")
def cancel_smart_import_preview(preview_id: str) -> dict:
    try:
        return _smart_imports.cancel(preview_id)
    except SmartImportWorkflowError as exc:
        _raise_smart_import_error(exc)


@history_router.get("/api/imports")
def list_imports() -> dict:
    return _imports.history(active_station())


@history_router.delete("/api/imports/{batch_id}")
def delete_import(batch_id: str) -> dict:
    try:
        return _imports.delete_batch(active_station(require_explicit=True), batch_id)
    except ImportApplicationError as exc:
        _raise_import_error(exc)
