from pathlib import Path
import re
import zipfile

from openpyxl import load_workbook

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

    assert sales.sheetnames == ["销售快报", "快报明细"]
    assert payment.sheetnames == ["收款明细"]
    assert shift.sheetnames == ["油交接班表"]

    payment_sheet = payment["收款明细"]
    assert payment_sheet["A8"].value == "类别"
    assert payment_sheet["C9"].value == 104963.99
    assert payment_sheet["D9"].value == 104963.99
    assert payment_sheet["C10"].value == 62380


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
    assert payment_sheet.max_column <= 12
    assert payment_sheet["A3"].value == "油品销售"
    assert payment_sheet["A7"].value == "订单收款汇总"
    assert payment_sheet["A14"].value == "支付方式拆分"
    assert payment_sheet["A22"].value == "非油品/便利店明细"
    assert payment_sheet["B11"].value == 6
    assert payment_sheet["H11"].value == "积分/免单记录已列明"
    assert payment_sheet["B24"].value == "八连包纸抽"
    assert payment_sheet["D24"].value == "400积分"
    assert payment_sheet["B25"].value == "藏龙水"
    assert payment_sheet["D25"].value == "400积分"
    assert payment_sheet["A28"].value == "待补录数据"
    merged_ranges = {str(cell_range) for cell_range in payment_sheet.merged_cells.ranges}
    assert "C29:J29" in merged_ranges
    assert "C30:J30" in merged_ranges
    assert "C33:J33" in merged_ranges
    assert payment_sheet["C30"].alignment.wrap_text is True
    assert payment_sheet.row_dimensions[33].height >= 32
    assert payment_sheet["F9"].value == "待录入"
    assert payment_sheet["G9"].value == "待录入"
    assert payment_sheet["H9"].value == "需补录交接班"
    assert payment_sheet.freeze_panes is None
    assert payment_sheet.row_dimensions[1].height >= 34
    assert payment_sheet["A8"].font.size >= 11
    assert payment_sheet.column_dimensions["A"].width >= 14
    assert payment_sheet.column_dimensions["B"].width >= 14

    summary_range = [
        payment_sheet.cell(row=row, column=col).value
        for row in range(8, 12)
        for col in range(1, 9)
    ]
    blank_count = sum(1 for value in summary_range if value in (None, ""))
    assert blank_count <= 2

    sales_sheet = sales["销售快报"]
    assert sales_sheet["A1"].value == "2026年6月25日 盈曦建北加油站销售日报"
    assert sales_sheet["A7"].value == "油品销售明细"
    assert sales_sheet["D8"].value == "前日销量"
    assert sales_sheet["D9"].value == "待导入历史"
    assert sales_sheet["F8"].value == "累计吨数"
    assert sales_sheet["F9"].value == "待导入历史"
    assert sales_sheet.max_column <= 8
    assert sales_sheet.freeze_panes is None
    assert sales_sheet["A8"].font.size >= 11

    shift_sheet = shift["油交接班表"]
    assert shift_sheet["A1"].value == "盈曦建北加油站 交接班表"
    assert shift_sheet["A4"].value == "油枪走字"
    assert shift_sheet["A18"].value == "油罐库存"
    assert shift_sheet["A28"].value == "签字确认"
    assert shift_sheet["A19"].value == "罐号"
    assert shift_sheet["C19"].value == "接班油水总高"
    assert shift_sheet["D19"].value == "接班水高"
    assert shift_sheet["H19"].value == "交班油水总高"
    assert shift_sheet["I19"].value == "交班净油升数"
    assert [shift_sheet.cell(19, column).value for column in range(1, 11)] == [
        "罐号",
        "品种",
        "接班油水总高",
        "接班水高",
        "接班净油升数",
        "原发进油升数",
        "站内移库",
        "交班油水总高",
        "交班净油升数",
        "差异",
    ]
    assert shift_sheet.max_column <= 10
    assert shift_sheet["A5"].font.size >= 11


def test_shift_report_source_has_one_tank_header_definition():
    source = (Path(__file__).parents[1] / "src" / "petrol_station_app" / "reports.py").read_text(encoding="utf-8")
    assert source.count('_header_row(ws, 19, ["罐号", "品种", "') == 1
    assert '"接班油水总高", "接班水高", "接班净油升数", "原发进油升数", "站内移库", "交班油水总高", "交班净油升数", "差异"' in source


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
    assert payment.column_dimensions["H"].width >= 20

    assert sales.row_dimensions[8].height >= 32
    assert sales.row_dimensions[9].height >= 34
    assert sales["A8"].font.size >= 12
    assert sales.column_dimensions["H"].width >= 22

    assert shift.row_dimensions[5].height >= 32
    assert shift.row_dimensions[6].height >= 32
    assert shift.row_dimensions[27].height >= 44
    assert shift["A5"].font.size >= 12
    assert shift.column_dimensions["C"].width >= 16
    assert shift.column_dimensions["J"].width >= 16


