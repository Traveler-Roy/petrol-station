"""原消费事实与退款资金事件分离，退款状态不能删除已有支付事实。"""

from __future__ import annotations

from typing import Any
from datetime import datetime
from decimal import Decimal, InvalidOperation

import pandas as pd

EFFECTIVE_ORDER_STATUS = "已支付"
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
    """有效消费；明确的退款单保留原支付，退款另在实际发生日计算。"""
    status = str(payload.get(ORDER_STATUS_COLUMN, "")).strip()
    if status in REFUND_STATUSES:
        return has_original_payment(payload)
    if status != EFFECTIVE_ORDER_STATUS:
        return False
    if CANCEL_STATUS_COLUMN not in payload:
        return True
    return str(payload.get(CANCEL_STATUS_COLUMN, "")).strip() == EFFECTIVE_CANCEL_STATUS


def effective_fuel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """按统一语义过滤油品订单。

    缺 ``订单状态`` 列时无法判定，返回原样以保持兼容（该列对油品为必填，
    正常导入路径不会缺失）。
    """
    if frame.empty or ORDER_STATUS_COLUMN not in frame.columns:
        return frame.copy()
    mask = frame.apply(lambda row: is_effective_fuel_payload(row.to_dict()), axis=1)
    return frame[mask].copy()
