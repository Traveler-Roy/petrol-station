from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta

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
    """Return the configured-boundary candidate date for one payment timestamp."""
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        raise ValueError(f"无法识别支付时间：{value}")
    current = timestamp.to_pydatetime()
    if current.time() < parse_shift_boundary(boundary):
        current -= timedelta(days=1)
    return current.date().isoformat()


@dataclass(frozen=True)
class BusinessDateInference:
    business_date: str
    candidate_counts: dict[str, int]
    total_orders: int
    reassigned_orders: int
    handover_hints: list[dict] = field(default_factory=list)


class AmbiguousBusinessDateError(ValueError):
    def __init__(self, candidate_counts: dict[str, int]):
        self.candidate_counts = dict(sorted(candidate_counts.items()))
        highest = max(self.candidate_counts.values(), default=0)
        self.candidate_dates = [
            business_date
            for business_date, count in self.candidate_counts.items()
            if count == highest
        ]
        super().__init__("订单记录对应多个业务日且数量并列，请选择整张表归属的业务日。")


def order_workbook_business_date_counts(
    workbook: OrderWorkbook,
    boundary: str | time | None = None,
) -> dict[str, int]:
    """Vectorized business-date tally; semantics match per-row business_date_for."""
    boundary_time = parse_shift_boundary(boundary)
    day_offset = timedelta(hours=boundary_time.hour, minutes=boundary_time.minute)
    counts: Counter[str] = Counter()
    for frame in (workbook.fuel, workbook.recharge, workbook.store):
        if frame.empty:
            continue
        if "支付时间" not in frame.columns:
            raise ValueError("订单 sheet 缺少支付时间，无法归属业务日。")
        series = frame["支付时间"]
        try:
            parsed = pd.to_datetime(series, errors="coerce")
        except (TypeError, ValueError):
            parsed = None
        if parsed is None:
            parsed = pd.to_datetime(
                series.map(lambda value: pd.to_datetime(value, errors="coerce"))
            )
        if bool(parsed.isna().any()):
            # 向量化格式推断对异常格式比逐格 dateutil 更严格；疑似不可解析
            # 时整列退回标量判定，保持与历史归属口径逐格一致。
            scalar_parsed = series.map(lambda value: pd.to_datetime(value, errors="coerce"))
            if bool(scalar_parsed.isna().any()):
                bad_value = series[scalar_parsed.isna()].iloc[0]
                raise ValueError(f"无法识别支付时间：{bad_value}")
            parsed = pd.to_datetime(scalar_parsed)
        dates = parsed.dt.date
        crosses_boundary = parsed < parsed.dt.normalize() + day_offset
        if bool(crosses_boundary.any()):
            # 向量化归属：支付时间早于当日业务日边界的记录归入前一天，
            # 与 business_date_for 的 time() 比较口径一致（边界不含秒）。
            adjusted = dates.copy()
            adjusted[crosses_boundary] = dates[crosses_boundary] - timedelta(days=1)
            dates = adjusted
        counts.update(str(day) for day in dates)
    if not counts:
        raise ValueError("订单文件中没有可用于识别业务日的订单记录。")
    return dict(sorted(counts.items()))


def order_workbook_handover_hints(workbook: OrderWorkbook, boundary: str | time | None = None,
                                  handover_times: list[str] | None = None) -> list[dict]:
    """Show nearby cut-point orders for manual matching; never reassign or split."""
    cut = parse_shift_boundary(boundary)
    hints = []
    points = [pd.to_datetime(value, errors="coerce") for value in (handover_times or [])]
    points = [point.to_pydatetime() for point in points if not pd.isna(point)]
    for order_type, frame in (("fuel", workbook.fuel), ("recharge", workbook.recharge), ("store", workbook.store)):
        if frame.empty or "支付时间" not in frame.columns:
            continue
        for row in frame.to_dict(orient="records"):
            parsed = pd.to_datetime(row.get("支付时间"), errors="coerce")
            if pd.isna(parsed):
                continue
            moment = parsed.to_pydatetime()
            point = min(points, key=lambda value: abs((moment-value).total_seconds())) if points else datetime.combine(moment.date(), cut)
            seconds = (moment - point).total_seconds()
            if abs(seconds) <= 600:
                hints.append({"order_type": order_type, "order_no": str(row.get("订单号") or ""),
                    "payment_time": str(row["支付时间"]), "handover_time": point.strftime("%Y-%m-%d %H:%M:%S"),
                    "offset_minutes": round(seconds / 60, 2), "candidate_business_date": business_date_for(moment, cut),
                    "needs_manual_confirmation": True})
    return hints


def infer_order_workbook_business_date(
    workbook: OrderWorkbook,
    boundary: str | time | None = None,
) -> BusinessDateInference:
    counts = order_workbook_business_date_counts(workbook, boundary)
    highest = max(counts.values())
    winners = [business_date for business_date, count in counts.items() if count == highest]
    if len(winners) != 1:
        raise AmbiguousBusinessDateError(counts)
    total = sum(counts.values())
    return BusinessDateInference(
        business_date=winners[0],
        candidate_counts=counts,
        total_orders=total,
        reassigned_orders=total - highest,
        handover_hints=order_workbook_handover_hints(workbook, boundary),
    )


def split_order_workbook(
    workbook: OrderWorkbook,
    boundary: str | time | None = None,
    business_date_override: str | None = None,
) -> dict[str, OrderWorkbook]:
    """Assign every order sheet in one uploaded workbook to exactly one business day."""
    business_date = business_date_override or infer_order_workbook_business_date(workbook, boundary).business_date
    return {
        business_date: OrderWorkbook(
            path=workbook.path,
            fuel=workbook.fuel.reset_index(drop=True).copy(),
            recharge=workbook.recharge.reset_index(drop=True).copy(),
            store=workbook.store.reset_index(drop=True).copy(),
            sheet_names=workbook.sheet_names,
        )
    }