def test_sales_report_note_column_wraps_and_chart_is_single_series(tmp_path):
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

    # 油品销量柱状图：单系列 + 分类轴 + 逐柱配色 + 数据标签 + 无图例
    assert len(sales._charts) == 1
    chart = sales._charts[0]
    assert chart.tagname == "barChart"
    assert chart.type == "col"
    assert len(chart.series) == 1
    assert chart.varyColors is True
    assert chart.legend is None
    assert chart.dataLabels is not None and chart.dataLabels.showVal is True
    assert chart.gapWidth == 60
    categories = chart.series[0].cat.numRef or chart.series[0].cat.strRef
    assert categories is not None
    assert chart.y_axis.title is None and chart.x_axis.title is None

    # 图表尺寸存放在 drawing 锚点上（EMU）：宽 >= 16cm、高 >= 8cm
    with zipfile.ZipFile(result["sales_daily"]) as archive:
        drawing_xml = next(
            archive.read(name).decode("utf-8")
            for name in archive.namelist()
            if name.startswith("xl/drawings/drawing") and name.endswith(".xml")
        )
    extent = re.search(r'<ext cx="(\d+)" cy="(\d+)"', drawing_xml)
    assert extent, drawing_xml[:400]
    assert int(extent.group(1)) >= 16 * 360000
    assert int(extent.group(2)) >= 8 * 360000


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
    assert shift["C20"].value == "待录入"
    assert shift["J20"].value == "待录入"


def test_sales_report_prefers_completed_shift_net_volume(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["gun_rows"] = [
        {"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 160, "returned_liters": 10, "handover_status": "submitted"},
        {"oil": "95#", "gun_no": 13, "start_meter": 200, "end_meter": 260, "returned_liters": 5, "handover_status": "submitted"},
    ]

    result = generate_reports(workbook, shift_input, tmp_path)

    sales = load_workbook(result["sales_daily"])["销售快报"]
    assert sales["A4"].value == 105
    assert sales["B9"].value == 50
    assert sales["B10"].value == 55
    assert sales["G9"].value == 346
    assert sales["G10"].value == 163
    assert sales["H9"].value == "交接班净销量口径"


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
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, default_shift_input(), tmp_path)

    detail = load_workbook(result["sales_daily"])["快报明细"]
    assert detail["A4"].value == "待录入"
    assert detail["B4"].value == "交接班单价明细"
    assert "不能直接复原客户快报明细" in detail["H4"].value


def test_quick_detail_uses_shift_price_detail_rows(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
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
    assert detail["H4"].value == 249.87
    assert detail["A5"].value == "95#"
    assert detail["B5"].value == 6.42
    assert detail["C5"].value == 733.7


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

    assert payment["C11"].value == 891.7
    assert payment["D11"].value == 891.7
    assert payment["H11"].value == "人工/POS补录"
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
    assert "06-25 08:00:04" in shift["F2"].value
    # 无漏传、无油罐数据时维持默认提示
    assert "暂无阻断异常" in shift["A27"].value


def test_shift_handover_flags_missed_volume_guns(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = _shift_report_input()
    shift_input["shift_report"]["guns"][0]["missed_volume"] = 3.5

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    assert "1号枪漏传油量 3.5 升" in shift["A27"].value


def test_shift_handover_falls_back_to_manual_gun_rows_without_shift_report(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")
    shift_input = default_shift_input()
    shift_input["gun_rows"][0].update({"start_meter": 100, "end_meter": 160})

    result = generate_reports(workbook, shift_input, tmp_path)
    shift = load_workbook(result["shift_handover"])["油交接班表"]

    assert [shift.cell(5, col).value for col in range(1, 6)] == ["品种", "枪号", "接班字码", "交班字码", "走字数"]
    assert [shift.cell(6, col).value for col in range(1, 6)] == ["92#", 1, 100, 160, 60]
    assert shift.max_column <= 10


def test_quick_detail_uses_shift_report_oil_sales(tmp_path):
    workbook = load_order_workbook(FIXTURES / "order_details.xlsx")

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    detail = load_workbook(result["sales_daily"])["快报明细"]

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

    result = generate_reports(workbook, _shift_report_input(), tmp_path)
    sales = load_workbook(result["sales_daily"])["销售快报"]

    assert sales["A18"].value == "销量口径对照（油机毛走字 / 净销量 / 订单口径）"
    assert [sales.cell(19, col).value for col in range(1, 9)] == ["油品", "油机毛走字/L", "回罐补录/L", "净销量/L", "订单口径/L", "差异(毛-订单)/L", "差异(净-订单)/L", "口径说明"]
    assert sales["A20"].value == "0#"
    assert sales["B20"].value == 381.52
    assert sales["C20"].value == "未补录"
    assert sales["D20"].value == 381.52
    assert sales["H20"].value == "回罐未补录，净销量=毛走字"
    assert sales["A21"].value == "92#"
    assert sales["B21"].value == 10761.97
    assert sales["F21"].value == round(10761.97 - sales["E21"].value, 2)
    assert sales["A23"].value == "合计"
    assert sales["B23"].value == 17124.09
    assert sales["D23"].value == 17124.09
    assert "口径对照" in sales["A16"].value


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
    assert sales["H21"].value == "净销量=毛走字-回罐补录"
    assert sales["B23"].value == 17124.09
    assert sales["C23"].value == 10
    assert sales["D23"].value == 17114.09
