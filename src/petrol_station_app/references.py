from __future__ import annotations

from pathlib import Path
from typing import Any

import pandas as pd


def _text(value: Any) -> str:
    if value is None or pd.isna(value):
        return ""
    return str(value).strip()


def _number(value: Any) -> float | None:
    try:
        if value is None or pd.isna(value) or _text(value) == "":
            return None
        return round(float(value), 4)
    except (TypeError, ValueError):
        return None


def _raw_sheet(path: Path) -> pd.DataFrame:
    return pd.read_excel(path, sheet_name=0, header=None)


def _kind(path: Path, frame: pd.DataFrame) -> str:
    name = path.name
    if "销售日报" in name or "售报" in name:
        return "sales_daily"
    if "收款明细" in name:
        return "payment_detail"
    if "交接班" in name:
        return "shift_handover"
    values = " ".join(_text(value) for value in frame.to_numpy().ravel()[:100])
    if "销量（升数）" in values:
        return "sales_daily"
    if "接班字码" in values:
        return "shift_handover"
    if "应收金额" in values and "油品销售" in values:
        return "payment_detail"
    raise ValueError("无法识别客户历史表类型")


def _sales_daily(frame: pd.DataFrame) -> dict[str, Any]:
    breakdown: dict[str, dict[str, float]] = {}
    total: dict[str, float] = {}
    for _, row in frame.iterrows():
        name = _text(row.iloc[0]) if len(row) else ""
        if name in {"92#", "95#", "0#"}:
            breakdown[name] = {
                "volume_liters": _number(row.iloc[1]) or 0.0,
                "tons": _number(row.iloc[2]) or 0.0,
                "previous_volume": _number(row.iloc[3]) or 0.0,
                "traffic_count": _number(row.iloc[5]) or 0.0,
                "cumulative_tons": _number(row.iloc[6]) or 0.0,
            }
        if name == "合计":
            total = {
                "total_volume_liters": _number(row.iloc[1]) or 0.0,
                "total_tons": _number(row.iloc[2]) or 0.0,
                "previous_volume_liters": _number(row.iloc[3]) or 0.0,
                "volume_change_liters": _number(row.iloc[4]) or 0.0,
                "traffic_count": _number(row.iloc[5]) or 0.0,
                "cumulative_tons": _number(row.iloc[6]) or 0.0,
            }
    if not total:
        raise ValueError("销售日报缺少合计行")
    total["oil_breakdown"] = breakdown
    return total


def _payment_detail(frame: pd.DataFrame) -> dict[str, Any]:
    categories: dict[str, dict[str, float]] = {}
    for _, row in frame.iterrows():
        name = _text(row.iloc[0]) if len(row) else ""
        if name in {"油品销售", "会员充值", "非油品销售", "合计"}:
            categories[name] = {
                "sales_quantity": _number(row.iloc[1]) or 0.0,
                "receivable_amount": _number(row.iloc[2]) or 0.0,
            }
    if "油品销售" not in categories:
        raise ValueError("收款明细缺少油品销售行")
    return {
        "categories": categories,
        "fuel_receivable_amount": categories["油品销售"]["receivable_amount"],
        "non_oil_receivable_amount": categories.get("非油品销售", {}).get("receivable_amount", 0.0),
        "recharge_receivable_amount": categories.get("会员充值", {}).get("receivable_amount", 0.0),
    }


def _shift_handover(frame: pd.DataFrame) -> dict[str, Any]:
    guns: list[dict[str, Any]] = []
    gun_section_started = False
    for _, row in frame.iterrows():
        left_header = len(row) >= 5 and _text(row.iloc[0]) == "品种" and _text(row.iloc[1]) == "枪号"
        right_header = len(row) >= 10 and _text(row.iloc[5]) == "品种" and _text(row.iloc[6]) == "枪号"
        if left_header or right_header:
            gun_section_started = True
            continue
        if gun_section_started and _text(row.iloc[0]) == "品种":
            break
        if not gun_section_started:
            continue
        for start in (0, 5):
            if len(row) < start + 5:
                continue
            oil = _text(row.iloc[start])
            gun_no = _number(row.iloc[start + 1])
            start_meter = _number(row.iloc[start + 2])
            end_meter = _number(row.iloc[start + 3])
            volume = _number(row.iloc[start + 4])
            if oil in {"92#", "95#", "0#"} and gun_no is not None and start_meter is not None and end_meter is not None and volume is not None:
                guns.append(
                    {
                        "oil": oil,
                        "gun_no": int(gun_no),
                        "start_meter": start_meter,
                        "end_meter": end_meter,
                        "net_volume_liters": volume,
                    }
                )
    if not guns:
        raise ValueError("交接班表缺少油枪读数")
    return {"guns": guns, "total_net_volume_liters": round(sum(item["net_volume_liters"] for item in guns), 2)}


def parse_customer_reference(path: str | Path) -> dict[str, Any]:
    source = Path(path)
    frame = _raw_sheet(source)
    report_type = _kind(source, frame)
    parsers = {
        "sales_daily": _sales_daily,
        "payment_detail": _payment_detail,
        "shift_handover": _shift_handover,
    }
    return {"report_type": report_type, "summary": parsers[report_type](frame)}
