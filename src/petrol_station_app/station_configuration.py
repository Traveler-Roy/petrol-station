"""Pure station-configuration defaults and validation.

This module deliberately has no database dependency so the versioned migration
can use exactly the same normalisation rules as the settings service.
"""
from __future__ import annotations

import json
import re
from typing import Any


DEFAULT_STATION_NAME = "盈曦建北加油站"

DEFAULT_STATION_SETTINGS: dict[str, Any] = {
    "business_day_boundary": "08:00",
    "density": {"92#": 0.75, "95#": 0.75, "0#": 0.835},
    "gun_map": [
        *[{"gun_no": gun_no, "oil": "92#"} for gun_no in range(1, 13)],
        *[{"gun_no": gun_no, "oil": "95#"} for gun_no in range(13, 19)],
        {"gun_no": 19, "oil": "92#"},
        {"gun_no": 20, "oil": "92#"},
        {"gun_no": 21, "oil": "0#"},
        {"gun_no": 22, "oil": "0#"},
    ],
    "tank_map": [
        {"tank_no": 1, "oil": "0#"},
        {"tank_no": 2, "oil": "92#"},
        {"tank_no": 3, "oil": "0#"},
        {"tank_no": 4, "oil": "95#"},
    ],
    "payment_mapping": {
        "现金": "现金",
        "双屏机": "富友收款",
        "富友": "富友收款",
        "会员": "本站会员卡消费",
        "储值": "本站会员卡消费",
        "微信": "易宝收款",
        "支付宝": "易宝收款",
        "对公": "电汇",
        "电汇": "电汇",
        "滴滴": "滴滴",
        "团油": "团油",
        "抖音": "抖音",
        "交行": "交行",
        "北国": "北国",
        "返利": "充值返利",
    },
    "thresholds": {"tank_difference_liters": 100.0},
    "stations": [DEFAULT_STATION_NAME],
    "active_station": DEFAULT_STATION_NAME,
}

BUSINESS_SETTING_KEYS = (
    "business_day_boundary",
    "density",
    "gun_map",
    "tank_map",
    "payment_mapping",
    "thresholds",
)


def merged_station_settings(payload: dict[str, Any] | None = None) -> dict[str, Any]:
    result = json.loads(json.dumps(DEFAULT_STATION_SETTINGS, ensure_ascii=False))
    for key, value in (payload or {}).items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key].update(value)
        else:
            result[key] = value
    density = result.get("density")
    try:
        legacy_default = isinstance(density, dict) and density.get("0#") is not None and float(density["0#"]) == 0.84
    except (TypeError, ValueError):
        legacy_default = False
    if legacy_default:
        density["0#"] = 0.835
    return result


def validate_business_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Validate only values that influence import, analysis, or reporting."""
    if not isinstance(payload, dict):
        raise ValueError("站点配置必须是对象。")
    result = merged_station_settings(payload)
    boundary = str(result.get("business_day_boundary") or "").strip()
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", boundary):
        raise ValueError("业务日边界必须是 HH:MM 格式。")
    result["business_day_boundary"] = boundary

    density: dict[str, float] = {}
    for oil, value in dict(result.get("density") or {}).items():
        numeric = float(value)
        if numeric <= 0:
            raise ValueError("油品密度必须大于 0。")
        density[str(oil)] = numeric
    result["density"] = density

    guns: list[dict[str, Any]] = []
    seen_guns: set[int] = set()
    for item in list(result.get("gun_map") or []):
        gun_no = int(item["gun_no"])
        oil = str(item.get("oil") or "").strip()
        if gun_no <= 0 or not oil or gun_no in seen_guns:
            raise ValueError("油枪配置存在空油品、无效枪号或重复枪号。")
        seen_guns.add(gun_no)
        guns.append({"gun_no": gun_no, "oil": oil})
    result["gun_map"] = sorted(guns, key=lambda item: item["gun_no"])

    tanks: list[dict[str, Any]] = []
    seen_tanks: set[tuple[int, str]] = set()
    for item in list(result.get("tank_map") or []):
        tank_no = int(item["tank_no"])
        oil = str(item.get("oil") or "").strip()
        identity = (tank_no, oil)
        if tank_no <= 0 or not oil or identity in seen_tanks:
            raise ValueError("油罐配置存在空油品、无效罐号或重复油罐。")
        seen_tanks.add(identity)
        tanks.append({"tank_no": tank_no, "oil": oil})
    result["tank_map"] = sorted(tanks, key=lambda item: (item["tank_no"], item["oil"]))

    mapping = {
        str(key).strip(): str(value).strip()
        for key, value in dict(result.get("payment_mapping") or {}).items()
    }
    if any(not key or not value for key, value in mapping.items()):
        raise ValueError("支付方式映射不能包含空键或空值。")
    result["payment_mapping"] = mapping

    thresholds = {str(key): float(value) for key, value in dict(result.get("thresholds") or {}).items()}
    if any(value < 0 for value in thresholds.values()):
        raise ValueError("异常阈值不能小于 0。")
    result["thresholds"] = thresholds
    return {key: result[key] for key in BUSINESS_SETTING_KEYS}


def validate_station_settings(payload: dict[str, Any]) -> dict[str, Any]:
    """Legacy-compatible full response/request validation.

    `stations` and `active_station` are application state; callers that need
    only a business version should use :func:`validate_business_settings`.
    """
    result = merged_station_settings(payload)
    result.update(validate_business_settings(result))
    stations: list[str] = []
    for item in list(result.get("stations") or []):
        name = str(item).strip()
        if name and name not in stations:
            stations.append(name)
    if not stations:
        raise ValueError("站点列表至少需要一个站点。")
    result["stations"] = stations
    active_station = str(result.get("active_station") or "").strip()
    if active_station not in stations:
        raise ValueError("当前站点必须在站点列表中。")
    result["active_station"] = active_station
    return result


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


def business_setting_changes(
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
