"""View-model tests: the payment model feeds both the xlsx writer and the preview.

These lock the model's semantic keys, editability and values so the preview can
trust them, and so the writer stays byte-identical to the pre-split layout.
"""
from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
import pytest

from openpyxl import load_workbook

from petrol_station_app.parser import load_order_workbook
from petrol_station_app.report_models import build_payment_model


@pytest.mark.parametrize('value', [None, '', '—', '待录入', '待导入历史', 'NaN', 'Infinity', True])
def test_numeric_placeholders_have_missing_semantics_and_export_blank(value):
    from petrol_station_app.confirmed_report_models import cell
    from petrol_station_app.excel_renderer import descriptor_value
    descriptor = cell(value, format='money', status='reference', source='合成缺项')
    assert descriptor['missing'] and descriptor['pending']
    assert descriptor['status'] == 'missing'
    assert descriptor_value(descriptor) is None


@pytest.mark.parametrize('value', [0, '0', '0.00'])
def test_real_zero_remains_a_numeric_value(value):
    from petrol_station_app.confirmed_report_models import cell
    from petrol_station_app.excel_renderer import descriptor_value
    descriptor = cell(value, format='money')
    assert not descriptor['missing'] and not descriptor['pending']
    assert descriptor_value(descriptor) == 0
from petrol_station_app.report_calculations import payment_columns_from_orders
from petrol_station_app.reports import generate_reports
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report

FIXTURES = Path(__file__).parent / "fixtures"


def _model(shift_input):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    return build_payment_model(workbook, shift_input)


def _full_shift_input():
    shift_input = default_shift_input()
    shift_input["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    shift_input["shift_report_tank_reference"] = shift_input["shift_report"]["tanks"]
    shift_input["payment_review_supplement"] = {"fuel_cash": 1097.0, "fuel_fuyou": 640.37}
    shift_input["non_oil_supplement"] = {"amounts": {"现金": 110.0, "富友": 723.9}, "cash_amount": 833.9, "payment_method": "分项"}
    return shift_input


def test_model_summary_row_has_semantic_editable_cash_cell():
    model = _model(_full_shift_input())
    fuel_row = model["summary_block"]["rows"][0]
    by_key = {c["key"]: c for c in fuel_row if c["key"]}
    cash = by_key["shift_cash"]
    assert cash["editable"] is True
    assert cash["format"] == "money"
    assert cash["source"].startswith("交班与回罐")


def test_model_marks_review_and_non_oil_channels_editable():
    model = _model(_full_shift_input())
    split = model["split_block"]["rows"]
    fuel = {c["key"]: c for c in split[0] if c["key"]}
    non_oil = {c["key"]: c for c in split[2] if c["key"]}
    assert fuel["split.油品销售.现金"]["editable"] is True
    assert fuel["split.油品销售.现金"]["dirty"] is True  # payment_review override
    assert fuel["split.油品销售.富友收款"]["editable"] is True
    assert non_oil["split.非油品销售.现金"]["editable"] is True
    assert non_oil["split.非油品销售.富友收款"]["editable"] is True
    # system-computed channels are not editable
    member = {c["key"]: c for c in split[0] if c["key"]}
    assert "split.油品销售.本站会员卡消费" not in member


def test_recharge_refund_is_editable_and_deducted_from_received_amount():
    shift_input = _full_shift_input()
    shift_input["payment_review_supplement"]["recharge_refund"] = 125.0

    model = _model(shift_input)
    member_row = model["split_block"]["rows"][1]
    refund = next(cell for cell in member_row if cell["key"] == "split.会员充值.充值退款")

    assert refund["value"] == 125.0
    assert refund["editable"] is True
    # 退款按正数展示，但从会员充值实收中扣减。
    member_summary = model["summary_block"]["rows"][1]
    assert member_summary[4]["value"] - member_summary[5]["value"] == 125.0
    assert model["summary_cards"][2]["value"] == member_summary[5]["value"]


def test_model_preserves_system_baseline_for_saved_manual_changes():
    shift_input = _full_shift_input()
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    system_columns = payment_columns_from_orders(workbook, shift_input.get("payment_mapping"))
    model = _model(shift_input)

    rows = {row[0]["value"]: row for row in model["split_block"]["rows"]}
    for label, channel in [
        ("油品销售", "现金"),
        ("油品销售", "富友收款"),
        ("会员充值", "现金"),
        ("会员充值", "富友收款"),
        ("非油品销售", "现金"),
        ("非油品销售", "富友收款"),
    ]:
        cells = {cell["key"]: cell for cell in rows[label] if cell["key"]}
        cell = cells[f"split.{label}.{channel}"]
        assert cell["system_value"] == system_columns[label][channel]

    fuel_cash = {cell["key"]: cell for cell in rows["油品销售"] if cell["key"]}[
        "split.油品销售.现金"
    ]
    assert fuel_cash["value"] == 1097.0
    assert fuel_cash["value"] != fuel_cash["system_value"]
    assert fuel_cash["dirty"] is True


def test_confirmed_without_changes_uses_merged_system_cash_as_baseline():
    shift_input = default_shift_input()
    shift_input["payment_review_supplement"] = {"confirmed_without_changes": True}
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    system_columns = payment_columns_from_orders(workbook, shift_input.get("payment_mapping"))
    model = _model(shift_input)

    fuel = {
        cell["key"]: cell
        for cell in model["split_block"]["rows"][0]
        if cell["key"]
    }
    expected_cash = round(
        system_columns["油品销售"]["现金"]
        + system_columns["油品销售"]["富友收款"],
        2,
    )
    assert fuel["split.油品销售.现金"]["value"] == expected_cash
    assert fuel["split.油品销售.现金"]["system_value"] == expected_cash
    assert fuel["split.油品销售.现金"]["dirty"] is False
    assert fuel["split.油品销售.富友收款"]["value"] == 0.0
    assert fuel["split.油品销售.富友收款"]["system_value"] == 0.0
    assert fuel["split.油品销售.富友收款"]["dirty"] is False


def test_model_values_match_writer_output(tmp_path):
    shift_input = _full_shift_input()
    model = _model(shift_input)
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    files = generate_reports(workbook, shift_input, tmp_path)
    ws = load_workbook(files["payment_detail"], data_only=True)["收款明细"]

    # summary block values equal the written sheet
    fuel_row = model["summary_block"]["rows"][0]
    assert fuel_row[4]["value"] == ws["E9"].value   # 应收
    assert fuel_row[5]["value"] == ws["F9"].value   # 实收
    assert fuel_row[6]["value"] == ws["G9"].value   # 差额
    # split block equals written sheet
    split = model["split_block"]["rows"][0]
    assert split[1]["value"] == ws["B16"].value     # 油品现金
    assert split[3]["value"] == ws["D16"].value     # 油品富友
