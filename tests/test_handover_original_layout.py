from openpyxl import Workbook, load_workbook
from petrol_station_app.handover_layout import write_customer_handover, layout_for_reference
from petrol_station_app.parser import load_order_workbook
from pathlib import Path


def context(count=1):
    return {'business_date':'2026-06-25','station_name':'隔离站','handover_leader':'交班甲','takeover_leader':'接班乙','cashier':'收银丙','bookkeeper':'记账丁',
        'gun_rows':[{'gun_no':i,'oil':'92#','start_meter':100,'end_meter':110} for i in range(1,23)],
        'tank_rows':[{'tank_no':1,'oil':'92#','opening_liters':100,'closing_liters':90}],
        'classified_sales_supplement':{'confirmed':True,'rows':[{'oil':'92#','unit_price':7,'walk_volume':10,'returned':0,'cash':2,'ic_card':8} for _ in range(count)]}}

def test_original_slots_and_financial_meaning_survive_overflow(tmp_path):
    order=load_order_workbook(Path(__file__).parent/'fixtures/order_details.xlsx')
    doc=Workbook();doc.remove(doc.active);write_customer_handover(doc,order,context(19))
    path=tmp_path/'handover.xlsx';doc.save(path);doc=load_workbook(path)
    assert len(doc.worksheets)==2
    for sheet in doc:
        assert [sheet.cell(44,c).value for c in [1,4,7,9]]==['交班班长：交班甲','接班班长：接班乙','收银员：收银丙','记账员：记账丁']
        assert [sheet.cell(3,c).value for c in range(1,11)]==['品种','枪号','接班字码','交班字码','走字数']*2
        assert sheet['J19'].value==14  # cash 2L * 7, not total receivable 70
        assert sheet['I19'].value==7 and sheet['F19'].value==8
        assert sheet.print_area.endswith('$A$1:$J$45')
        assert sheet.oddFooter.right.text == '参考预览（非正式）'
    assert doc.worksheets[0]['B4'].value==1 and doc.worksheets[0]['G4'].value==14
    assert sum(s.cell(37,2).value for s in doc)==190

def test_uploaded_original_signature_position_is_retained(tmp_path):
    order=load_order_workbook(Path(__file__).parent/'fixtures/order_details.xlsx')
    original=Workbook();original.remove(original.active);write_customer_handover(original,order,context())
    sheet=original.worksheets[0]
    # Build a second valid customer variant with one fewer price row.
    for merged in list(sheet.merged_cells.ranges):
        if merged.min_row==44:sheet.unmerge_cells(str(merged))
    sheet.delete_rows(36)
    file=tmp_path/'original.xlsx';original.save(file)
    assert layout_for_reference(file)['signature_row']==43
    out=Workbook();out.remove(out.active);values=context();values['handover_reference_path']=str(file)
    write_customer_handover(out,order,values)
    assert out.worksheets[0]['A43'].value=='交班班长：交班甲'
    assert out.worksheets[0]['A44'].value is None
