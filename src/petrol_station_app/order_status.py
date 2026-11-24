"""成功订单仅按“已支付”统计；原始订单与独立退款记录仍保留。"""

from __future__ import annotations

from typing import Any
from datetime import datetime
from decimal import Decimal, InvalidOperation

import pandas as pd

EFFECTIVE_ORDER_STATUS = "已支付"
ORDER_STATUS_RULE_VERSION = "paid-only-20261020"
EFFECTIVE_CANCEL_STATUS = "已消单"
ORDER_STATUS_COLUMN = "订单状态"
CANCEL_STATUS_COLUMN = "消单状态"
REFUND_STATUSES = frozenset(("已退款", "部分退款", "已部分退款", "退款成功"))


def has_original_payment(payload: dict[str, Any]) -> bool:
    """退款快照只有明确有效的原支付日期和金额才可作为消费事实。"""
    try:
        datetime.strptime(str(payload.get("支付时间", "")).strip(), "%Y-%m-%d %H:%M:%S")
        amount = Decimal(str(payload.get("实付金额", "")))
        return amount.is_finite() and amount >= 0
    except (ValueError, InvalidOperation):
        return False


def is_effective_fuel_payload(payload: dict[str, Any]) -> bool:
    """用户确认：只有已支付是成功订单，消单状态不额外改变该判断。"""
    return str(payload.get(ORDER_STATUS_COLUMN, "")).strip() == EFFECTIVE_ORDER_STATUS


def effective_fuel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """按统一语义过滤油品订单。

    缺 ``订单状态`` 列时无法确认成功订单，不纳入统计。
    """
    if frame.empty:
        return frame.copy()
    if ORDER_STATUS_COLUMN not in frame.columns:
        return frame.iloc[0:0].copy()
    # Only this column determines success. Avoid materializing every order's
    # full row repeatedly in dashboards, reports and customer analysis.
    mask = frame[ORDER_STATUS_COLUMN].astype(str).str.strip().eq(EFFECTIVE_ORDER_STATUS)
    return frame[mask].copy()


def recharge_status_warning(frame: pd.DataFrame) -> str | None:
    if frame.empty:
        return None
    if ORDER_STATUS_COLUMN not in frame:
        missing = len(frame)
    else:
        missing = int(frame[ORDER_STATUS_COLUMN].fillna('').astype(str).str.strip().eq('').sum())
    return f'加油卡充值有 {missing} 笔缺少订单状态，原始记录保留，成功充值统计仅计入已支付订单。' if missing else None
