from openpyxl import Workbook, load_workbook
from petrol_station_app.handover_layout import write_customer_handover, layout_for_reference
from petrol_station_app.parser import load_order_workbook
from pathlib import Path


def context(count=1):
    return {'business_date':'2026-06-25','station_name':'隔离站','handover_leader':'交班甲','takeover_leader':'接班乙','cashier':'收银丙','bookkeeper':'记账丁',
        'gun_rows':[{'gun_no':i,'oil':'92#','start_meter':100,'end_meter':110} for i in range(1,23)],
        'tank_rows':[{'tank_no':1,'oil':'92#','opening_liters':100,'closing_liters':90}],
        'classified_sales_supplement':{'confirmed':True,'rows':[{'oil':'92#','unit_price':7,'walk_volume':10,'returned':0,'cash':2,'ic_card':8} for _ in range(count)]}}

def test_dynamic_sections_keep_all_rows_and_one_signature(tmp_path):
    order=load_order_workbook(Path(__file__).parent/'fixtures/order_details.xlsx')
    values=context(24)
    values['tank_rows']=[{'tank_no':i+1,'oil':'92#','opening_liters':100+i,'closing_liters':90+i} for i in range(8)]
    doc=Workbook();doc.remove(doc.active)
    layout=write_customer_handover(doc,order,values)
    path=tmp_path/'handover.xlsx';doc.save(path);doc=load_workbook(path)
    assert doc.sheetnames==['油交接班表']
    ws=doc.active
    assert layout['total_row']==43 and layout['tank_header_row']==44 and layout['signature_row']==50
    assert [ws.cell(50,c).value for c in [1,4,7,9]]==['交班班长：交班甲','接班班长：接班乙','收银员：收银丙','记账员：记账丁']
    assert [ws.cell(3,c).value for c in range(1,11)]==['品种','枪号','接班字码','交班字码','走字数']*2
    assert ws['J42'].value==14 and ws['I42'].value==7 and ws['F42'].value==8
    assert ws['B43'].value==240
    assert [(ws.cell(i, 1).value, ws.cell(i, 2).value) for i in range(45, 50)] == [(1, '0#'), (1, '92#'), (2, '92#'), (3, '92#'), (4, '95#')]
    assert ws['B4'].value==1 and ws['G4'].value==14
    assert ws.print_area.endswith('$A$1:$M$51')
    assert ws.page_setup.fitToHeight==0
    assert ws.oddFooter.right.text=='参考预览（非正式）'


def test_uploaded_reference_retains_format_but_not_fixed_row_counts(tmp_path):
    order=load_order_workbook(Path(__file__).parent/'fixtures/order_details.xlsx')
    original=Workbook();original.remove(original.active)
    layout=write_customer_handover(original,order,context(17))
    original.active.column_dimensions['A'].width=11
    file=tmp_path/'original.xlsx';original.save(file)
    assert layout_for_reference(file)['signature_row']==layout['signature_row']
    out=Workbook();out.remove(out.active);values=context(2);values['handover_reference_path']=str(file)
    resized=write_customer_handover(out,order,values)
    assert resized['total_row']==21 and resized['signature_row']==28
    assert out.active['A28'].value=='交班班长：交班甲'
    assert out.active.column_dimensions['A'].width==11
    assert len(out.worksheets)==1


def test_more_than_twenty_six_guns_flow_before_dynamic_price_rows():
    order=load_order_workbook(Path(__file__).parent/'fixtures/order_details.xlsx')
    values=context(2);values['gun_rows']=[{'gun_no':i,'oil':'92#','start_meter':100,'end_meter':110} for i in range(1,31)]
    doc=Workbook();doc.remove(doc.active);layout=write_customer_handover(doc,order,values)
    assert len(doc.worksheets)==1
    assert layout['price_start_row']==21
    assert doc.active['B18'].value==15 and doc.active['G18'].value==30
    assert doc.active['J21'].value==14
