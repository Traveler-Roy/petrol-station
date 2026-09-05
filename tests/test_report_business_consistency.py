"""Business regression tests with fixture workbooks and isolated history."""
from dataclasses import asdict
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import load_workbook

from petrol_station_app import reports as r
from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.report_models import build_handover_model, build_payment_model, build_sales_model
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.supplement_requirements import build_supplement_requirements

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def context(monkeypatch):
    monkeypatch.setattr(r, "fuel_price_tier_history", lambda station: [])
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift = default_shift_input()
    shift["business_date"] = "2026-06-25"
    shift["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    return workbook, shift


def handover(workbook, shift):
    return build_handover_model(workbook, shift, shift_report_data=r._shift_report_data,
        classified_payment_rows=r._classified_payment_rows, classified_customer_rows=r._classified_customer_rows,
        sales_by_oil=r._sales_by_oil, num=r._num)


def payment(workbook, shift):
    return build_payment_model(workbook, shift, payment_columns_with_review=r._payment_columns_with_review,
        payment_columns_from_orders=r._payment_columns_from_orders, shift_report_data=r._shift_report_data,
        return_oil_and_cash_values=r._return_oil_and_cash_values, store_item_rows=r._store_item_rows,
        pending_supplement_rows=r._pending_supplement_rows, num=r._num)


def classified(shift, **kwargs):
    shift["classified_sales_supplement"] = {"rows": [dict(oil="92#", unit_price=8.07,
        returned=1007.53, net_volume=16116.56, cash=16116.56, **kwargs)]}


def test_confirmed_returns_override_all_legacy_sources(context):
    workbook, shift = context
    classified(shift)
    shift["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 1}]}
    shift["gun_rows"][0]["returned_liters"] = 2
    summary = build_dashboard_summary(workbook)
    rows = r._shift_volume_comparison(shift, shift["shift_report"], summary)
    assert rows[-1][2] == 1007.53
    assert rows[-1][3] == round(rows[-1][1] - 1007.53, 2)
    assert r._return_oil_and_cash_values(workbook, shift, summary)[0] == 8130.77
    assert handover(workbook, shift)["classified_caliber"]["net_volume"] == 16116.56


def test_pending_and_confirmed_amounts_match_excel(context, tmp_path):
    workbook, shift = context
    for confirmed in (False, True):
        if confirmed:
            classified(shift)
        model = handover(workbook, shift)
        sheet = load_workbook(r._write_shift_report(workbook, shift, tmp_path)).active
        title_row = next(row[0].row for row in sheet if str(row[0].value).startswith("分类收款明细（"))
        for offset, row in enumerate(model["classified_block"]["rows"]):
            assert [c["value"] for c in row[10:15]] == [sheet.cell(title_row + 3 + offset, col).value for col in range(11, 16)]
        totals = model["classified_block"]["total_row"]
        total_row = title_row + 3 + len(model["classified_block"]["rows"])
        assert [c["value"] for c in totals[10:15]] == [sheet.cell(total_row, col).value for col in range(11, 16)]


def test_store_channel_replacement_and_explicit_zero(context, monkeypatch):
    workbook, shift = context
    monkeypatch.setattr("petrol_station_app.supplement_requirements.station_settings", lambda: {"tank_map": []})
    requirements = build_supplement_requirements(workbook, build_dashboard_summary(workbook), None, {}, None)
    assert next(item for item in requirements if item["key"] == "non_oil")["status"] == "missing"
    workbook.store = pd.DataFrame([{"订单状态": "已支付", "支付方式": "微信支付", "实付金额": 25, "商品数量": 1}])
    assert r._payment_columns_from_orders(workbook)["非油品销售"]["易宝收款"] == 25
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
    sheet = load_workbook(r._write_shift_report(workbook, shift, tmp_path)).active
    assert any("渠道账单尚未齐全" in str(cell.value) for row in sheet for cell in row)


def test_exact_history_and_manual_freshness(context, monkeypatch):
    workbook, shift = context
    classified(shift)
    monkeypatch.setattr(r, "_history_price_tier_volumes", lambda *args: ({("92#", 8.07): 100}, {"92#": 200}, "2026-06-24"))
    rows = r._classified_price_detail_rows(workbook, shift, {"92#": .75})
    assert rows[0]["previous_volume"] == 100
    assert rows[0]["cumulative_tons"] == round((200 + 16116.56) * .75 / 1000, 4)
    shift["price_detail_rows"] = [{"oil": "92#", "today_volume": 5}]
    shift["price_detail_basis_signature"] = r.price_detail_basis_signature(workbook, shift)
    assert not r.price_detail_freshness(workbook, shift)["price_detail_stale"]
    shift["classified_sales_supplement"]["rows"][0]["unit_price"] = 8.08
    assert r._classified_price_detail_rows(workbook, shift, {"92#": .75})[0]["previous_volume"] == r.HISTORY_PENDING
    assert r.price_detail_freshness(workbook, shift)["price_detail_stale"]
    assert shift["price_detail_rows"][0]["today_volume"] == 5


def test_empty_return_supplement_does_not_hide_legacy_or_confirm_zero(context):
    workbook, shift = context
    shift["return_oil_supplement"] = {}
    shift["gun_rows"] = [{"oil": "92#", "returned_liters": 12}]
    assert r._resolved_returns(shift) == ({"92#": 12}, True, "按枪回罐补录")
    shift["gun_rows"] = []
    assert r._resolved_returns(shift)[1] is False
    shift["return_oil_supplement"] = {"rows": []}
    assert r._resolved_returns(shift)[1] is False
    shift["return_oil_supplement"] = {"cash_actual": 100}
    assert r._resolved_returns(shift)[1] is False
    shift["gun_rows"] = [{"oil": "92#", "returned_liters": 12}]
    shift["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 0}]}
    assert r._resolved_returns(shift) == ({"92#": 0}, True, "按油品回罐补录")
    shift["return_oil_supplement"] = {"confirmed_zero": True}
    assert r._resolved_returns(shift) == ({}, True, "按油品回罐补录")


def test_balance_warning_uses_same_one_cent_liter_tolerance_as_api():
    row = {"oil": "92#", "unit_price": 8, "channel_volume_delta": .01}
    assert not r.classified_balance_warnings([row])
    row["channel_volume_delta"] = -.02
    assert r.classified_balance_warnings([row])


def test_recharge_principal_distinct_from_credited(context, tmp_path):
    workbook, shift = context
    workbook.recharge = pd.DataFrame([{"订单状态": "已支付", "实付金额": 100, "优惠金额": 10, "支付方式": "现金"}])
    assert r.recharge_totals(workbook) == {"principal": 100, "rebate": 10, "credited": 110}
    assert payment(workbook, shift)["summary_block"]["rows"][1][5]["value"] == 110
    sheet = load_workbook(r._write_sales_report(workbook, shift, tmp_path)).active
    assert sheet["E3"].value == "充值本金"
    assert sheet["E4"].value == 100
