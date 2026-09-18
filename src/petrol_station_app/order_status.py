"""有效订单状态的单一语义（F03）。

现行已确认规则：有效油品订单必须 ``订单状态 == 已支付``；当工作簿存在
``消单状态`` 列时，还必须 ``已消单``。过滤按订单状态**独立**进行，缺
``消单状态`` 列不再放行已取消/已退款订单。

未决边界（缺订单状态列、未知状态、部分退款、充值缺状态）按 DEC-02 处理，
此处不臆断业务算法：无法判定时保持原样，由上层标记异常。
"""

from __future__ import annotations

from typing import Any

import pandas as pd

EFFECTIVE_ORDER_STATUS = "已支付"
EFFECTIVE_CANCEL_STATUS = "已消单"
ORDER_STATUS_COLUMN = "订单状态"
CANCEL_STATUS_COLUMN = "消单状态"


def is_effective_fuel_payload(payload: dict[str, Any]) -> bool:
    """有效油品订单：已支付，且存在消单状态字段时为已消单。"""
    if str(payload.get(ORDER_STATUS_COLUMN, "")).strip() != EFFECTIVE_ORDER_STATUS:
        return False
    if CANCEL_STATUS_COLUMN not in payload:
        return True
    return str(payload.get(CANCEL_STATUS_COLUMN, "")).strip() == EFFECTIVE_CANCEL_STATUS


def effective_fuel_frame(frame: pd.DataFrame) -> pd.DataFrame:
    """按统一语义过滤油品订单。

    缺 ``订单状态`` 列时无法判定，返回原样以保持兼容（该列对油品为必填，
    正常导入路径不会缺失）。
    """
    if ORDER_STATUS_COLUMN not in frame.columns:
        return frame.copy()
    mask = frame[ORDER_STATUS_COLUMN].astype(str).str.strip() == EFFECTIVE_ORDER_STATUS
    if CANCEL_STATUS_COLUMN in frame.columns:
        mask = mask & (frame[CANCEL_STATUS_COLUMN].astype(str).str.strip() == EFFECTIVE_CANCEL_STATUS)
    return frame[mask].copy()
