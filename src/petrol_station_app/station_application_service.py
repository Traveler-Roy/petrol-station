"""Business workflows for station settings and station lifecycle management."""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from .business_day_workflow_service import BusinessDayWorkflowService
from .database import now_text
from .operation_log_repository import OperationLogRepository
from .station_configuration import BUSINESS_SETTING_KEYS, validate_station_settings
from .station_data_query_service import StationDataQueryService
from .station_settings_service import StationSettingsService


def _mapping_changes(
    field: str, before: dict[str, Any], after: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    for key in sorted(set(before) | set(after)):
        old_value = before.get(key)
        new_value = after.get(key)
        if old_value != new_value:
            changes[f"{field}.{key}"] = {"before": old_value, "after": new_value}
    return changes


def _business_setting_changes(
    before: dict[str, Any], after: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    changes: dict[str, dict[str, Any]] = {}
    if before["business_day_boundary"] != after["business_day_boundary"]:
        changes["business_day_boundary"] = {
            "before": before["business_day_boundary"],
            "after": after["business_day_boundary"],
        }

    for field in ("payment_mapping", "density", "thresholds"):
        changes.update(_mapping_changes(field, before[field], after[field]))

    before_guns = {str(item["gun_no"]): item["oil"] for item in before["gun_map"]}
    after_guns = {str(item["gun_no"]): item["oil"] for item in after["gun_map"]}
    changes.update(_mapping_changes("gun_map.gun_no", before_guns, after_guns))

    before_tanks = {
        f"tank_no={item['tank_no']},oil={item['oil']}": True for item in before["tank_map"]
    }
    after_tanks = {
        f"tank_no={item['tank_no']},oil={item['oil']}": True for item in after["tank_map"]
    }
    changes.update(_mapping_changes("tank_map", before_tanks, after_tanks))
    return changes


def _audit_detail(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class StationApplicationError(ValueError):
    def __init__(self, detail: str, status_code: int):
        super().__init__(detail)
        self.detail = detail
        self.status_code = status_code


class StationApplicationService:
    def settings(self) -> dict:
        return {"settings": StationSettingsService().get()}

    def save_settings(self, payload: dict[str, Any]) -> dict:
        service = StationSettingsService()
        try:
            before = service.get()
            requested = validate_station_settings(payload)
            active_before = str(before["active_station"])
            target = str(requested["active_station"])
            previous_business = {key: before[key] for key in BUSINESS_SETTING_KEYS}
            requested_business = {key: requested[key] for key in BUSINESS_SETTING_KEYS}
            pure_station_switch = target != active_before and requested_business == previous_business
            if target == active_before or pure_station_switch:
                target_before = previous_business
            else:
                try:
                    snapshot = service.configuration_snapshot_for_station(target)
                except ValueError:
                    snapshot = None
                if snapshot and (
                    snapshot["version_id"] is not None or target in before["stations"]
                ):
                    target_before = snapshot["settings"]
                else:
                    # A newly added station is initially seeded from the active
                    # station's settings by StationSettingsService.save().
                    target_before = {key: before[key] for key in BUSINESS_SETTING_KEYS}
            changes: dict[str, dict[str, Any]] = {}

            def write_audits(
                connection: sqlite3.Connection, settings: dict[str, Any]
            ) -> None:
                if not pure_station_switch:
                    changes.update(
                        _business_setting_changes(
                            target_before,
                            {key: settings[key] for key in BUSINESS_SETTING_KEYS},
                        )
                    )
                audit_repository = OperationLogRepository(connection)
                if changes:
                    categories = []
                    if "business_day_boundary" in changes:
                        categories.append("business_day_boundary")
                    if any(key.startswith("payment_mapping.") for key in changes):
                        categories.append("payment_mapping")
                    if any(
                        not key.startswith("payment_mapping.")
                        and key != "business_day_boundary"
                        for key in changes
                    ):
                        categories.append("other_business_settings")
                    audit_repository.add(
                        "station_settings_saved",
                        _audit_detail(
                            {
                                "schema": "station-settings-audit/v1",
                                "station": target,
                                "categories": categories,
                                "changes": changes,
                            }
                        ),
                        "info",
                        now_text(),
                    )

                if active_before != settings["active_station"]:
                    audit_repository.add(
                        "station_switched",
                        _audit_detail(
                            {
                                "schema": "station-switch-audit/v1",
                                "from_station": active_before,
                                "to_station": settings["active_station"],
                            }
                        ),
                        "info",
                        now_text(),
                    )

                stations_before = set(before["stations"])
                stations_after = set(settings["stations"])
                added = sorted(stations_after - stations_before)
                removed = sorted(stations_before - stations_after)
                if added or removed:
                    audit_repository.add(
                        "station_directory_changed",
                        _audit_detail(
                            {
                                "schema": "station-directory-audit/v1",
                                "added": added,
                                "removed": removed,
                            }
                        ),
                        "info",
                        now_text(),
                    )

            settings = service.save(payload, on_saved=write_audits)
        except ValueError as exc:
            raise StationApplicationError(str(exc), 422) from exc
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

        def write_audit(
            connection: sqlite3.Connection, _settings: dict[str, Any]
        ) -> None:
            OperationLogRepository(connection).add(
                "station_directory_changed",
                _audit_detail(
                    {
                        "schema": "station-directory-audit/v1",
                        "added": [],
                        "removed": [name],
                    }
                ),
                "info",
                now_text(),
            )

        settings = StationSettingsService().remove_station(name, on_removed=write_audit)
        return {"settings": settings}
