"""Regression tests for the 2026-06-25~29 customer workbook alignment fixes."""

from pathlib import Path
from datetime import date

import pytest

from petrol_station_app.business_date_policy import BusinessDatePolicy

import pandas as pd
from openpyxl import load_workbook

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app import report_service
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.report_calculations import classified_payment_rows, payment_columns_from_orders, payment_columns_with_review
from petrol_station_app.reports import generate_reports
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.station_settings_service import StationSettingsService


FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 30))
        ),
    )


def _save_station_settings(payload):
    normalized = StationSettingsService().save(payload)
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    return normalized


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

    columns = payment_columns_from_orders(workbook, mapping)["油品销售"]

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
    # 订单缺少单价字段时走班报汇总口径；未启用油品（-10#）整行为 0 需过滤
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    fuel = workbook.fuel.drop(columns=["本次优惠价(元/升)", "挂牌价(元/升)"])
    workbook = OrderWorkbook(
        path=workbook.path, fuel=fuel, recharge=workbook.recharge, store=workbook.store, sheet_names=workbook.sheet_names,
    )

    # Manual quick data must be saved/confirmed explicitly; source report rows
    # do not silently populate the manual quick report.
    shift_input = _shift_report_input(price_detail_rows=[
        {'oil':oil,'unit_price':7,'today_volume':10,'previous_volume':0,'traffic_count':1,'cumulative_tons':None}
        for oil in ('92#','95#','0#')])
    result = generate_reports(workbook, shift_input, tmp_path)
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


