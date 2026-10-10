"""Business regression tests with fixture workbooks and isolated history."""
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from petrol_station_app import report_calculations as calculations
from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.report_models import build_handover_model, build_payment_model, build_sales_model
from petrol_station_app.reports import generate_reports
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.station_settings_service import DEFAULT_STATION_SETTINGS, StationSettingsService
from petrol_station_app.supplement_requirements import build_supplement_requirements

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def context():
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift = default_shift_input()
    shift["business_date"] = "2026-06-25"
    shift["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    return workbook, shift


def handover(workbook, shift):
    return build_handover_model(workbook, shift)


def payment(workbook, shift):
    return build_payment_model(workbook, shift)


def classified(shift, **kwargs):
    shift["classified_sales_supplement"] = {"rows": [dict(oil="92#", unit_price=8.07,
        returned=1007.53, net_volume=16116.56, cash=16116.56, **kwargs)]}


def test_confirmed_returns_override_all_legacy_sources(context):
    workbook, shift = context
    classified(shift)
    shift["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 1}]}
    shift["gun_rows"][0]["returned_liters"] = 2
    summary = build_dashboard_summary(workbook)
    rows = calculations.shift_volume_comparison(shift, shift["shift_report"], summary)
    assert rows[-1][2] == 1007.53
    assert rows[-1][3] == round(rows[-1][1] - 1007.53, 2)
    assert calculations.return_oil_and_cash_values(workbook, shift, summary)[0] == 8130.77
    assert handover(workbook, shift)["classified_caliber"]["net_volume"] == 16116.56


def test_pending_and_confirmed_amounts_match_excel(context, tmp_path):
    workbook, shift = context
    for confirmed in (False, True):
        if confirmed:
            classified(shift)
        model = handover(workbook, shift)
        sheet = load_workbook(generate_reports(workbook, shift, tmp_path)["shift_handover"]).active
        title_row = next(row[0].row for row in sheet if str(row[0].value).startswith("分类收款明细（"))
        for offset, row in enumerate(model["classified_block"]["rows"]):
            assert [c["value"] for c in row[10:15]] == [sheet.cell(title_row + 3 + offset, col).value for col in range(11, 16)]
        totals = model["classified_block"]["total_row"]
        total_row = title_row + 3 + len(model["classified_block"]["rows"])
        assert [c["value"] for c in totals[10:15]] == [sheet.cell(total_row, col).value for col in range(11, 16)]


def test_store_channel_replacement_and_explicit_zero(context, monkeypatch):
    workbook, shift = context
    monkeypatch.setattr(StationSettingsService, "get", lambda self: {**DEFAULT_STATION_SETTINGS, "tank_map": []})
    requirements = build_supplement_requirements(workbook, build_dashboard_summary(workbook), None, {}, None)
    assert next(item for item in requirements if item["key"] == "non_oil")["status"] == "missing"
    workbook.store = pd.DataFrame([{"订单状态": "已支付", "支付方式": "微信支付", "实付金额": 25, "商品数量": 1}])
    assert calculations.payment_columns_from_orders(workbook)["非油品销售"]["易宝收款"] == 25
    shift["non_oil_supplement"] = {"amounts": {"现金": 10, "易宝": 25}, "cash_amount": 35}
    model = payment(workbook, shift)
    assert sum(cell["value"] for cell in model["split_block"]["rows"][2][1:]) == 35
    shift["non_oil_supplement"] = {"cash_amount": 0}
    assert sum(cell["value"] for cell in payment(workbook, shift)["split_block"]["rows"][2][1:]) == 0


def test_balance_notes_original_revised_and_draft(context, tmp_path):
    workbook, shift = context
    classified(shift)
    shift["classified_sales_supplement"]["rows"][0]["cash"] = 1
    shift["classified_sales_supplement"]["revision_reason"] = "渠道账单尚未齐全"
    shift["classified_sales_supplement"]["confirmed"] = False
    raw = shift["shift_report"]["guns"][0]
    shift["gun_rows"] = [{"gun_no": raw["gun_no"], "oil": raw["oil"], "start_meter": raw["start_volume"], "end_meter": raw["end_volume"] + 10}]
    model = handover(workbook, shift)
    assert model["classified_caliber"]["status"] == "draft"
    assert model["classified_caliber"]["balance_warnings"]
    assert any("渠道账单尚未齐全" in text for text in model["notes"])
    assert model["gun_totals"]["revision_delta"] == pytest.approx(10)
    sheet = load_workbook(generate_reports(workbook, shift, tmp_path)["shift_handover"]).active
    assert any("渠道账单尚未齐全" in str(cell.value) for row in sheet for cell in row)


def test_exact_history_and_manual_freshness(context, monkeypatch):
    workbook, shift = context
    classified(shift)
    shift["price_tier_history"] = [{"business_date": "2026-06-24", "oil": "92#", "tier_price": 8.07, "volume": 100, "order_status": "已支付", "cancel_status": "已消单"}, {"business_date": "2026-06-23", "oil": "92#", "tier_price": 8.07, "volume": 100, "order_status": "已支付", "cancel_status": "已消单"}]
    rows = calculations.classified_price_detail_rows(workbook, shift, {"92#": .75})
    assert rows[0]["previous_volume"] == 100
    assert rows[0]["cumulative_tons"] == round((200 + 16116.56) * .75 / 1000, 4)
    shift["price_detail_rows"] = [{"oil": "92#", "today_volume": 5}]
    shift["price_detail_basis_signature"] = calculations.price_detail_basis_signature(workbook, shift)
    assert not calculations.price_detail_freshness(workbook, shift)["price_detail_stale"]
    shift["classified_sales_supplement"]["rows"][0]["unit_price"] = 8.08
    assert calculations.classified_price_detail_rows(workbook, shift, {"92#": .75})[0]["previous_volume"] == calculations.HISTORY_PENDING
    assert calculations.price_detail_freshness(workbook, shift)["price_detail_stale"]
    assert shift["price_detail_rows"][0]["today_volume"] == 5


def test_empty_return_supplement_does_not_hide_legacy_or_confirm_zero(context):
    workbook, shift = context
    shift["return_oil_supplement"] = {}
    shift["gun_rows"] = [{"oil": "92#", "returned_liters": 12}]
    assert calculations.resolved_returns(shift) == ({"92#": 12}, True, "按枪回罐补录")
    shift["gun_rows"] = []
    assert calculations.resolved_returns(shift)[1] is False
    shift["return_oil_supplement"] = {"rows": []}
    assert calculations.resolved_returns(shift)[1] is False
    shift["return_oil_supplement"] = {"cash_actual": 100}
    assert calculations.resolved_returns(shift)[1] is False
    shift["gun_rows"] = [{"oil": "92#", "returned_liters": 12}]
    shift["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 0}]}
    assert calculations.resolved_returns(shift) == ({"92#": 0}, True, "按油品回罐补录")
    shift["return_oil_supplement"] = {"confirmed_zero": True}
    assert calculations.resolved_returns(shift) == ({}, True, "按油品回罐补录")


def test_balance_warning_uses_same_one_cent_liter_tolerance_as_api():
    row = {"oil": "92#", "unit_price": 8, "channel_volume_delta": .01}
    assert not calculations.classified_balance_warnings([row])
    row["channel_volume_delta"] = -.02
    assert calculations.classified_balance_warnings([row])


def test_classified_block_edits_walk_volume_and_derives_net(context):
    workbook, shift = context
    shift["classified_sales_supplement"] = {"rows": [dict(oil="92#", unit_price=8.07,
        walk_volume=17124.09, returned=1007.53, cash=16116.56)]}
    model = handover(workbook, shift)
    row = model["classified_block"]["rows"][0]
    assert row[2]["editable"] is True
    assert row[2]["key"] == "classified.0.walk_volume"
    assert row[2]["value"] == 17124.09
    assert row[3]["editable"] is True
    assert row[3]["key"] == "classified.0.returned"
    assert row[4]["editable"] is False
    assert row[4]["key"] is None
    assert row[4]["source"] == "总走字数-回罐"
    assert row[4]["value"] == 16116.56
    assert model["classified_caliber"]["net_volume"] == 16116.56
    assert model["classified_caliber"]["walk_volume"] == 17124.09


def test_confirmed_walk_volume_matches_excel_volume_columns(context, tmp_path):
    workbook, shift = context
    shift["classified_sales_supplement"] = {"rows": [dict(oil="92#", unit_price=8.07,
        walk_volume=17124.09, returned=1007.53, cash=16116.56)]}
    model = handover(workbook, shift)
    sheet = load_workbook(generate_reports(workbook, shift, tmp_path)["shift_handover"]).active
    title_row = next(row[0].row for row in sheet if str(row[0].value).startswith("分类收款明细（"))
    row = model["classified_block"]["rows"][0]
    # Excel 列序：品种/走字数/回罐/净销量/渠道升数…/代表单价/渠道金额
    assert [row[0]["value"], row[2]["value"], row[3]["value"], row[4]["value"]] == [sheet.cell(title_row + 3, col).value for col in range(1, 5)]
    assert row[1]["value"] == sheet.cell(title_row + 3, 10).value
    totals = model["classified_block"]["total_row"]
    total_row = title_row + 3 + len(model["classified_block"]["rows"])
    assert [totals[0]["value"], totals[2]["value"], totals[3]["value"], totals[4]["value"]] == [sheet.cell(total_row, col).value for col in range(1, 5)]


def test_unrecoverable_classified_record_never_becomes_formal_fact(context, tmp_path):
    workbook, shift = context
    # 历史/异常记录（纯异常行、或异常+正常混合）：预览不得确认、不得覆盖回罐来源，
    # 不得部分采用人工行，Excel 与预览统一回退订单推导预填。
    cases = [
        [dict(oil="92#", unit_price=8.07, returned=100.0)],
        [
            dict(oil="92#", unit_price=8.07, returned=100.0),
            dict(oil="95#", unit_price=6.57, walk_volume=500.0, returned=20.0, cash=480.0),
        ],
        [dict(oil="92#", unit_price=8.07, walk_volume=100.0, returned=150.0)],
    ]
    for rows in cases:
        shift["classified_sales_supplement"] = {"rows": rows}
        model = handover(workbook, shift)
        assert model["classified_caliber"]["status"] == "pending"
        assert model["classified_caliber"]["amount_source"] == "订单实付金额"
        assert model["classified_caliber"]["customer_row_count"] == 0
        assert all("客户人工" not in (cell.get("source") or "") and "人工草稿" not in (cell.get("source") or "")
                   for row in model["classified_block"]["rows"] for cell in row)
        sheet = load_workbook(generate_reports(workbook, shift, tmp_path)["shift_handover"]).active
        titles = [str(row[0].value) for row in sheet]
        assert any(title.startswith("分类收款明细（订单推导预填") for title in titles)


def test_recharge_principal_distinct_from_credited(context, tmp_path):
    workbook, shift = context
    workbook.recharge = pd.DataFrame([{"订单状态": "已支付", "实付金额": 100, "优惠金额": 10, "支付方式": "现金"}])
    assert calculations.recharge_totals(workbook) == {"principal": 100, "rebate": 10, "credited": 110}
    assert payment(workbook, shift)["summary_block"]["rows"][1][5]["value"] == 110
    sheet = load_workbook(generate_reports(workbook, shift, tmp_path)["sales_daily"]).active
    assert sheet["E3"].value == "充值本金"
    assert sheet["E4"].value == 100
