"""Business workflows for station settings and station lifecycle management."""

from __future__ import annotations

from typing import Any

from .business_day_workflow_service import BusinessDayWorkflowService
from .operation_log_repository import OperationLogService
from .station_data_query_service import StationDataQueryService
from .station_settings_service import StationSettingsService


class StationApplicationError(ValueError):
    def __init__(self, detail: str, status_code: int):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class StationApplicationService:
    def settings(self) -> dict:
        return {"settings": StationSettingsService().get()}

    def save_settings(self, payload: dict[str, Any]) -> dict:
        try:
            settings = StationSettingsService().save(payload)
        except ValueError as exc:
            raise StationApplicationError(str(exc), 422) from exc
        OperationLogService().add("station_settings_saved", "站点配置已保存")
        return {"settings": settings}

    def rebuild_order_business_days(self, confirm: bool) -> dict:
        if not confirm:
            raise StationApplicationError("请确认后再重新分析已导入订单。", 422)
        settings = StationSettingsService().get()
        try:
            return BusinessDayWorkflowService().rebuild_order_business_days(
                str(settings["active_station"]), str(settings["business_day_boundary"])
            )
        except ValueError as exc:
            raise StationApplicationError(str(exc), 409) from exc

    def stations(self) -> dict:
        return {"stations": StationDataQueryService().stations_with_counts()}

    def delete_station(self, name: str) -> dict:
        settings = StationSettingsService().get()
        if name not in settings["stations"]:
            raise StationApplicationError("站点不存在。", 404)
        if name == settings["active_station"]:
            raise StationApplicationError("当前站点不可删除，请先切换到其他站点。", 400)
        if len(settings["stations"]) <= 1:
            raise StationApplicationError("至少保留一个站点。", 400)
        if StationDataQueryService().has_data(name):
            raise StationApplicationError("该站点已有业务日数据，不能删除。", 409)
        settings["stations"] = [item for item in settings["stations"] if item != name]
        settings = StationSettingsService().save(settings)
        OperationLogService().add("station_settings_saved", "站点配置已保存")
        return {"settings": settings}
