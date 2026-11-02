"""F03：有效油品订单状态过滤的单一语义。

2026-10-20 用户规则：油品订单只按 `订单状态 == 已支付` 计为成功；
消单状态不改变该判断，退款、未知及缺失状态均排除。
"""

from __future__ import annotations

import pandas as pd
import pytest

from petrol_station_app import report_calculations
from petrol_station_app.analytics import _v2_day_orders, build_dashboard_summary
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_status import is_effective_fuel_payload, effective_fuel_frame
from petrol_station_app.supplement_requirements import _fuel_cash_fuyou_reference


def _fuel_row(order_no: str, status: str, cancel: str | None, volume: float = 10.0, paid: float = 70.0, payment: str = "现金") -> dict:
    row = {
        "订单号": order_no,
        "支付时间": "2026-06-25 08:10:00",
        "支付方式": payment,
        "应付金额": paid,
        "实付金额": paid,
        "订单状态": status,
        "枪号": 1,
        "油号": "92#",
        "油量(升)": volume,
    }
    if cancel is not None:
        row["消单状态"] = cancel
    return row


def _workbook(rows: list[dict]) -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame(rows),
        recharge=pd.DataFrame([{"订单号": "R-1", "支付时间": "2026-06-25 08:20:00", "实付金额": 100, "订单状态": "已支付"}]),
        store=pd.DataFrame([{"订单号": "S-1", "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_refund_snapshot_is_excluded_even_with_original_payment_evidence():
    workbook = _workbook([
        _fuel_row("F-1", "已支付", None, volume=10.0, paid=70.0),
        _fuel_row("F-2", "已退款", None, volume=10.0, paid=90.0),
    ])
    summary = build_dashboard_summary(workbook)
    assert summary.total_fuel_orders == 1
    assert summary.total_volume_liters == 10.0
    assert summary.fuel_paid_amount == 70.0
    assert summary.excluded_fuel_orders == 1


@pytest.mark.parametrize(
    "status,cancel,expected",
    [
        ("已支付", None, True),
        ("已取消", None, False),
        ("已退款", None, False),
        ("部分退款", None, False),
        ("已部分退款", None, False),
        ("退款成功", None, False),
        ("待支付", None, False),
        ("", None, False),
        ("未知状态", None, False),
        ("已支付", "已消单", True),
        ("已支付", "", True),
        ("已支付", "未消单", True),
        ("已支付", "已取消", True),
        ("已退款", "已消单", False),
    ],
)
def test_status_matrix_consumers_agree(status, cancel, expected):
    payload = _fuel_row("F-1", status, cancel)
    assert is_effective_fuel_payload(payload) is expected

    workbook = _workbook([payload])
    summary = build_dashboard_summary(workbook)
    v2_orders, _ = _v2_day_orders(workbook)
    effective_rows = report_calculations.effective_fuel(workbook)
    cash_reference, _fuyou = _fuel_cash_fuyou_reference(workbook)

    consumers = {
        "dashboard_orders": summary.total_fuel_orders == (1 if expected else 0),
        "dashboard_excluded": summary.excluded_fuel_orders == (0 if expected else 1),
        "v2_orders": len(v2_orders) == (1 if expected else 0),
        "report_calculations_effective": len(effective_rows) == (1 if expected else 0),
        "supplement_cash": (cash_reference > 0) is expected,
    }
    assert all(consumers.values()), consumers


@pytest.mark.parametrize('missing', [{'支付时间':None}, {'实付金额':None}, {'实付金额':'NaN'}, {'支付时间':'bad'}, {'实付金额':-1}])
def test_refund_without_original_payment_evidence_is_not_consumption(missing):
    payload = _fuel_row('pending','已退款',None)
    payload.update(missing)
    assert not is_effective_fuel_payload(payload)


def test_missing_status_column_is_not_treated_as_effective():
    """缺状态不作为已支付，正常导入仍由必填列校验拒绝。"""
    rows = [{"订单号": "F-1", "支付时间": "2026-06-25 08:10:00", "支付方式": "现金", "应付金额": 70, "实付金额": 70, "枪号": 1, "油号": "92#", "油量(升)": 10}]
    workbook = _workbook(rows)
    frame = report_calculations.effective_fuel(workbook)
    assert frame.empty


def test_status_filter_matches_scalar_for_whitespace_missing_and_mixed_values():
    states = ['已支付', ' 已支付\t', '已取消', '已退款', '部分退款', None, pd.NA, float('nan'), 1, '']
    frame = pd.DataFrame({'订单状态': states, '订单号': [f'00{i}' for i in range(len(states))],
                          '金额': pd.Series(range(len(states)), dtype='Int64')})
    original = frame.copy(deep=True)
    expected = [i for i, status in enumerate(states) if is_effective_fuel_payload({'订单状态':status})]
    result = effective_fuel_frame(frame)
    pd.testing.assert_frame_equal(result, original.loc[expected])
    pd.testing.assert_frame_equal(frame, original)
    result.loc[result.index[0], '订单号'] = 'edited'
    pd.testing.assert_frame_equal(frame, original)


def test_wide_order_filter_never_materializes_entire_rows(monkeypatch):
    frame = pd.DataFrame({**{f'字段{i}':range(20000) for i in range(60)},
                          '订单状态':['已支付','已退款'] * 10000})
    def no_row_apply(*args, **kwargs):
        raise AssertionError('状态筛选不能逐行转换整个订单')
    monkeypatch.setattr(pd.DataFrame, 'apply', no_row_apply)
    assert len(effective_fuel_frame(frame)) == 10000