def test_quick_detail_classified_rows_keep_ninth_column_and_input_styling(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["classified_sales_supplement"] = {
        "rows": [
            {
                "oil": "92#",
                "unit_price": 6.03,
                "walk_volume": 1507.88,
                "returned": 707.53,
                "traffic_count": 346,
            }
        ]
    }

    shift_input["price_detail_rows"] = [{
        "oil": "92#", "unit_price": 6.03, "today_volume": 800.35,
        "previous_volume": None, "traffic_count": 346, "cumulative_tons": None,
    }]
    result = generate_reports(workbook, shift_input, tmp_path)
    detail = load_workbook(result["sales_daily"])["快报明细"]

    assert "A1:I1" in {str(cell_range) for cell_range in detail.merged_cells.ranges}
    assert detail["I3"].value == "口径说明"
    assert detail["I4"].value == "人工补录"
    assert detail["A4"].fill.fgColor.rgb != "FFF7C7A8", "分类明细末行不能误标成班报合计行"
    assert detail["H4"].value is None
    assert detail["A5"].value == "合计"
    assert detail["H5"].value is None, "缺少累计资料不得用本日吨数冒充累计"


def test_payment_report_fills_return_oil_amount_and_shift_cash(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["return_oil_supplement"] = {
        "rows": [{"oil": "92#", "liters": 10}, {"oil": "0#", "liters": 5}],
        "cash_actual": 5000,
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    meter_liters = round(float(shift_input["shift_report"]["gun_total"]["volume"]), 2)
    order_liters = round(build_dashboard_summary(workbook).total_volume_liters, 2)
    assert payment["C8"].value == "泵码净销量/L"
    assert payment["C9"].value == round(meter_liters - 15, 2)
    assert payment["D9"].value == round(meter_liters - 15 - order_liters, 2)
    # 回罐油金额 = 10×7.93(92#油机价) + 5×7.61(0#油机价)
    assert payment["H9"].value == round(10 * 7.93 + 5 * 7.61, 2)
    assert payment["I9"].value == 138343.4
    assert payment["J9"].value == 5000
    assert payment["H12"].value == payment["H9"].value
    assert payment["I12"].value == 138343.4
    assert payment["J12"].value == 5000


def test_payment_report_keeps_missing_numeric_cells_blank_without_return_oil_data(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["H9"].value is None
    assert payment["I9"].value == 138343.4
    assert payment["J9"].value is None


def test_payment_report_uses_order_average_price_without_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 10}], "cash_actual": None}

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert isinstance(payment["H9"].value, float)
    assert payment["H9"].value > 0
    assert payment["I9"].value is None
    assert payment["J9"].value is None


def test_payment_report_falls_back_to_saved_shift_cash(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["cash_actual"] = 789.64  # return_oil 补录无现金时回退交接班保存值

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["I9"].value == 138343.4
    assert payment["J9"].value == 789.64


def test_formal_report_includes_local_sales_history(monkeypatch, tmp_path):
    """Formal report injects adjacent confirmed pump history, including cumulative tons."""
    from uuid import uuid4
    from petrol_station_app.financial_fact_service import FinancialFactService
    from petrol_station_app.report_application_service import ReportApplicationService
    from station_client import provision_station

    station = "正式确认历史-" + uuid4().hex
    provision_station(station)
    service = FinancialFactService()
    channel = next(
        item["channel_id"] for item in service.channels(station)["channels"]
        if item["label"] == "现金"
    )
    oils = ("92#", "95#", "0#")
    for day, quantities in [
        ("2026-06-24", ("12345", "6000", "300")),
        ("2026-06-25", ("50", "55", "381")),
    ]:
        source = _workbook(fuel_rows=[{
            "订单号": f"{day}-{oil}", "支付时间": f"{day} 09:00:00",
            "油号": oil, "油量(升)": float(quantity), "支付方式": "现金",
            "应付金额": float(quantity) * 7, "实付金额": float(quantity) * 7,
            "订单状态": "已支付", "消单状态": "已消单",
        } for oil, quantity in zip(oils, quantities)])
        OrderImportWorkflowService().record(
            day + ".xlsx", uuid4().hex, tmp_path / (day + ".xlsx"),
            {day: source}, station,
        )
        facts = {
            "source": "合成确认泵码、价档及收款凭证", "confirmed": True,
            "pumps": [{
                "oil": oil, "gross_liters": quantity, "returned_liters": "0",
            } for oil, quantity in zip(oils, quantities)],
            "price_tiers": [{
                "oil": oil, "net_liters": quantity, "unit_price": "7",
            } for oil, quantity in zip(oils, quantities)],
            "settlements": [{
                "channel_id": channel, "fuel_sales": str(sum(map(int, quantities)) * 7),
                "non_oil_sales": "0", "recharge_principal": "0", "recharge_bonus": "0",
            }],
            "discount_amount": "0", "discount_source": "明确零优惠",
        }
        service.save(station, day, facts, 0, "确认相邻两日完整财务事实")
    assert service.readiness(station, "2026-06-25")["can_generate"]
    generated = ReportApplicationService().generate(station, "2026-06-25", "formal", {}, None)
    files = {item["type"]: item["path"] for item in generated["files"]}
    sales = load_workbook(files["sales_daily"], data_only=True)["销售快报"]
    oil_rows = {sales.cell(row, 1).value: row for row in range(5, 9)}
    assert sales.cell(oil_rows["92#"], 4).value == 12345
    assert sales.cell(oil_rows["92#"], 5).value == 50 - 12345
    assert sales.cell(oil_rows["92#"], 7).value is not None
    assert generated["financial_rule_version"] == "pump-settlement-v2"


def test_preview_sales_history_previous_requires_adjacent_day(tmp_path,monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy,"__init__",lambda self,today=None:setattr(self,"today",today or (lambda:date(2030,3,21))))
    """紧邻前一日未导入时不冒充前日：previous_by_oil 为空，累计吨数仍按全部历史。"""
    from uuid import uuid4

    import petrol_station_app.app as app_module

    station = f"前日口径站-{uuid4().hex[:8]}"
    for index, business_date in enumerate(["2030-03-10", "2030-03-15"]):
        OrderImportWorkflowService().record(
            f"adjacent-{index}.xlsx",
            f"adjacent-hash-{uuid4().hex}",
            tmp_path / f"adjacent-{index}.xlsx",
            {business_date: load_order_workbook(FIXTURES / "order_details.xlsx")},
            station,
        )
    # 03-15 后缺 03-16：更早的 03-10/03-15 不得冒充“前日”
    history = report_service.sales_history("2030-03-17", station)
    assert history["previous_by_oil"] == {}
    assert history["previous_cumulative_tons_by_oil"]  # 累计口径不受影响

    # 补上紧邻前一日 03-20 后，前日销量取 03-20 而非更早日期
    OrderImportWorkflowService().record(
        "adjacent-2.xlsx",
        f"adjacent-hash-{uuid4().hex}",
        tmp_path / "adjacent-2.xlsx",
        {"2030-03-20": load_order_workbook(FIXTURES / "order_details.xlsx")},
        station,
    )
    history = report_service.sales_history("2030-03-21", station)
    summary = build_dashboard_summary(load_order_workbook(FIXTURES / "order_details.xlsx"))
    expected = {str(item["name"]): float(item["volume"]) for item in summary.oil_breakdown}
    assert history["previous_by_oil"] == expected


def test_sales_history_marks_missing_archived_workbook_as_incomplete(monkeypatch):
    monkeypatch.setattr(
        BusinessDayQueryService,
        "analytics_days",
        lambda *_args, **_kwargs: [{"business_date": "2030-03-20"}],
    )
    monkeypatch.setattr(
        OrderRecordQueryService,
        "load_business_day_workbook",
        lambda *_args, **_kwargs: None,
    )

    history = report_service.sales_history("2030-03-21", "历史归档异常站")

    assert history["history_available"] is True
    assert history["history_incomplete"] is True
    assert history["unavailable_days"] == ["2030-03-20"]
    assert history["previous_cumulative_tons_by_oil"] == {}


# ---------------------------------------------------------------------------
# 2026-08-17 交接班分类收款：相近单价归并 / 渠道升数金额守恒 / 未知渠道留痕


def test_classified_payment_rows_merge_nearby_prices_and_preserve_actual_amounts():
    import pandas as pd
    from petrol_station_app.models import OrderWorkbook
    from petrol_station_app.shift import default_shift_input

    fuel = pd.DataFrame([
        {"油号": "92#", "本次优惠价(元/升)": 6.48, "油量(升)": 10, "实付金额": 64.8, "支付方式": "个人储值卡支付", "订单状态": "已支付", "消单状态": "已消单"},
        {"油号": "92#", "本次优惠价(元/升)": 6.49, "油量(升)": 30, "实付金额": 190.0, "支付方式": "微信付款码支付", "订单状态": "已支付", "消单状态": "已消单"},
        {"油号": "92#", "本次优惠价(元/升)": 6.50, "油量(升)": 5, "实付金额": 32.5, "支付方式": "团油", "订单状态": "已支付", "消单状态": "已消单"},
        {"油号": "92#", "本次优惠价(元/升)": 6.53, "油量(升)": 4, "实付金额": 26.12, "支付方式": "新渠道", "订单状态": "已支付", "消单状态": "已消单"},
    ])
    workbook = OrderWorkbook(path="orders.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])
    shift_input = default_shift_input()
    shift_input["return_oil_supplement"] = {"rows": [{"oil": "92#", "liters": 2}]}
    shift_input["shift_report"] = {"guns": [{"gun_no": 1}], "gun_total": {"volume": 51}, "oils": [{"oil": "92#", "machine_price": 6.49}]}

    rows, warnings, totals = classified_payment_rows(workbook, shift_input)

    assert len(rows) == 2
    merged = rows[0]
    assert merged["unit_price"] == 6.49  # 销量最大档作代表价
    assert merged["net_volume"] == 45
    assert merged["returned"] == 2
    assert merged["walk_volume"] == 47
    assert merged["channels"]["IC卡"] == {"volume": 10.0, "amount": 64.8}
    assert merged["channels"]["银行卡"] == {"volume": 30.0, "amount": 190.0}
    assert merged["channels"]["第三方"] == {"volume": 5.0, "amount": 32.5}
    assert rows[1]["channels"]["其他/待核对"] == {"volume": 4.0, "amount": 26.12}
    assert any("新渠道" in warning for warning in warnings)
    assert totals == {"net_volume": 49.0, "returned": 2.0, "walk_volume": 51.0, "meter_volume": 51.0, "meter_delta": 0.0}
    assert round(sum(value["amount"] for row in rows for value in row["channels"].values()), 2) == 313.42


# 2026-08-17 收款明细口径确认：第三方展开 / 双口径销量 / 现金·富友人工对账
# ---------------------------------------------------------------------------


def _split_workbook():
    return _workbook(
        fuel_rows=[
            {"油号": "92#", "支付方式": "现金支付", "订单来源": "双屏机", "实付金额": 707.45, "油量(升)": 100.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "现金支付", "订单来源": "POS机", "实付金额": 1029.23, "油量(升)": 140.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "滴滴", "订单来源": "双屏机", "实付金额": 163.04, "油量(升)": 20.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "团油", "订单来源": "POS机", "实付金额": 1124.68, "油量(升)": 150.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "抖音", "订单来源": "双屏机", "实付金额": 1318.34, "油量(升)": 170.0, "订单状态": "已支付", "消单状态": "已消单"},
            {"油号": "92#", "支付方式": "交行", "订单来源": "双屏机", "实付金额": 40.75, "油量(升)": 5.0, "订单状态": "已支付", "消单状态": "已消单"},
        ],
        recharge_rows=[
            {"支付方式": "现金支付", "实付金额": 1500.0, "优惠金额": 0.0, "订单状态": "已支付"},
        ],
    )


def test_payment_review_overrides_cash_and_fuyou_cells():
    workbook = _split_workbook()

    columns, meta = payment_columns_with_review(workbook, None, {"fuel_cash": 1097.0, "fuel_fuyou": 640.37, "recharge_cash": 2200.0})

    assert columns["油品销售"]["现金"] == 1097.0
    assert columns["油品销售"]["富友收款"] == 640.37
    assert columns["会员充值"]["现金"] == 2200.0
    # 未填写的字段沿用系统参考值
    assert columns["会员充值"]["富友收款"] == 0.0
    assert meta["reviewed"] is True
    assert "油品销售·现金" in meta["overridden_fields"]


def test_payment_review_applies_recharge_refund_as_positive_deduction():
    workbook = _split_workbook()

    columns, meta = payment_columns_with_review(workbook, None, {"recharge_refund": 300.0})

    assert columns["会员充值"]["充值退款"] == 300.0
    assert "会员充值·充值退款" in meta["overridden_fields"]


def test_payment_review_empty_fields_keep_system_reference():
    workbook = _split_workbook()

    columns, meta = payment_columns_with_review(workbook, None, {"confirmed_without_changes": True})

    assert columns["油品销售"]["现金"] == 1736.68  # 系统参考：现金总额保留，人工差额列入“差额”
    assert columns["油品销售"]["富友收款"] == 0.0  # 银行卡实际进富友，不重复占列
    assert round(columns["油品销售"]["现金"] + columns["油品销售"]["富友收款"], 2) == 1736.68
    assert meta["reviewed"] is True
    assert meta["confirmed_without_changes"] is True
    assert meta["overridden_fields"] == []


def test_payment_report_lists_third_party_channels_separately(tmp_path):
    workbook = _split_workbook()

    result = generate_reports(workbook, default_shift_input(), tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert [payment.cell(15, col).value for col in range(1, 15)] == [
        "类别", "现金", "会员卡", "富友", "易宝", "电汇", "滴滴", "团油", "抖音", "交行", "北国", "充值返利", "充值退款", "其他",
    ]
    # 油品销售行：第三方四渠道独立列，不再并入“第三方”
    assert payment["G16"].value == 163.04   # 滴滴
    assert payment["H16"].value == 1124.68  # 团油
    assert payment["I16"].value == 1318.34  # 抖音
    assert payment["J16"].value == 40.75    # 交行


def test_payment_report_requires_return_oil_before_showing_net_volume(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    order_liters = round(build_dashboard_summary(workbook).total_volume_liters, 2)
    assert payment["B9"].value == order_liters            # 订单销量
    assert payment["C9"].value is None            # 回罐未确认时不能冒充净销量
    assert payment["D9"].value is None
    assert payment["B12"].value == order_liters           # 合计行同构
    assert payment["C12"].value is None


def test_payment_report_system_shift_basis_confirms_zero_return_oil(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input(system_shift_report_basis=True)
    meter_liters = round(float(shift_input["shift_report"]["gun_total"]["volume"]), 2)
    order_liters = round(build_dashboard_summary(workbook).total_volume_liters, 2)

    payment = load_workbook(generate_reports(workbook, shift_input, tmp_path)["payment_detail"])["收款明细"]

    assert payment["C9"].value == meter_liters
    assert payment["D9"].value == round(meter_liters - order_liters, 2)


def test_payment_report_marks_missing_meter_volume_without_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["C9"].value is None
    assert payment["D9"].value is None


def test_payment_report_confirmed_without_changes_keeps_channel_delta(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input(payment_review_supplement={"confirmed_without_changes": True})

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"], data_only=True)["收款明细"]

    fuel_total = round(build_dashboard_summary(workbook).fuel_receivable_amount, 2)
    assert payment["E9"].value == fuel_total
    assert payment["F9"].value == fuel_total
    assert payment["G9"].value == 0
    assert "现金·富友经对账与系统参考值一致" in payment["K9"].value


def test_payment_report_annotates_manual_review_in_status(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input(payment_review_supplement={"fuel_cash": 1097.0, "fuel_fuyou": 640.37})

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert "现金·富友按人工对账值" in payment["K9"].value
    assert "差额为订单实付合计与分项渠道合计差异" in payment["K9"].value
    assert payment["B16"].value == 1097.0   # 拆分表现金列按人工值
    assert payment["D16"].value == 640.37   # 拆分表富友列按人工值


def test_payment_report_real_customer_review_mirrors_manual_fuel_total(tmp_path):
    root = Path("/mnt/c/Users/Roy/Desktop/ps-win7/data/bug picture")
    order = next(root.glob("石家庄建北加油站-订单明细-2026-08-15*.xlsx"), None)
    if order is None or not order.exists():
        import pytest

        pytest.skip("客户 8-14 证据文件不在本机")
    workbook = load_order_workbook(order)
    shift_input = {
        **default_shift_input(),
        "station_name": "盈曦建北加油站",
        "business_date": "2026-08-14",
        "payment_review_supplement": {
            "fuel_cash": 1097.0,
            "fuel_fuyou": 640.37,
            "recharge_cash": 2200.0,
            "recharge_fuyou": 2100.0,
        },
        "non_oil_supplement": {
            "amounts": {"现金": 110.0, "富友": 723.9},
            "cash_amount": 833.9,
            "payment_method": "分项",
        },
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"], data_only=True)["收款明细"]

    # Preserve the original two paid consumptions (282.58) after refund status;
    # dated refunds belong to the separate event ledger. Manual cash remains
    # the reviewed value, so the unresolved reference difference is explicit.
    from decimal import Decimal
    from petrol_station_app.order_status import REFUND_STATUSES, is_effective_fuel_payload
    retained = [row for row in workbook.fuel.to_dict('records')
                if row.get('订单状态') in REFUND_STATUSES and is_effective_fuel_payload(row)]
    assert len(retained) == 2
    assert sum((Decimal(str(row['实付金额'])) for row in retained),Decimal(0)) == Decimal('282.58')
    assert payment["E9"].value == 124670.83
    assert payment["F9"].value == 124571.52
    assert payment["G9"].value == 99.31
    assert payment["B16"].value == 1097.0
    assert payment["D16"].value == 640.37
    assert payment["K9"].value.find("差额为订单实付合计与分项渠道合计差异") >= 0


def test_payment_report_distributes_non_oil_by_channel(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = {
        **default_shift_input(),
        "non_oil_supplement": {
            "amounts": {"现金": 110.0, "富友": 723.9},
            "cash_amount": 833.9,
            "payment_method": "分项",
            "note": "非油品手工账",
        },
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    # 非油品行：合计金额 + 分项补录状态
    assert payment["E11"].value == 833.9
    assert payment["F11"].value == 833.9
    assert payment["K11"].value == "人工分项补录"
    # 拆分表非油品行（第 18 行）按渠道落入对应列：现金 B / 富友 D
    assert payment["B18"].value == 110.0
    assert payment["D18"].value == 723.9
    # 合计行应收/实收随非油品补录增加
    assert payment["E12"].value == round(payment["E9"].value + payment["E10"].value + 833.9, 2)


def test_payment_report_legacy_single_amount_non_oil_still_works(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = {
        **default_shift_input(),
        "non_oil_supplement": {"cash_amount": 891.7, "payment_method": "现金"},
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["E11"].value == 891.7
    assert payment["B18"].value == 891.7  # 旧单金额+单一收款方式仍落入现金
