from pathlib import Path
from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from petrol_station_app.customer_report_export import customer_workbook, readable_sheet
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from test_financial_fact_service import station, data


def test_downloads_contain_only_customer_sheets_without_comment_markers(station):
    facts = data(); facts['confirmed'] = False
    FinancialFactService().save(station, '2026-09-30', facts, 0, '报表原格保存')
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30')
    # Evidence is still available for editing, but explicitly excluded from export.
    assert any(s['name']=='优惠核对明细' and s['editing_only'] for s in preview['printable_sheets']['payment'])
    result = ReportApplicationService().generate(station, '2026-09-30', 'formal', {}, None)
    expected = {'sales_daily':['销售快报','快报明细'], 'payment_detail':['班结收款明细'], 'shift_handover':['油交接班表']}
    for item in result['files']:
        wb=load_workbook(Path(item['path']))
        assert wb.sheetnames == expected[item['type']]
        assert all(c.comment is None for ws in wb for row in ws for c in row)
        assert all(ws.page_setup.fitToHeight == 0 for ws in wb)
        if item['type']=='shift_handover':
            ws=wb.active
            assert ws.page_setup.orientation=='landscape'
            assert ws['B19'].font.sz>=12
            assert ws.row_dimensions[19].height>=24
            assert ws.sheet_view.zoomScale==125
            assert ws.column_dimensions['C'].width>=14
            assert ws.column_dimensions['D'].width>=14
        wb.close()


def test_handover_continuations_keep_all_values_merges_and_page_breaks_in_one_tab():
    wb=Workbook();wb.active.title='油交接班表';first=wb.active
    first['A1']='主表';first.merge_cells('A1:M1');first['B19']=11
    second=wb.create_sheet('油交接班续页2');second['A1']='续页';second.merge_cells('A1:M1');second['B19']=22
    second['B19'].comment=Comment('source','system');second.row_dimensions[19].height=25
    second['A44']='交班班长：续页签字'
    wb.create_sheet('确认财务汇总')
    readable_sheet(first,'shift_handover');readable_sheet(second,'shift_handover')
    customer_workbook(wb,'shift_handover')
    assert wb.sheetnames==['油交接班表']
    assert first['B19'].value==11 and first['B40'].value==22
    assert first['A65'].value=='交班班长：续页签字'
    assert 'A22:M22' in [str(m) for m in first.merged_cells.ranges]
    assert first.row_dimensions[40].height==25
    assert first.row_breaks.brk[0].id==21
    assert all(c.comment is None for row in first for c in row)
