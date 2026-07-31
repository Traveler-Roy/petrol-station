"""Regression tests for the 2026-06-25~29 customer workbook alignment fixes."""

from pathlib import Path

import pandas as pd
from openpyxl import load_workbook

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.reports import _payment_columns_from_orders, generate_reports
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report


FIXTURES = Path(__file__).parent / "fixtures"


def _workbook(fuel_rows=None, recharge_rows=None, store_rows=None) -> OrderWorkbook:
    fuel_columns = ["油号", "支付方式", "订单来源", "实付金额", "优惠金额", "油量(升)", "订单状态", "消单状态"]
    store_columns = ["支付方式", "实付金额", "订单状态"]
    return OrderWorkbook(
        path="in-memory",
        fuel=pd.DataFrame(fuel_rows or [], columns=None if fuel_rows else fuel_columns),
        recharge=pd.DataFrame(recharge_rows or [], columns=None if recharge_rows else ["支付方式", "实付金额", "优惠金额", "订单状态"]),
        store=pd.DataFrame(store_rows or [], columns=None if store_rows else store_columns),
        sheet_names=[],
    )


def test_recharge_summary_excludes_refunded_and_canceled_orders():
    workbook = _workbook(
        recharge_rows=[
            {"支付方式": "微信付款码支付", "实付金额": 1000.0, "优惠金额": 0.0, "订单状态": "已支付"},
            {"支付方式": "微信付款码支付", "实付金额": 500.0, "优惠金额": 0.0, "订单状态": "已退款"},
            {"支付方式": "支付宝付款码支付", "实付金额": 40.0, "优惠金额": 0.0, "订单状态": "已取消"},
        ]
    )

    summary = build_dashboard_summary(workbook)

    assert summary.recharge_orders == 1
    assert summary.recharge_amount == 1000.0
    recharge_payments = [
        item for item in summary.payment_breakdown if item["name"] in {"微信", "支付宝"}
    ]
    assert sum(item["amount"] for item in recharge_payments) == 1000.0


def test_payment_split_only_maps_cash_with_dual_screen_source_to_fuyou():
    workbook = _workbook(
        fuel_rows=[
            {"油号": "92#", "支付方式": "现金支付", "订单来源": "双屏机", "实付金额": 100.0, "油量(升)": 10.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "现金支付", "订单来源": "POS机", "实付金额": 50.0, "油量(升)": 5.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "个人储值卡支付", "订单来源": "双屏机", "实付金额": 200.0, "油量(升)": 20.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "微信付款码支付", "订单来源": "双屏机", "实付金额": 300.0, "油量(升)": 30.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "滴滴", "订单来源": "双屏机", "实付金额": 400.0, "油量(升)": 40.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "北国", "订单来源": "双屏机", "实付金额": 156.1, "油量(升)": 15.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "未知新渠道", "订单来源": "双屏机", "实付金额": 66.0, "油量(升)": 6.0, "订单状态": "已支付", "消单状态": "已消单"},
        ]
    )
    mapping = {
        "现金": "现金",
        "双屏机": "富友收款",
        "会员": "本站会员卡消费",
        "储值": "本站会员卡消费",
        "微信": "易宝收款",
        "滴滴": "滴滴",
        "北国": "北国",
    }

    columns = _payment_columns_from_orders(workbook, mapping)["油品销售"]

    assert columns["富友收款"] == 100.0  # 仅现金+双屏机
    assert columns["现金"] == 50.0
    assert columns["本站会员卡消费"] == 200.0  # 储值卡+双屏机不被双屏机抢占
    assert columns["易宝收款"] == 300.0
    assert columns["滴滴"] == 400.0
    assert columns["北国"] == 156.1
    assert columns["其他"] == 66.0  # 未命中规则不静默丢钱
    assert round(sum(columns.values()), 2) == 1272.1


