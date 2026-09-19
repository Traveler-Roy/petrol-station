"""System health, local maintenance, station-settings, and operation-log APIs."""

from __future__ import annotations

import os
import subprocess
import sys

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..backup_service import BackupError, create_full_backup, validate_full_backup
from ..build_info import BUILD_ID
from ..database import ensure_runtime_dirs
from ..operation_log_repository import OperationLogService
from ..paths import runtime_dir
from ..station_application_service import (
    StationApplicationError,
    StationApplicationService,
)

router = APIRouter()
logs_router = APIRouter()
_stations = StationApplicationService()


class StationSettingsRequest(BaseModel):
    settings: dict


class RebuildOrderBusinessDaysRequest(BaseModel):
    confirm: bool = False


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
    return _stations.settings()


@router.put("/api/settings/station")
def put_station_settings(request: StationSettingsRequest) -> dict:
    try:
        return _stations.save_settings(request.settings)
    except StationApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.post("/api/settings/rebuild-order-business-days")
def rebuild_order_business_days_endpoint(
    request: RebuildOrderBusinessDaysRequest,
) -> dict:
    try:
        return _stations.rebuild_order_business_days(request.confirm)
    except StationApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/api/settings/stations")
def list_stations() -> dict:
    return _stations.stations()


@router.delete("/api/settings/stations/{name}")
def delete_station(name: str) -> dict:
    try:
        return _stations.delete_station(name)
    except StationApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@logs_router.get("/api/logs")
def list_operation_logs() -> dict:
    ensure_runtime_dirs()
    return {"operations": OperationLogService().recent()}


# ---------------------------------------------------------------------------
# 经营分析：有订单的业务日直接纳入统计，本地模式返回原始客户信息。
