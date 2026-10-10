from pathlib import Path

from openpyxl import load_workbook
from openpyxl.worksheet.worksheet import Worksheet

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.parser import load_order_workbook
from petrol_station_app.reports import generate_reports
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_report_parser import load_shift_report


FIXTURES = Path(__file__).parent / "fixtures"


def test_generates_three_excel_reports(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    assert set(result) == {"sales_daily", "payment_detail", "shift_handover"}
    for path in result.values():
        assert path.exists()
        assert path.suffix == ".xlsx"

    sales = load_workbook(result["sales_daily"], read_only=True)
    payment = load_workbook(result["payment_detail"], read_only=True)
    shift = load_workbook(result["shift_handover"], read_only=True)

    assert sales.sheetnames == ["销售快报", "快报明细", "资料参考明细"]
    assert payment.sheetnames == ["客户收款对照", "收款明细"]
    assert shift.sheetnames == ["油交接班表"]

    payment_sheet = payment["收款明细"]
    assert payment_sheet["A8"].value == "类别"
    assert payment_sheet["B8"].value == "订单销量/L"
    assert payment_sheet["C8"].value == "泵码净销量/L"
    assert payment_sheet["E9"].value == 104963.99
    assert payment_sheet["F9"].value == 104963.99
    assert payment_sheet["E10"].value == 62380


def test_customer_payment_sheet_matches_reference_columns_and_cash_revision(tmp_path):
    """A confirmed 787 cash count yields the customer's -0.52 difference."""
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = {**default_shift_input(), "payment_review_supplement": {"fuel_cash": 787.0},
                   "non_oil_supplement": {"amounts": {"富友": 891.7}}}
    result = generate_reports(workbook, shift_input, tmp_path)
    customer = load_workbook(result["payment_detail"], data_only=True).worksheets[0]
    assert [customer.cell(2, col).value for col in (1, 2, 3)] == ["类别", "销售数量", "应收金额"]
    assert [customer.cell(3, col).value for col in range(4, 21)] == [
        "现金", "本站会员卡消费", "富友收款", "易宝收款", "充值返利", "电汇",
        "充值卡退款（扣值）", "北国", "滴滴", "团油", "抖音", "交行",
        "实收金额", "差额(优惠金额）", "回罐油", "交班表现金", "备注",
    ]
    assert customer["A4"].value == "油品销售"
    assert customer["D4"].value == 787.0
    assert customer["P4"].value == 104964.51
    assert customer["Q4"].value == -0.52
    assert customer["D7"].value == 2287.0
    assert customer["P7"].value == 168236.21
    assert customer["Q7"].value == -0.52


def test_all_generated_report_worksheets_use_a4_and_keep_landscape_fit_width(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    for path in result.values():
        report = load_workbook(path)
        try:
            for sheet in report.worksheets:
                assert str(sheet.page_setup.paperSize) == str(Worksheet.PAPERSIZE_A4)
                assert sheet.page_setup.orientation == "landscape"
                assert sheet.page_setup.fitToWidth == 1
                assert sheet.page_setup.fitToHeight == 0
                assert sheet.sheet_properties.pageSetUpPr.fitToPage is True
        finally:
            report.close()


def test_report_files_and_titles_include_station_and_business_date(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    result = generate_reports(
        workbook,
        {**default_shift_input(), "station_name": "测试建北站", "business_date": "2026-06-25"},
        tmp_path,
    )

    assert result["sales_daily"].name == "销售日报_测试建北站_2026-06-25.xlsx"
    assert result["payment_detail"].name == "收款明细_测试建北站_2026-06-25.xlsx"
    assert result["shift_handover"].name == "油交接班表_测试建北站_2026-06-25.xlsx"
    assert load_workbook(result["sales_daily"])["销售快报"]["A1"].value == "2026年6月25日 测试建北站销售日报"


def test_reports_use_designed_layout_without_fake_blanks(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    payment = load_workbook(result["payment_detail"])
    sales = load_workbook(result["sales_daily"])
    shift = load_workbook(result["shift_handover"])

    payment_sheet = payment["收款明细"]
    assert payment_sheet["A1"].value == "2026年6月25日 盈曦建北加油站班结收款明细"
    assert payment_sheet["A1"].fill.fgColor.rgb == "FF0F6B3D"
    assert payment_sheet.max_column <= 14
    assert payment_sheet["A3"].value == "油品销售"
    assert payment_sheet["A7"].value == "订单收款汇总"
    assert payment_sheet["A14"].value == "支付方式拆分"
    assert payment_sheet["A22"].value == "非油品/便利店明细"
    assert payment_sheet["B11"].value == 6
    assert payment_sheet["K11"].value == "零元记录不代表无销售；需确认无销售或分项补录"
    assert payment_sheet["B24"].value == "八连包纸抽"
    assert payment_sheet["D24"].value == "400积分"
    assert payment_sheet["B25"].value == "藏龙水"
    assert payment_sheet["D25"].value == "400积分"
    assert payment_sheet["A28"].value == "待补录数据"
    merged_ranges = {str(cell_range) for cell_range in payment_sheet.merged_cells.ranges}
    assert "C29:N29" in merged_ranges
    assert "C30:N30" in merged_ranges
    assert "C33:N33" in merged_ranges
    assert payment_sheet["C30"].alignment.wrap_text is True
    assert payment_sheet.row_dimensions[33].height >= 32
    assert payment_sheet["H9"].value == "待录入"
    assert payment_sheet["I9"].value == "无班报"
    assert payment_sheet["J9"].value == "待录入"
    assert payment_sheet["K9"].value == "需补录交接班"
    assert payment_sheet.freeze_panes is None
    assert payment_sheet.row_dimensions[1].height >= 34
    assert payment_sheet["A8"].font.size >= 11
    assert payment_sheet.column_dimensions["A"].width >= 14
    assert payment_sheet.column_dimensions["B"].width >= 14

    summary_range = [
        payment_sheet.cell(row=row, column=col).value
        for row in range(8, 12)
        for col in range(1, 12)
    ]
    blank_count = sum(1 for value in summary_range if value in (None, ""))
    assert blank_count <= 10

    sales_sheet = sales["销售快报"]
    assert sales_sheet["A1"].value == "2026年6月25日 盈曦建北加油站销售日报"
    assert sales_sheet["A7"].value == "订单口径销售明细"
    assert sales_sheet["D8"].value == "前日订单销量/L"
    assert sales_sheet["D9"].value == "待导入历史"
    assert sales_sheet["F8"].value == "订单口径累计吨数/T"
    assert sales_sheet["F9"].value == "待导入历史"
    assert sales_sheet.max_column <= 8
    assert sales_sheet.freeze_panes is None
    assert sales_sheet["A8"].font.size >= 11

    shift_sheet = shift["油交接班表"]
    assert shift_sheet["A1"].value == "盈曦建北加油站 交接班表"
    assert shift_sheet["A4"].value == "油枪走字"
    classified_row = next(row for row in range(1, shift_sheet.max_row + 1) if str(shift_sheet.cell(row, 1).value or "").startswith("分类收款明细"))
    tank_section = next(row for row in range(1, shift_sheet.max_row + 1) if str(shift_sheet.cell(row, 1).value or "").startswith("现场实体油罐库存"))
    sign_section = next(row for row in range(1, shift_sheet.max_row + 1) if shift_sheet.cell(row, 1).value == "签字确认")
    assert classified_row < tank_section < sign_section
    tank_header = tank_section + 1
    assert [shift_sheet.cell(tank_header, column).value for column in range(1, 12)] == [
        "罐号", "品种", "接班油水总高", "接班水高", "接班净油升数", "原发进油升数",
        "库存调整/移库", "交班油水总高", "交班净油升数", "预计交班合计", "差异",
    ]
    assert shift_sheet.max_column <= 15
    assert shift_sheet["A5"].font.size >= 11


def test_shift_report_source_defines_entity_tank_and_reference_headers():
    source = (Path(__file__).parents[1] / "src" / "petrol_station_app" / "reports.py").read_text(encoding="utf-8")
    assert '"现场实体油罐库存（罐号与品种以站点设置为准）"' in source
    assert '"班报库存参考（系统按油品汇总槽位，并非现场实体罐号，不自动覆盖上表）"' not in source


def test_reports_have_roomier_cells_for_readability(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    payment = load_workbook(result["payment_detail"])["收款明细"]
    sales = load_workbook(result["sales_daily"])["销售快报"]
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    assert payment.row_dimensions[8].height >= 32
    assert payment.row_dimensions[9].height >= 34
    assert payment.row_dimensions[24].height >= 42
    assert payment["A8"].font.size >= 12
    assert payment["A9"].font.size >= 12
    assert payment.column_dimensions["A"].width >= 18
    assert payment.column_dimensions["J"].width >= 20

    assert sales.row_dimensions[8].height >= 32
    assert sales.row_dimensions[9].height >= 34
    assert sales["A8"].font.size >= 12
    assert sales.column_dimensions["H"].width >= 22

    assert shift.row_dimensions[5].height >= 32
    assert shift.row_dimensions[6].height >= 32
    warning_row = next(row for row in range(1, shift.max_row + 1) if shift.cell(row, 1).value == "异常提示") + 1
    assert shift.row_dimensions[warning_row].height >= 34
    assert shift["A5"].font.size >= 12
    assert shift.column_dimensions["C"].width >= 13
    assert shift.column_dimensions["J"].width >= 13


def test_sales_report_note_column_wraps_without_chart(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    sales = load_workbook(result["sales_daily"])["销售快报"]

    # 口径说明列：列宽 >= 40，单元格换行，行高足够
    assert sales.column_dimensions["H"].width >= 40
    note_cells = [sales.cell(row, 8) for row in range(9, 13) if sales.cell(row, 8).value]
    assert note_cells
    for cell in note_cells:
        assert cell.alignment.wrap_text is True
        assert cell.alignment.vertical == "center"
    assert all(sales.row_dimensions[row].height >= 34 for row in range(9, 13))

    # 已删除柱状图，报表更简洁
    assert len(sales._charts) == 0


def test_generated_reports_do_not_hide_rows_or_enable_filters(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    for path in result.values():
        report = load_workbook(path)
        for sheet in report.worksheets:
            assert sheet.freeze_panes is None
            assert sheet.auto_filter.ref is None
            hidden_rows = [index for index, dim in sheet.row_dimensions.items() if dim.hidden]
            assert hidden_rows == []


def test_shift_report_keeps_unentered_gun_and_tank_readings_pending(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    assert shift["C6"].value == "待录入"
    assert shift["D6"].value == "待录入"
    assert shift["E6"].value == "待录入"
    tank_section = next(row for row in range(1, shift.max_row + 1) if str(shift.cell(row, 1).value or "").startswith("现场实体油罐库存"))
    first_tank_row = tank_section + 2
    assert shift.cell(first_tank_row, 3).value == "待录入"
    assert shift.cell(first_tank_row, 11).value == "待录入"


def test_sales_report_keeps_order_volume_as_primary_when_shift_is_submitted(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    summary = build_dashboard_summary(workbook)
    shift_input = default_shift_input()
    shift_input["sales_history"] = {
        "previous_cumulative_tons_by_oil": {"92#": 100.0, "95#": 50.0},
    }
    shift_input["gun_rows"] = [
        {"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 160, "returned_liters": 10, "handover_status": "submitted"},
        {"oil": "95#", "gun_no": 13, "start_meter": 200, "end_meter": 260, "returned_liters": 5, "handover_status": "submitted"},
    ]

    result = generate_reports(workbook, shift_input, tmp_path)

    sales = load_workbook(result["sales_daily"])["销售快报"]
    assert sales["A3"].value == "订单销量(L)"
    assert sales["A4"].value == summary.total_volume_liters
    assert sales["B9"].value == summary.oil_breakdown[0]["volume"]
    assert sales["B10"].value == summary.oil_breakdown[1]["volume"]
    assert sales["G9"].value == 346
    assert sales["G10"].value == 163
    assert sales["H9"].value == "订单销量（销售主口径）"
    assert sales["B8"].value == "订单销量/L"


def test_sales_report_uses_provided_local_history_for_daily_comparison(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["sales_history"] = {
        "previous_by_oil": {"92#": 10000.0, "95#": 5600.0, "0#": 300.0},
        "previous_cumulative_tons_by_oil": {"92#": 100.0, "95#": 50.0, "0#": 2.0},
        "source": "本地订单业务日（预览）",
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    sales = load_workbook(result["sales_daily"])["销售快报"]

    assert sales["D9"].value == 10000.0
    assert sales["E9"].value == 53.66
    assert sales["F9"].value == 107.5402
    assert sales["D12"].value == 15900.0


def test_quick_detail_requires_shift_price_detail_when_missing(tmp_path):
    from petrol_station_app.models import OrderWorkbook

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    fuel = workbook.fuel.drop(columns=["本次优惠价(元/升)", "挂牌价(元/升)"])
    workbook = OrderWorkbook(
        path=workbook.path, fuel=fuel, recharge=workbook.recharge, store=workbook.store, sheet_names=workbook.sheet_names,
    )

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    detail = load_workbook(result["sales_daily"])["快报明细"]
    assert detail["A4"].value == "待录入"
    assert detail["B4"].value == "交接班单价明细"
    assert detail["H4"].value is None
    assert "人工补录单价明细" in detail["I4"].value


def test_quick_detail_uses_shift_price_detail_rows(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["sales_history"] = {
        "previous_cumulative_tons_by_oil": {"92#": 100.0, "95#": 50.0},
    }
    shift_input["price_detail_rows"] = [
        {
            "oil": "92#",
            "unit_price": 5.83,
            "today_volume": 1450.12,
            "previous_volume": 0,
            "traffic_count": 346,
            "cumulative_tons": 249.87,
        },
        {
            "oil": "95#",
            "unit_price": 6.42,
            "today_volume": 733.7,
            "previous_volume": 0,
            "traffic_count": 163,
            "cumulative_tons": 128.74,
        },
    ]

    result = generate_reports(workbook, shift_input, tmp_path)

    detail = load_workbook(result["sales_daily"])["快报明细"]
    assert detail["A4"].value == "92#"
    assert detail["B4"].value == 5.83
    assert detail["C4"].value == 1450.12
    assert detail["F4"].value == 1450.12
    assert detail["G4"].value == 346
    assert detail["H4"].value is None
    assert detail["A5"].value == "95#"
    assert detail["B5"].value == 6.42
    assert detail["C5"].value == 733.7
    assert detail["A6"].value == "合计"
    assert detail["C6"].value == 2183.82
    assert detail["G6"].value == 509
    assert detail["H6"].value == 151.6379


def test_payment_report_uses_explicit_non_oil_cash_supplement(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = {
        **default_shift_input(),
        "non_oil_supplement": {
            "cash_amount": 891.7,
            "payment_method": "现金",
            "note": "POS 班结补录",
        },
    }

    result = generate_reports(workbook, shift_input, tmp_path)
    payment = load_workbook(result["payment_detail"])["收款明细"]

    assert payment["E11"].value == 891.7
    assert payment["F11"].value == 891.7
    assert payment["K11"].value == "人工/POS补录"
    assert payment["B18"].value == 891.7


def _shift_report_input(**overrides):
    from dataclasses import asdict

    shift_input = default_shift_input()
    shift_input["shift_report"] = asdict(load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx"))
    shift_input.update(overrides)
    return shift_input


def test_shift_handover_uses_shift_report_meter_readings(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    # 班报泵码为 6 列一栏（品种/枪号/油价/接班字码/交班字码/走字数），22 枪两栏排布
    assert [shift.cell(5, col).value for col in range(1, 7)] == ["品种", "枪号", "油价", "接班字码", "交班字码", "走字数"]
    assert [shift.cell(6, col).value for col in range(1, 7)] == ["92#", 1, 7.93, 191707.65, 192014.43, 306.78]
    assert [shift.cell(6, col).value for col in range(7, 13)] == ["92#", 12, 7.93, 246394.92, 246792.11, 397.19]
    assert [shift.cell(7, col).value for col in range(7, 13)] == ["95#", 13, 8.38, 266781.54, 267345.64, 564.1]
    assert shift.cell(16, 7).value == "0#"
    assert shift.cell(16, 8).value == 22
    gun_numbers = [shift.cell(row, 2).value for row in range(6, 17)] + [shift.cell(row, 8).value for row in range(6, 17)]
    assert sorted(no for no in gun_numbers if no is not None) == list(range(1, 23))
    assert "06-25 08:00:04" in shift["H2"].value
    # 无漏传时异常提示维持默认文本
    warning_row = next(row for row in range(1, shift.max_row + 1) if shift.cell(row, 1).value == "异常提示") + 1
    assert "暂无阻断异常" in shift.cell(warning_row, 1).value


def test_shift_handover_marks_optional_measurements_and_warns_negative_system_inventory(tmp_path):
    from petrol_station_app.supplement_requirements import shift_report_tank_rows

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["tank_rows"] = shift_report_tank_rows(shift_input["shift_report"])

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"], data_only=True)["油交接班表"]

    tank_section = next(row for row in range(1, shift.max_row + 1) if str(shift.cell(row, 1).value or "").startswith("现场实体油罐库存"))
    first_tank = tank_section + 2
    assert shift.cell(first_tank, 3).value == "现场实测（可选）"
    assert shift.cell(first_tank, 4).value == "现场实测（可选）"
    assert shift.cell(first_tank, 5).value == -5392273.17
    assert shift.cell(first_tank, 6).value == 0
    assert shift.cell(first_tank, 7).value == 0
    assert shift.cell(first_tank, 8).value == "现场实测（可选）"
    assert shift.cell(first_tank, 9).value == -5403035.14
    warning_row = next(row for row in range(1, shift.max_row + 1) if shift.cell(row, 1).value == "异常提示") + 1
    assert "库存为负" in shift.cell(warning_row, 1).value


def test_shift_handover_flags_missed_volume_guns(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["shift_report"]["guns"][0]["missed_volume"] = 3.5

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    warning_row = next(row for row in range(1, shift.max_row + 1) if shift.cell(row, 1).value == "异常提示") + 1
    assert "1号枪漏传油量 3.5 升" in shift.cell(warning_row, 1).value


def test_shift_handover_falls_back_to_manual_gun_rows_without_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["gun_rows"][0].update({"start_meter": 100, "end_meter": 160})

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    assert [shift.cell(5, col).value for col in range(1, 6)] == ["品种", "枪号", "接班字码", "交班字码", "走字数"]
    assert [shift.cell(6, col).value for col in range(1, 6)] == ["92#", 1, 100, 160, 60]
    assert shift.max_column <= 15


def test_shift_handover_contains_classified_payment_and_tank_reference_sections(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input(
        return_oil_supplement={"rows": [{"oil": "92#", "liters": 10}]},
        payment_review_supplement={"fuel_cash": 100, "fuel_fuyou": 50},
    )
    shift_input["shift_report_tank_reference"] = shift_input["shift_report"]["tanks"]

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"], data_only=True)["油交接班表"]

    classified = next(row for row in range(1, shift.max_row + 1) if str(shift.cell(row, 1).value or "").startswith("分类收款明细"))
    assert shift.cell(classified + 1, 5).value == "分类升数/L"
    assert shift.cell(classified + 1, 11).value.startswith("分类金额/元")
    assert [shift.cell(classified + 2, col).value for col in range(5, 10)] == ["现金", "IC卡", "银行卡", "第三方", "其他/待核对"]
    assert [shift.cell(classified + 2, col).value for col in range(11, 16)] == ["现金", "IC卡", "银行卡", "第三方", "其他/待核对"]
    assert any("现金·富友人工对账" in str(shift.cell(row, 1).value or "") for row in range(1, shift.max_row + 1))

    entity = next(row for row in range(1, shift.max_row + 1) if str(shift.cell(row, 1).value or "").startswith("现场实体油罐库存"))
    assert entity > 0


def test_shift_handover_formats_large_numbers_and_quarantines_excel_errors(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["shift_report"]["guns"][0].update({
        "start_volume": 62_997_285.82,
        "end_volume": "63,001,234.56",
    })
    shift_input["shift_report"]["tanks"][0].update({
        "起始库存": -6_035_872.72,
        "截止库存": "-6,040,123.45",
    })
    shift_input["shift_report"]["tanks"][1].update({
        "起始库存": "#NAME?",
        "截止库存": "=A1+1",
    })
    shift_input["shift_report_tank_reference"] = shift_input["shift_report"]["tanks"]

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"], data_only=False)["油交接班表"]

    assert shift["D6"].value == 62_997_285.82
    assert shift["E6"].value == 63_001_234.56
    assert shift["D6"].number_format == "#,##0.00"
    assert shift["E6"].number_format == "#,##0.00"
    for column in ["C", "D", "E", "F", "J", "K"]:
        assert shift.column_dimensions[column].width >= 18

    assert not any(str(shift.cell(row, 1).value or "").startswith("班报库存参考") for row in range(1, shift.max_row + 1))

    warning_row = next(row for row in range(1, shift.max_row + 1) if shift.cell(row, 1).value == "异常提示") + 1
    warning = str(shift.cell(warning_row, 1).value)
    assert "#NAME?" not in warning
    assert "=A1+1" not in warning


def test_quick_detail_uses_shift_report_oil_sales(tmp_path):
    from petrol_station_app.models import OrderWorkbook

    # 班报油品销售只在独立资料参考页显示，不回填人工快报。
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    fuel = workbook.fuel.drop(columns=["本次优惠价(元/升)", "挂牌价(元/升)"])
    workbook = OrderWorkbook(
        path=workbook.path, fuel=fuel, recharge=workbook.recharge, store=workbook.store, sheet_names=workbook.sheet_names,
    )

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    manual = load_workbook(result["sales_daily"])["快报明细"]
    assert manual["A4"].value == "待录入"
    assert manual["C4"].value is None
    assert manual["G4"].value is None

    assert [detail.cell(3, col).value for col in range(1, 9)] == ["油品", "油机价", "合计升数/L", "吨数/T", "应收总额", "优惠总额", "实收总额", "口径说明"]
    assert [detail.cell(4, col).value for col in range(1, 8)] == ["92#", 7.93, 10761.97, 8.0715, 85326.97, 0.0, 85326.97]
    assert detail["A5"].value == "95#"
    assert detail["B5"].value == 8.38
    # 销量和应收都为 0 的未启用油品（-10#）被过滤，合计行随之上移
    assert detail["A7"].value == "合计"
    assert detail["C7"].value == 17124.09
    assert detail["E7"].value == 138343.4


def test_sales_report_shows_dual_volume_calibers_from_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["system_shift_report_basis"] = True

    result = generate_reports(workbook, shift_input, tmp_path)
    sales = load_workbook(result["sales_daily"])["销售快报"]

    assert sales["A18"].value == "销量口径对照（订单销量 / 泵码毛走字 / 泵码净销量）"
    assert [sales.cell(19, col).value for col in range(1, 9)] == ["油品", "泵码毛走字/L", "回罐修订/L", "泵码净销量/L", "订单销量/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"]
    assert sales["A20"].value == "0#"
    assert sales["B20"].value == 381.52
    assert sales["C20"].value == 0
    assert sales["D20"].value == 381.52
    assert sales["H20"].value == "系统班报口径，无额外回罐修订"
    assert sales["A21"].value == "92#"
    assert sales["B21"].value == 10761.97
    assert sales["F21"].value == round(10761.97 - sales["E21"].value, 2)
    assert sales["A23"].value == "合计"
    assert sales["B23"].value == 17124.09
    assert sales["D23"].value == 17124.09
    assert "销售日报主表固定使用订单销量" in sales["A16"].value
    assert "净差异 +1,008.41 L" in sales["A16"].value
    assert "不改写订单销量和销售额" in sales["A16"].value


def test_sales_report_net_volume_deducts_returned_supplement(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["gun_rows"][0]["returned_liters"] = 10  # 1 号枪（92#）回罐补录

    result = generate_reports(workbook, shift_input, tmp_path)
    sales = load_workbook(result["sales_daily"])["销售快报"]

    assert sales["A21"].value == "92#"
    assert sales["B21"].value == 10761.97
    assert sales["C21"].value == 10
    assert sales["D21"].value == 10751.97
    assert sales["H21"].value == "净销量=原始班报毛走字-回罐修订；来源：按枪回罐补录"
    assert sales["B23"].value == 17124.09
    assert sales["C23"].value == 10
    assert sales["D23"].value == 17114.09


def test_payment_report_writes_order_numbers_as_text(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    payment_sheet = load_workbook(result["payment_detail"])["收款明细"]
    order_cell = payment_sheet["A24"]
    assert isinstance(order_cell.value, str)
    assert order_cell.value
    assert order_cell.number_format == "@"


def test_payment_report_coerces_numeric_order_numbers_without_scientific_notation(tmp_path):
    import pandas as pd

    from petrol_station_app.models import OrderWorkbook

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    store = workbook.store.copy()
    store["订单号"] = [2.0202606286410805e19] * len(store)
    workbook = OrderWorkbook(
        path=workbook.path,
        fuel=workbook.fuel,
        recharge=workbook.recharge,
        store=store,
        sheet_names=workbook.sheet_names,
    )

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    payment_sheet = load_workbook(result["payment_detail"])["收款明细"]
    order_cell = payment_sheet["A24"]
    assert isinstance(order_cell.value, str)
    assert "E+" not in order_cell.value.upper()
    assert order_cell.value.isdigit()


def test_nearby_price_groups_use_full_span_instead_of_chaining():
    from petrol_station_app.report_calculations import nearby_price_groups

    assert nearby_price_groups([6.48, 6.49, 6.50, 6.53]) == [[6.48, 6.49, 6.50], [6.53]]
    assert nearby_price_groups([6.48, 6.50, 6.52]) == [[6.48, 6.50], [6.52]]


def test_quick_detail_auto_price_tiers_from_order_workbook(tmp_path):
    from petrol_station_app.analytics import build_dashboard_summary

    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(
        workbook,
        {**default_shift_input(), "station_name": "测试档位站-自动", "business_date": "2030-01-06"},
        tmp_path,
    )

    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    manual = load_workbook(result["sales_daily"])["快报明细"]
    assert manual["A4"].value == "待录入"
    assert manual["C4"].value is None
    assert manual["G4"].value is None
    assert [detail.cell(3, col).value for col in range(1, 10)] == [
        "项目", "单价", "今日销量/L", "吨数/T", "前日销量/L", "较前日增减", "订单数", "累计吨数", "口径说明",
    ]
    # 92# 最低档位销量 60.62 升；车流量按整个 92# 汇总并纵向合并。
    assert detail["A4"].value == "92#"
    assert detail["B4"].value == 5.93
    assert detail["C4"].value == 60.62
    assert detail["G4"].value == 346
    assert any(str(merged).startswith("G4:G") for merged in detail.merged_cells.ranges)
    assert detail["E4"].value == "待导入历史"
    assert detail["F4"].value == "待导入历史"
    assert detail["I4"].value == "订单明细·相近单价归并（≤0.02元）"
    # 合计行销量与经营摘要口径一致
    total_row = detail.max_row
    assert detail.cell(total_row, 1).value == "合计"
    assert detail.cell(total_row, 3).value == build_dashboard_summary(workbook).total_volume_liters


def test_quick_detail_previous_only_tier_stays_without_rolling_forward(tmp_path, monkeypatch):
    """今日为 0、前日有量的档位要保留；前前日独有档位不能滚入前日对比（防历史污染）。"""
    from petrol_station_app.models import OrderWorkbook
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2031, 3, 3))))

    station = "测试档位站-防污染"

    def tier_workbook(date: str, price: float, volume: float) -> OrderWorkbook:
        base = load_order_workbook(FIXTURES / "order_details.xlsx")
        fuel = base.fuel.copy()
        fuel = fuel[fuel["油号"].astype(str).str.contains("92")]
        fuel = fuel[(fuel["订单状态"] == "已支付") & (fuel["消单状态"] == "已消单")].copy()
        fuel["本次优惠价(元/升)"] = price
        fuel["油量(升)"] = volume / max(len(fuel), 1)
        fuel["订单号"] = [f"ORD-{date}-{price}-{index}" for index in range(len(fuel))]
        return OrderWorkbook(path=f"{date}.xlsx", fuel=fuel, recharge=base.recharge.iloc[0:0], store=base.store.iloc[0:0], sheet_names=["油品订单"])

    OrderImportWorkflowService().record("d1.xlsx", "anti-pollution-d1", tmp_path / "d1.xlsx", {"2031-03-01": tier_workbook("2031-03-01", 6.66, 50.0)}, station)
    OrderImportWorkflowService().record("d2.xlsx", "anti-pollution-d2", tmp_path / "d2.xlsx", {"2031-03-02": tier_workbook("2031-03-02", 6.77, 60.0)}, station)

    today = tier_workbook("2031-03-03", 6.88, 70.0)
    result = generate_reports(
        today,
        {**default_shift_input(), "station_name": station, "business_date": "2031-03-03", "price_tier_history": BusinessDayQueryService().fuel_price_tier_history(station)},
        tmp_path,
    )
    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    tiers = {detail.cell(row, 2).value: row for row in range(4, detail.max_row)}
    assert set(tiers) == {6.88, 6.77}, "只保留当日与上一有效业务日档位的并集"
    today_row = tiers[6.88]
    assert abs(detail.cell(today_row, 3).value - 70.0) < 0.01
    assert detail.cell(today_row, 5).value == 0  # 前日无 6.88 档
    assert abs(detail.cell(today_row, 6).value - 70.0) < 0.01
    prev_row = tiers[6.77]
    assert detail.cell(prev_row, 3).value == 0  # 今日为 0
    assert abs(detail.cell(prev_row, 5).value - 60.0) < 0.01  # 前日有量
    assert abs(detail.cell(prev_row, 6).value - -60.0) < 0.01
    # 前前日独有的 6.66 档不能滚到前日对比里
    assert 6.66 not in tiers

    # 把 day2 当作当天：前日应是 day1，6.66 显示为今日 0 档
    result = generate_reports(
        tier_workbook("2031-03-02", 6.77, 60.0),
        {**default_shift_input(), "station_name": station, "business_date": "2031-03-02", "price_tier_history": BusinessDayQueryService().fuel_price_tier_history(station)},
        tmp_path,
    )
    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    tiers = {detail.cell(row, 2).value: row for row in range(4, detail.max_row)}
    assert set(tiers) == {6.77, 6.66}
    prev_row = tiers[6.66]
    assert detail.cell(prev_row, 3).value == 0
    assert abs(detail.cell(prev_row, 5).value - 50.0) < 0.01
    assert abs(detail.cell(prev_row, 6).value - -50.0) < 0.01

    station = "测试档位站-历史"
    previous_workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    OrderImportWorkflowService().record("prev.xlsx", "tier-history-prev-1", tmp_path / "prev.xlsx", {"2030-02-09": previous_workbook}, station)

    today_workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    result = generate_reports(
        today_workbook,
        {**default_shift_input(), "station_name": station, "business_date": "2030-02-10", "price_tier_history": BusinessDayQueryService().fuel_price_tier_history(station)},
        tmp_path,
    )

    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    # 前一日同档位 92# 5.93 卖了 60.62 升，今日同量 → 增减 0
    assert detail["A4"].value == "92#"
    assert detail["B4"].value == 5.93
    assert detail["E4"].value == 60.62
    assert detail["F4"].value == 0
    # 累计吨数按客户表口径只在底部合计行展示一次。
    assert all(detail.cell(row, 8).value is None for row in range(4, detail.max_row))
    assert detail.cell(detail.max_row, 8).value is not None
    total_row = detail.max_row
    assert detail.cell(total_row, 5).value == 16115.68
    assert detail.cell(total_row, 9).value == "前日与累计按已导入历史计算"
    # 同一油品多个价档只展示一次整块车流量，合计不重复累计。
    oil_rows: dict[str, list[int]] = {}
    for row in range(4, total_row):
        oil_rows.setdefault(str(detail.cell(row, 1).value), []).append(row)
    for rows in oil_rows.values():
        assert detail.cell(rows[0], 7).value is not None
        assert all(detail.cell(row, 7).value is None for row in rows[1:])
        if len(rows) > 1:
            assert any(str(merged) == f"G{rows[0]}:G{rows[-1]}" for merged in detail.merged_cells.ranges)
    assert detail.cell(total_row, 7).value == sum(int(detail.cell(rows[0], 7).value or 0) for rows in oil_rows.values())


def test_quick_detail_previous_volume_requires_adjacent_previous_day(tmp_path, monkeypatch):
    """紧邻前一日未导入时，前日销量/增减为“待导入历史”，更早档位不渗入；累计吨数口径不变。"""
    from petrol_station_app.models import OrderWorkbook
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2031, 4, 7))))

    station = "测试档位站-隔日"

    def tier_workbook(date: str, price: float, volume: float) -> OrderWorkbook:
        base = load_order_workbook(FIXTURES / "order_details.xlsx")
        fuel = base.fuel.copy()
        fuel = fuel[fuel["油号"].astype(str).str.contains("92")]
        fuel = fuel[(fuel["订单状态"] == "已支付") & (fuel["消单状态"] == "已消单")].copy()
        fuel["本次优惠价(元/升)"] = price
        fuel["油量(升)"] = volume / max(len(fuel), 1)
        fuel["订单号"] = [f"ORD-{date}-{price}-{index}" for index in range(len(fuel))]
        return OrderWorkbook(path=f"{date}.xlsx", fuel=fuel, recharge=base.recharge.iloc[0:0], store=base.store.iloc[0:0], sheet_names=["油品订单"])

    OrderImportWorkflowService().record("g1.xlsx", "gap-history-1", tmp_path / "g1.xlsx", {"2031-04-01": tier_workbook("2031-04-01", 6.66, 50.0)}, station)
    OrderImportWorkflowService().record("g2.xlsx", "gap-history-2", tmp_path / "g2.xlsx", {"2031-04-05": tier_workbook("2031-04-05", 6.77, 60.0)}, station)

    # 当天 04-07，紧邻前一日 04-06 未导入 → 更早的 04-05 不得冒充前日
    result = generate_reports(
        tier_workbook("2031-04-07", 6.88, 70.0),
        {**default_shift_input(), "station_name": station, "business_date": "2031-04-07", "price_tier_history": BusinessDayQueryService().fuel_price_tier_history(station)},
        tmp_path,
    )
    detail = load_workbook(result["sales_daily"])["资料参考明细"]
    tiers = {detail.cell(row, 2).value: row for row in range(4, detail.max_row)}
    assert set(tiers) == {6.88}, "前日未导入，更早档位不得冒充前日渗入"
    assert detail["E4"].value == "待导入历史"
    assert detail["F4"].value == "待导入历史"
    # 累计吨数仍自本地最早业务日起算：04-01 50 + 04-05 60 + 当日 70 = 180 × 0.75 / 1000
    assert detail["H4"].value is None
    assert detail.cell(detail.max_row, 8).value == round(180 * 0.75 / 1000, 4)