def _shift_report_input(**overrides):
    from dataclasses import asdict

    shift_input = default_shift_input()
    shift_input["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    shift_input.update(overrides)
    return shift_input


def test_quick_detail_filters_zero_volume_unused_oil_rows(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    detail = load_workbook(result["sales_daily"])["快报明细"]

    oils = [detail.cell(row, 1).value for row in range(4, detail.max_row + 1)]
    assert "-10#" not in oils
    assert oils == ["92#", "95#", "0#", "合计"]


def test_quick_detail_prefers_manual_price_detail_over_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["price_detail_rows"] = [
        {
            "oil": "92#",
            "unit_price": 5.83,
            "today_volume": 1450.12,
            "previous_volume": 0,
            "traffic_count": 346,
            "cumulative_tons": 249.87,
        },
    ]

    result = generate_reports(workbook, shift_input, tmp_path)
    detail = load_workbook(result["sales_daily"])["快报明细"]

    assert [detail.cell(3, col).value for col in range(1, 10)] == [
        "项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明",
    ]
    assert detail["A4"].value == "92#"
    assert detail["B4"].value == 5.83
    assert detail["C4"].value == 1450.12
    assert detail["I4"].value == "人工补录"


def test_payment_report_fills_return_oil_amount_and_shift_cash(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["return_oil_supplement"] = {
        "rows": [{"oil": "92#", "liters": 10}, {"oil": "0#", "liters": 5}],
        "cash_actual": 5000,
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    # 回罐油金额 = 10×7.93(92#油机价) + 5×7.61(0#油机价)
    assert payment["F9"].value == round(10 * 7.93 + 5 * 7.61, 2)
    assert payment["G9"].value == 5000
    assert payment["F12"].value == payment["F9"].value
    assert payment["G12"].value == 5000


def test_payment_report_keeps_pending_text_without_return_oil_data(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["F9"].value == "待录入"
    assert payment["G9"].value == "待录入"


def test_payment_report_uses_order_average_price_without_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 10}], "cash_actual": None}

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert isinstance(payment["F9"].value, float)
    assert payment["F9"].value > 0
    assert payment["G9"].value == "待录入"


def test_payment_report_falls_back_to_saved_shift_cash(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["cash_actual"] = 789.64  # return_oil 补录无现金时回退交接班保存值

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["G9"].value == 789.64


def test_formal_report_includes_local_sales_history(monkeypatch, tmp_path):
    """正式报表同样注入前日销量/增减/累计（此前只有 preview 模式注入）。"""
    from uuid import uuid4

    from fastapi.testclient import TestClient

    import petrol_station_app.app as app_module
    from petrol_station_app import storage

    client = TestClient(app_module.app)
    station = f"正式历史-{uuid4().hex[:8]}"
    original = storage.station_settings()
    settings = storage.station_settings()
    settings["stations"] = [*settings["stations"], station]
    settings["active_station"] = station
    assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200

    history = {
        "previous_by_oil": {"92#": 12345.0, "95#": 6000.0, "0#": 300.0},
        "previous_cumulative_tons_by_oil": {"92#": 100.0, "95#": 50.0, "0#": 2.0},
        "source": "本地订单业务日（累计自本地最早业务日起算）",
    }
    monkeypatch.setattr(app_module, "_preview_sales_history", lambda business_date, station_name=None: history)

    xlsx_mime = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    try:
        with (FIXTURES / "order_details.xlsx").open("rb") as file:
            assert client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, xlsx_mime))],
            ).status_code == 200
        with (FIXTURES / "shift_report_2026-06-25.xlsx").open("rb") as file:
            assert client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, xlsx_mime))],
            ).status_code == 200
        assert client.post("/api/business-days/2026-06-25/confirm-shift-report", json={"confirmed_by": "站长"}).status_code == 200

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
        assert generated.status_code == 200

        files = {item["type"]: item["path"] for item in generated.json()["files"]}
        sales = load_workbook(files["sales_daily"])["销售快报"]
        oil_rows = {sales.cell(row, 1).value: row for row in range(9, 12)}
        assert sales.cell(oil_rows["92#"], 4).value == 12345.0
        assert sales.cell(oil_rows["92#"], 6).value != "待导入历史"
        assert "累计吨数自本地最早业务日起算" in sales["A16"].value
    finally:
        storage.save_station_settings(original)
