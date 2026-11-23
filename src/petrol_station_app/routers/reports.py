"""HTTP adapters for report generation, archive delivery and history."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, StrictBool

from ..report_application_service import (
    ReportApplicationError,
    ReportApplicationService,
)
from .context import active_station

router = APIRouter()
_reports = ReportApplicationService()


class ReportRequest(BaseModel):
    upload_id: Optional[str] = None
    business_date: Optional[str] = None
    mode: str = "preview"
    shift_input: dict = {}
    expected_source_revision: Optional[int] = None
    accept_volume_difference: StrictBool = False


def _raise_report_error(exc: ReportApplicationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/api/reports/generate")
def generate_report_files(request: ReportRequest) -> dict:
    station = active_station(require_explicit=True) if request.business_date else None
    try:
        return _reports.generate(
            station,
            request.business_date,
            request.mode,
            request.shift_input,
            request.upload_id,
            request.expected_source_revision,
            accept_volume_difference=request.accept_volume_difference,
        )
    except ReportApplicationError as exc:
        _raise_report_error(exc)


@router.get("/api/reports/download/{upload_id}/{filename}")
def download_report(upload_id: str, filename: str) -> FileResponse:
    try:
        path = _reports.registered_file(active_station(), filename, upload_id=upload_id)
    except ReportApplicationError as exc:
        _raise_report_error(exc)
    return FileResponse(path, filename=filename)


@router.get("/api/reports/file/{batch_id}/{filename}")
def download_report_file(batch_id: str, filename: str) -> FileResponse:
    try:
        path = _reports.registered_file(active_station(), filename, batch_id=batch_id)
    except ReportApplicationError as exc:
        _raise_report_error(exc)
    return FileResponse(path, filename=filename)


@router.get("/api/reports/history")
def list_report_history() -> dict:
    return _reports.history(active_station())
