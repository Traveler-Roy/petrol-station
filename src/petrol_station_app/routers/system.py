"""System health, local maintenance, station-settings, and operation-log APIs."""

from __future__ import annotations

import os
import subprocess
import sys

from fastapi import APIRouter, Header, HTTPException
from typing import Optional
from pydantic import BaseModel, Field, StrictBool, StrictInt
from ..history_protection_service import HistoryProtectionService
from ..revision_service import RevisionConflictError

from ..backup_service import BackupError, create_full_backup, validate_full_backup
from ..build_info import BUILD_ID
from ..release_version import RELEASE_VERSION
from ..database import ensure_runtime_dirs
from ..operation_log_repository import OperationLogService
from ..paths import runtime_dir, data_instance_id
from .context import active_station, requested_station
from ..station_settings_service import ConfigurationConflict
from ..station_application_service import (
    StationApplicationError,
    StationApplicationService,
)

router = APIRouter()
logs_router = APIRouter()
_stations = StationApplicationService()


class HistoryProtectionRequest(BaseModel):
    enabled: StrictBool
    expected_revision: StrictInt = Field(..., ge=0)
    reason: str = Field(..., min_length=1, max_length=500)
    confirmed: StrictBool = False


@router.get('/api/system/history-protection')
def get_history_protection() -> dict:
    return HistoryProtectionService().get()


@router.put('/api/system/history-protection')
def put_history_protection(request: HistoryProtectionRequest) -> dict:
    try:
        return HistoryProtectionService().change(request.enabled, request.expected_revision,
                                                  request.reason, request.confirmed)
    except RevisionConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BackupError as exc:
        OperationLogService().add('history_protection_backup_failed', str(exc), 'error')
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class StationSettingsRequest(BaseModel):
    settings: dict


class StationNameRequest(BaseModel):
    name: str


def configuration_revision(value: Optional[str]) -> int:
    if value is None:
        raise HTTPException(status_code=428, detail="配置写入缺少版本号，请刷新页面后重试。")
    candidate = value.strip().strip('"')
    if not candidate.isdecimal():
        raise HTTPException(status_code=422, detail="配置版本号无效。")
    return int(candidate)


def change_configuration(action: str, name: str, revision: Optional[str], payload: Optional[dict] = None) -> dict:
    expected = configuration_revision(revision)
    try:
        return _stations.mutate_configuration(action, name, expected, payload, requested_station())
    except ConfigurationConflict as exc:
        raise HTTPException(status_code=409, detail={"code": "configuration_conflict", "message": str(exc), "revision": exc.revision}) from exc
    except StationApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class RebuildOrderBusinessDaysRequest(BaseModel):
    confirm: bool = False
    expected_revision: str = Field(..., min_length=64, max_length=64)
    reason: str = Field(..., min_length=1, max_length=500)


class ConfirmShiftReportRequest(BaseModel):
    confirmed_by: str = ""


@router.get("/api/health")
def health() -> dict:
    ensure_runtime_dirs()
    return {
        "status": "local-running",
        "mode": "windows-local",
        "service": "petrol-station-app",
        "build_id": BUILD_ID,
        "version": RELEASE_VERSION['version'],
        "version_channel": RELEASE_VERSION['channel'],
        "data_instance_id": data_instance_id(),
    }


@router.post("/api/system/open-data-dir")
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
    OperationLogService().add("open_data_dir", str(target))
    return {"path": str(target)}


@router.post("/api/system/create-full-backup")
def create_full_backup_endpoint() -> dict:
    try:
        backup = create_full_backup()
        validation = validate_full_backup(backup)
    except BackupError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    OperationLogService().add(
        "full_backup_created", f"完整恢复点已创建并校验：{backup.name}"
    )
    return {
        "created": True,
        "path": str(backup.resolve()),
        "file_count": validation["file_count"],
        "schema_version": validation["schema_version"],
    }


@router.get("/api/settings/station")
def get_station_settings() -> dict:
    return _stations.settings(active_station())


@router.put("/api/settings/station")
def put_station_settings(request: StationSettingsRequest, if_match: Optional[str] = Header(None)) -> dict:
    return change_configuration("save", active_station(require_explicit=True), if_match, request.settings)


@router.post("/api/settings/stations")
def add_station(request: StationNameRequest, if_match: Optional[str] = Header(None)) -> dict:
    return change_configuration("add", request.name, if_match)


@router.put("/api/settings/active-station")
def activate_station(request: StationNameRequest, if_match: Optional[str] = Header(None)) -> dict:
    return change_configuration("activate", request.name, if_match)


@router.post("/api/settings/rebuild-order-business-days")
def rebuild_order_business_days_endpoint(
    request: RebuildOrderBusinessDaysRequest,
) -> dict:
    try:
        return _stations.rebuild_order_business_days(request.confirm, active_station(require_explicit=True),
            expected_revision=request.expected_revision, reason=request.reason)
    except StationApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get('/api/settings/order-business-days-source')
def order_business_days_source_endpoint() -> dict:
    return _stations.order_business_days_source(active_station(require_explicit=True))


@router.get("/api/settings/stations")
def list_stations() -> dict:
    snapshot = _stations.settings(active_station())
    return {**_stations.stations(), "revision": snapshot["revision"]}


@router.delete("/api/settings/stations/{name}")
def delete_station(name: str, if_match: Optional[str] = Header(None)) -> dict:
    return change_configuration("delete", name, if_match)


@logs_router.get("/api/logs")
def list_operation_logs() -> dict:
    ensure_runtime_dirs()
    return {"operations": OperationLogService().recent()}


# ---------------------------------------------------------------------------
# 经营分析：有订单的业务日直接纳入统计，本地模式返回原始客户信息。
