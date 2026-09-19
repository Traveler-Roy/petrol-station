"""System health, local maintenance, station-settings, and operation-log APIs."""
from __future__ import annotations

import os
import subprocess
import sys

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ..backup_service import BackupError, create_full_backup, validate_full_backup
from ..build_info import BUILD_ID
from ..business_day_workflow_service import BusinessDayWorkflowService
from ..database import ensure_runtime_dirs
from ..operation_log_repository import OperationLogService
from ..paths import runtime_dir
from ..station_data_query_service import StationDataQueryService
from ..station_settings_service import StationSettingsService

router = APIRouter()
logs_router = APIRouter()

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
    OperationLogService().add("full_backup_created", f"完整恢复点已创建并校验：{backup.name}")
    return {
        "created": True,
        "path": str(backup.resolve()),
        "file_count": validation["file_count"],
        "schema_version": validation["schema_version"],
    }


@router.get("/api/settings/station")
def get_station_settings() -> dict:
    return {"settings": StationSettingsService().get()}


@router.put("/api/settings/station")
def put_station_settings(request: StationSettingsRequest) -> dict:
    try:
        settings = StationSettingsService().save(request.settings)
        OperationLogService().add("station_settings_saved", "站点配置已保存")
        return {"settings": settings}
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/settings/rebuild-order-business-days")
def rebuild_order_business_days_endpoint(request: RebuildOrderBusinessDaysRequest) -> dict:
    if not request.confirm:
        raise HTTPException(status_code=422, detail="请确认后再重新分析已导入订单。")
    settings = StationSettingsService().get()
    try:
        return BusinessDayWorkflowService().rebuild_order_business_days(
            str(settings["active_station"]),
            str(settings["business_day_boundary"]),
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/settings/stations")
def list_stations() -> dict:
    return {"stations": StationDataQueryService().stations_with_counts()}


@router.delete("/api/settings/stations/{name}")
def delete_station(name: str) -> dict:
    settings = StationSettingsService().get()
    if name not in settings["stations"]:
        raise HTTPException(status_code=404, detail="站点不存在。")
    if name == settings["active_station"]:
        raise HTTPException(status_code=400, detail="当前站点不可删除，请先切换到其他站点。")
    if len(settings["stations"]) <= 1:
        raise HTTPException(status_code=400, detail="至少保留一个站点。")
    if StationDataQueryService().has_data(name):
        raise HTTPException(status_code=409, detail="该站点已有业务日数据，不能删除。")
    settings["stations"] = [item for item in settings["stations"] if item != name]
    settings = StationSettingsService().save(settings)
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    return {"settings": settings}


@logs_router.get("/api/logs")
def list_operation_logs() -> dict:
    ensure_runtime_dirs()
    return {"operations": OperationLogService().recent()}


# ---------------------------------------------------------------------------
# 经营分析：有订单的业务日直接纳入统计，本地模式返回原始客户信息。
