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


def _missing(value: Any) -> bool:
    return value in (None, "")


def default_shift_input(settings: dict[str, Any] | None = None) -> dict[str, Any]:
    config = settings or {}
    gun_defaults = config.get("gun_map") or [
        {"gun_no": gun_no, "oil": oil}
        for gun_no, oil in sorted(GUN_OIL_MAP.items())
    ]
    tank_defaults = config.get("tank_map") or [
        # 以客户现场液位仪（SS160 PLUS）实体罐为准；班报"罐号"只是油品槽位
        {"tank_no": 1, "oil": "0#"},
        {"tank_no": 2, "oil": "92#"},
        {"tank_no": 3, "oil": "0#"},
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
        start_missing = _missing(row.get("start_meter"))
        end_missing = _missing(row.get("end_meter"))
        returned_missing = _missing(row.get("returned_liters"))
        walk = None if start_missing or end_missing else _round(_num(row.get("end_meter")) - _num(row.get("start_meter")))
        sold = None if walk is None or returned_missing else _round(walk - _num(row.get("returned_liters")))
        item = {
            **row,
            "walk_liters": walk,
            "sold_liters": sold,
            "walk_pending": walk is None,
            "sold_pending": sold is None,
            "pending": sold is None,
        }
        calculated.append(item)
        if walk is not None and walk < 0:
            warnings.append(f"{row.get('gun_no')}号油枪交班字码小于接班字码，请复核。")
        if sold is not None and sold < 0:
            warnings.append(f"{row.get('gun_no')}号油枪扣除回罐后销量为负，请复核。")
    return calculated, warnings


def calculate_tank_rows(
    rows: list[dict[str, Any]], sales_by_oil: dict[str, float], warning_threshold: float = 100.0
) -> tuple[list[dict[str, Any]], list[str]]:
    """Calculate inventory differences once per oil, never once per same-oil tank."""
    warnings: list[str] = []
    calculated: list[dict[str, Any]] = []
    grouped: dict[str, list[dict[str, Any]]] = {}
    order: list[str] = []
    for row in rows:
        oil = str(row.get("oil", ""))
        sales_key = "0#" if oil == "柴油" else oil
        if sales_key not in grouped:
            grouped[sales_key] = []
            order.append(sales_key)
        grouped[sales_key].append(row)

    for sales_key in order:
        oil_rows = grouped[sales_key]
        required_inventory_fields = ("opening_liters", "incoming_liters", "transfer_liters", "closing_liters")
        complete = all(not _missing(row.get(field)) for row in oil_rows for field in required_inventory_fields)
        for row in oil_rows:
            pending = any(_missing(row.get(field)) for field in required_inventory_fields)
            calculated.append({**row, "expected_closing_liters": None, "difference_liters": None, "pending": pending})
            if not pending and (_num(row.get("opening_liters")) < 0 or _num(row.get("closing_liters")) < 0):
                warnings.append(f"{row.get('tank_no')}号罐库存为负，请核对油罐库存初始化或液位仪数据。")
        if not complete:
            continue

        expected = _round(
            sum(_num(row.get("opening_liters")) + _num(row.get("incoming_liters")) + _num(row.get("transfer_liters")) for row in oil_rows)
            - _num(sales_by_oil.get(sales_key, 0))
        )
        closing = _round(sum(_num(row.get("closing_liters")) for row in oil_rows))
        difference = _round(expected - closing)
        if len(oil_rows) == 1:
            calculated[-1].update({"expected_closing_liters": expected, "difference_liters": difference, "pending": False})
        else:
            calculated.append({
                "tank_no": "品种合计",
                "oil": sales_key,
                "opening_liters": _round(sum(_num(row.get("opening_liters")) for row in oil_rows)),
                "incoming_liters": _round(sum(_num(row.get("incoming_liters")) for row in oil_rows)),
                "transfer_liters": _round(sum(_num(row.get("transfer_liters")) for row in oil_rows)),
                "closing_liters": closing,
                "expected_closing_liters": expected,
                "difference_liters": difference,
                "pending": False,
                "aggregate": True,
            })
        if abs(difference) > warning_threshold:
            warnings.append(f"{sales_key}油罐汇总库存差异 {difference} 升，请复核液位仪读数。")
    return calculated, warnings
