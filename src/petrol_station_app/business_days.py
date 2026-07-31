from __future__ import annotations

from datetime import datetime, time, timedelta
from typing import Iterable

import pandas as pd

from .models import OrderWorkbook


SHIFT_BOUNDARY = time(8, 0)


def parse_shift_boundary(value: str | time | None = None) -> time:
    if isinstance(value, time):
        return value
    text = str(value or "08:00").strip()
    try:
        hour, minute = (int(part) for part in text.split(":", 1))
        return time(hour, minute)
    except (TypeError, ValueError):
        raise ValueError("业务日边界必须是 HH:MM 格式。") from None


def business_date_for(value: datetime | pd.Timestamp | str, boundary: str | time | None = None) -> str:
    """Return the station business date for a payment timestamp."""
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        raise ValueError(f"无法识别支付时间：{value}")
    current = timestamp.to_pydatetime()
    if current.time() < parse_shift_boundary(boundary):
        current -= timedelta(days=1)
    return current.date().isoformat()


def _split_frame(frame: pd.DataFrame, boundary: str | time | None = None) -> Iterable[tuple[str, pd.DataFrame]]:
    if frame.empty:
        return []
    if "支付时间" not in frame.columns:
        raise ValueError("订单 sheet 缺少支付时间，无法归属业务日。")
    rows = frame.copy()
    rows["__business_date"] = rows["支付时间"].map(lambda value: business_date_for(value, boundary))
    return [
        (str(business_date), group.drop(columns=["__business_date"]).reset_index(drop=True))
        for business_date, group in rows.groupby("__business_date", sort=True)
    ]


def split_order_workbook(workbook: OrderWorkbook, boundary: str | time | None = None) -> dict[str, OrderWorkbook]:
    """Split fuel, recharge and store records into configured station business days."""
    grouped: dict[str, dict[str, pd.DataFrame]] = {}
    for key, frame in (("fuel", workbook.fuel), ("recharge", workbook.recharge), ("store", workbook.store)):
        for business_date, rows in _split_frame(frame, boundary):
            grouped.setdefault(business_date, {})[key] = rows

    result: dict[str, OrderWorkbook] = {}
    for business_date, frames in grouped.items():
        result[business_date] = OrderWorkbook(
            path=workbook.path,
            fuel=frames.get("fuel", workbook.fuel.iloc[0:0].copy()),
            recharge=frames.get("recharge", workbook.recharge.iloc[0:0].copy()),
            store=frames.get("store", workbook.store.iloc[0:0].copy()),
            sheet_names=workbook.sheet_names,
        )
    return result
