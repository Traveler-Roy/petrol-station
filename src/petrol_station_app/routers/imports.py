"""HTTP adapters for streamed import uploads and import-history operations."""

from __future__ import annotations

from hashlib import sha256
from pathlib import Path
from typing import Optional
from uuid import uuid4

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, Field, conint
from starlette.concurrency import run_in_threadpool

from ..order_import_application_service import (
    ImportApplicationError,
    OrderImportApplicationService,
    StagedUpload,
)
from ..paths import uploads_dir
from ..file_utils import strict_business_date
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


@router.post('/api/business-days/{business_date}/sales-reference/preview')
async def preview_customer_quick(business_date: str, file: UploadFile = File(...)) -> dict:
    """Read a chosen customer report; adopting/saving stays in the sales editor."""
    from ..sales_quick_reference import read_customer_quick
    from ..station_settings_service import StationSettingsService
    station = active_station(require_explicit=True)
    try:
        day = strict_business_date(business_date)
        content = await file.read(10 * 1024 * 1024 + 1)
        settings = await run_in_threadpool(StationSettingsService().configuration_snapshot_for_station, station, day + ' 12:00:00')
        return await run_in_threadpool(read_customer_quick, content, file.filename or '', day, settings['settings'].get('density', {}))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    finally:
        await file.close()


def _import_station(station: Optional[str] = None) -> str:
    explicit = requested_station()
    supplied = (station or "").strip()
    if supplied and explicit and supplied != explicit:
        raise HTTPException(status_code=409, detail="请求头与导入表单的站点不一致。")
    if supplied and not explicit:
        from .context import station_candidates
        stations, _ = station_candidates()
        if supplied not in stations:
            raise HTTPException(status_code=409, detail="导入站点不存在或已停用，请刷新页面。")
        return supplied
    return active_station(require_explicit=True)


class SmartImportSelection(BaseModel):
    file_id: str
    selected: bool = True
    reference_business_date: str | None = None
    order_business_date: str | None = None
    confirm_exclude_invalid_rows: bool = False
    expected_replacement_revision: str | None = Field(None,min_length=64,max_length=64)
    replacement_reason: str = Field('',max_length=500)


class DeleteImportRequest(BaseModel):
    expected_revision: str = Field(..., min_length=64, max_length=64)
    reason: str = Field('', max_length=500)


class SmartImportSupplement(BaseModel):
    business_date: str
    category: str
    data: dict
    reason: str = ""
    expected_revision: Optional[conint(strict=True, ge=0)] = None


class SmartImportFinancialFact(BaseModel):
    business_date: str
    data: dict
    reason: str
    expected_revision: conint(strict=True, ge=0)


class SmartImportShiftConfirmation(BaseModel):
    business_date: str
    confirmed_by: str = ''
    reason: str
    expected_revision: conint(strict=True, ge=0)


class SmartImportCommitRequest(BaseModel):
    preview_id: str
    selections: list[SmartImportSelection]
    manual_supplements: list[SmartImportSupplement] = Field(default_factory=list)
    financial_facts: list[SmartImportFinancialFact] = Field(default_factory=list)
    shift_confirmations: list[SmartImportShiftConfirmation] = Field(default_factory=list)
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
                await run_in_threadpool(stream.write, chunk)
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
        station_name = active_station()
        upload = await _staged_upload(file)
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
    expected_replacement_revision: str | None = Form(None),
) -> dict:
    try:
        _imports.validate_order_import_request(
            replace_conflicts=replace_order_conflicts,
            confirm_replacement_impact=confirm_replacement_impact,
            replacement_reason=replacement_reason,
        )
        station_name = _import_station(station)
        uploads = await _stage_upload_batch(files)
        return await run_in_threadpool(
            _imports.import_orders,
            station_name,
            uploads,
            replace_conflicts=replace_order_conflicts,
            confirm_replacement_impact=confirm_replacement_impact,
            replacement_reason=replacement_reason,
            expected_replacement_revision=expected_replacement_revision,
        )
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/shift-reports/import")
async def import_shift_report_files(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    business_date: Optional[str] = Form(None),
    expected_replacement_revision: str | None = Form(None),
    replacement_reason: str = Form(''),
) -> dict:
    try:
        station_name = _import_station(station)
        uploads = await _stage_upload_batch(files)
        return await run_in_threadpool(
            _imports.import_shift_reports, station_name, uploads, (business_date or "").strip() or None,
            expected_replacement_revision=expected_replacement_revision,replacement_reason=replacement_reason,
        )
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/references/import")
async def import_customer_references(
    business_date: str = Form(...), files: list[UploadFile] = File(...)
) -> dict:
    try:
        station_name = active_station(require_explicit=True)
        try:
            business_date = strict_business_date(business_date)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        uploads = await _stage_upload_batch(files)
        return await run_in_threadpool(_imports.import_references, station_name, business_date, uploads)
    except ImportApplicationError as exc:
        _raise_import_error(exc)


@router.post("/api/smart-import/preview")
async def smart_import_preview(
    files: list[UploadFile] = File(...),
    station: Optional[str] = Form(None),
    expected_business_date: Optional[str] = Form(None),
) -> dict:
    try:
        expected_date = _smart_imports.validate_preview_request(expected_business_date)
        station_name = _import_station(station)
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
        "selections": [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in request.selections],
        "confirm_date_mismatch": request.confirm_date_mismatch,
        "confirm_expected_date_mismatch": request.confirm_expected_date_mismatch,
        "replace_order_conflicts": request.replace_order_conflicts,
        "confirm_replacement_impact": request.confirm_replacement_impact,
        "replacement_reason": request.replacement_reason,
        "manual_supplements": [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in request.manual_supplements],
        "financial_facts": [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in request.financial_facts],
        "shift_confirmations": [item.model_dump() if hasattr(item, "model_dump") else item.dict() for item in request.shift_confirmations],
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
def delete_import(batch_id: str, request: DeleteImportRequest) -> dict:
    try:
        return _imports.delete_batch(active_station(require_explicit=True), batch_id,
                                     expected_revision=request.expected_revision, reason=request.reason)
    except ImportApplicationError as exc:
        _raise_import_error(exc)
