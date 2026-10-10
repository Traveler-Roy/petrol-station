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
    assert first.row_dimensions[40].height>=25
    assert first.row_breaks.brk[0].id==21
    assert all(c.comment is None for row in first for c in row)


def test_multiline_headings_and_signature_have_space_without_spilling():
    from petrol_station_app.customer_report_export import fit_cell_text
    from openpyxl.styles import Font
    wb=Workbook();ws=wb.active
    ws['A1']='截至前日累计吨数/T';ws['A1'].font=Font(name='宋体',size=12)
    ws.column_dimensions['A'].width=15;ws.row_dimensions[1].height=22
    ws['A2']='接班\\n油水总高';ws['A2'].font=Font(name='宋体',size=12)
    ws.row_dimensions[2].height=24
    ws['I4']='记账员：报表预览';ws.merge_cells('I4:M4')
    fit_cell_text(ws)
    assert ws.row_dimensions[1].height>=44
    assert ws.row_dimensions[2].height>=44
    assert ws['A2'].value=='接班\n油水总高'
    assert all(ws[address].alignment.wrap_text for address in ['A1','A2','I4'])


def test_system_other_placeholder_is_omitted_but_real_extra_channel_keeps_stable_id(station):
    facts=data();facts['confirmed']=False
    service=FinancialFactService()
    extra=service.save_channel(station,'extra-visible',{'label':'其他实际收款','kind':'receipt','active':True,'display_order':5,'keywords':[]},0,'新增实际渠道')
    facts['settlements'].append({'channel_id':'extra-visible','fuel_sales':'12','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'})
    service.save(station,'2026-09-30',facts,0,'报表原格保存')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    block=preview['payment']['customer_block']
    assert '其他／待核对' not in block['headers']
    assert 'other' not in block['channel_ids']
    index=block['channel_ids'].index('extra-visible')
    assert block['rows'][0][index]['value'] in ('12','12.00',12)
