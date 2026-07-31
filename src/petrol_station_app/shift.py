from __future__ import annotations

from typing import Any


GUN_OIL_MAP = {
    **{gun: "92#" for gun in range(1, 13)},
    **{gun: "95#" for gun in range(13, 19)},
    19: "92#",
    20: "92#",
    21: "0#",
    22: "0#",
}


def _num(value: Any) -> float:
    try:
        if value in ("", None):
            return 0.0
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _round(value: float) -> float:
    return round(float(value), 2)


def default_shift_input(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    config = settings or {}
    gun_defaults = config.get("gun_map") or [
        {"gun_no": gun_no, "oil": oil}
        for gun_no, oil in sorted(GUN_OIL_MAP.items())
    ]
    tank_defaults = config.get("tank_map") or [
        {"tank_no": 1, "oil": "柴油"},
        {"tank_no": 1, "oil": "92#"},
        {"tank_no": 2, "oil": "92#"},
        {"tank_no": 3, "oil": "92#"},
        {"tank_no": 4, "oil": "95#"},
    ]
    return {
        "station_name": "盈曦建北加油站",
        "shift_date": "",
        "shift_start": "08:00",
        "shift_end": "次日 08:00",
        "cash_actual": None,
        "handover_leader": "",
        "takeover_leader": "",
        "cashier": "",
        "bookkeeper": "",
        "density": config.get("density") or {"92#": 0.75, "95#": 0.75, "0#": 0.835},
        "payment_mapping": config.get("payment_mapping") or {},
        "tank_difference_threshold": (config.get("thresholds") or {}).get("tank_difference_liters", 100),
        "gun_rows": [
            {"oil": row["oil"], "gun_no": row["gun_no"], "start_meter": None, "end_meter": None, "returned_liters": None}
            for row in sorted(gun_defaults, key=lambda item: int(item["gun_no"]))
        ],
        "price_detail_rows": [],
        "tank_rows": [
            {
                **row,
                "opening_total_height": None,
                "opening_water_height": None,
                "opening_liters": None,
                "incoming_liters": None,
                "transfer_liters": None,
                "closing_total_height": None,
                "closing_liters": None,
            }
            for row in tank_defaults
        ],
    }


def calculate_gun_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    calculated: list[dict[str, Any]] = []
    for row in rows:
        start = _num(row.get("start_meter"))
        end = _num(row.get("end_meter"))
        returned = _num(row.get("returned_liters"))
        walk = _round(end - start)
        sold = _round(walk - returned)
        item = {**row, "walk_liters": walk, "sold_liters": sold}
        calculated.append(item)
        if walk < 0:
            warnings.append(f"{row.get('gun_no')}号油枪交班字码小于接班字码，请复核。")
        if sold < 0:
            warnings.append(f"{row.get('gun_no')}号油枪扣除回罐后销量为负，请复核。")
    return calculated, warnings


def calculate_tank_rows(
    rows: list[dict[str, Any]], sales_by_oil: dict[str, float], warning_threshold: float = 100.0
) -> tuple[list[dict[str, Any]], list[str]]:
    warnings: list[str] = []
    calculated: list[dict[str, Any]] = []
    for row in rows:
        oil = str(row.get("oil", ""))
        sales_key = "0#" if oil == "柴油" else oil
        required = [row.get("opening_liters"), row.get("closing_liters")]
        if any(value in (None, "") for value in required):
            calculated.append({**row, "expected_closing_liters": None, "difference_liters": None, "pending": True})
            continue
        expected = _round(
            _num(row.get("opening_liters"))
            + _num(row.get("incoming_liters"))
            + _num(row.get("transfer_liters"))
            - _num(sales_by_oil.get(sales_key, 0))
        )
        difference = _round(expected - _num(row.get("closing_liters")))
        item = {**row, "expected_closing_liters": expected, "difference_liters": difference, "pending": False}
        calculated.append(item)
        if abs(difference) > warning_threshold:
            warnings.append(f"{row.get('tank_no')}号罐库存差异 {difference} 升，请复核液位仪读数。")
    return calculated, warnings
