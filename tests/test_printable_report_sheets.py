from copy import deepcopy
from decimal import Decimal
from pathlib import Path
import pytest
from openpyxl import load_workbook
from petrol_station_app.settlement_calculator import canonical_facts, FinancialValidationError
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data


def test_transient_readings_accept_numeric_cash_and_keep_missing_without_mutation():
    from petrol_station_app.report_preview_edits import apply_preview_edits
    original={'cash_actual':None,'gun_rows':[{'gun_no':1,'start_meter':None,'end_meter':None}]}
    result=apply_preview_edits(original,{'shift_cash':789.64,'gun.1.start_meter':None,'gun.1.end_meter':0})
    assert result['cash_actual']=='789.64'
    assert result['return_oil_supplement']['cash_actual']=='789.64'
    assert result['gun_rows'][0]['start_meter'] is None
    assert result['gun_rows'][0]['end_meter']==0
    assert original['cash_actual'] is None and original['gun_rows'][0]['end_meter'] is None


def test_linked_row_derives_quantity_preserving_decimal_precision_and_missing():
    facts=data();facts['pumps'][0].update(report_row_id='r1',gross_liters='123.123456789012',returned_liters='1.000000000001')
    facts['price_tiers'][0].update(report_row_id='r1',net_liters='999')
    clean=canonical_facts(facts)
    assert clean['price_tiers'][0]['net_liters']=='122.123456789011'
    facts['pumps'][0]['returned_liters']=''
    assert canonical_facts(facts)['price_tiers'][0]['net_liters'] is None
    facts['pumps'][0]['returned_liters']='0'
    assert canonical_facts(facts)['price_tiers'][0]['net_liters']=='123.123456789012'
    facts['price_tiers'][0]['oil']='95#'
    with pytest.raises(FinancialValidationError):canonical_facts(facts)


def test_physical_tank_edit_bindings_keep_input_order_when_oils_are_interleaved(station):
    tanks=[{'tank_no':i+1,'oil':oil} for i,oil in enumerate(['0#','92#','0#','95#','92#'])]
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=data(),report_edits={'tank_rows':tanks})
    cells={c['address']:c for r in preview['printable_sheets']['handover'][0]['rows'] for c in r['cells']}
    rows=[r for r in preview['printable_sheets']['handover'][0]['rows'] if (r.get('action') or {}).get('group')=='legacy-tank']
    assert len(rows)==5
    for i,row in enumerate(rows):
        number=row['number']
        assert int(cells[f'A{number}']['value'])==i+1
        assert cells[f'A{number}']['descriptor']['fact_target']['field']==f'tank.{i}.tank_no'
        assert cells[f'B{number}']['value']==tanks[i]['oil']


def test_saved_physical_readings_without_imported_shift_survive_preview_reload(station):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    tanks=[{'tank_no':i+1,'oil':oil,'closing_liters':100+i} for i,oil in enumerate(['0#','92#','0#','95#','92#'])]
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[{'gun_no':1,'oil':'92#','start_meter':191707.65,'end_meter':192014.43}],'tank_rows':tanks},station,0,reason='原表读数')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    cells={c['address']:c for r in preview['printable_sheets']['handover'][0]['rows'] for c in r['cells']}
    assert Decimal(str(cells['C4']['value']))==Decimal('191707.65')
    closing=next(c for c in cells.values() if c['descriptor'].get('fact_target',{}).get('field')=='tank.4.closing_liters')
    assert Decimal(str(closing['value']))==104


def test_report_signature_supplement_edits_preview_and_export_without_rewriting_shift_actors(station):
    from petrol_station_app.manual_supplement_service import ManualSupplementService
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    service=ManualSupplementService()
    ShiftWorkflowService().save_draft('2026-09-30',{'tank_rows':[]},station,0,reason='保留交班草稿')
    service.save(station,'2026-09-30','return_oil',{'handover_person':'回罐交班人'},recorded_by='回罐记账人',reason='回罐记录')
    service.save(station,'2026-09-30','report_signatures',
        {'handover_leader':'','takeover_leader':'接班甲','cashier':'收银乙','bookkeeper':''},
        recorded_by='报表录入',reason='按交接班表核对签字栏')
    FinancialFactService().save(station,'2026-09-30',data(),0,'核对')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheet=preview['printable_sheets']['handover'][0]
    signature_row=sheet['screen_sections'][2]['start']+len([r for r in sheet['rows'] if (r.get('action') or {}).get('group')=='legacy-tank'])+1
    cells={c['address']:c for row in sheet['rows'] for c in row['cells']}
    expected={'A':('交班班长：',''),'D':('接班班长：接班甲','接班甲'),
              'G':('收银员：收银乙','收银乙'),'I':('记账员：','')}
    for col,(display,name) in expected.items():
        item=cells[f'{col}{signature_row}']
        assert item['value']==display
        assert item['descriptor']['value']==name
        assert item['descriptor']['display_prefix']==display.split('：')[0]+'：'
        assert item['descriptor']['fact_target']=={'group':'legacy','field':f'signature.{dict(A="handover_leader",D="takeover_leader",G="cashier",I="bookkeeper")[col]}'}
    assert sheet['rows'][-1]['number']==signature_row
    assert sheet['print_area'].endswith(f'$M${signature_row}')
    assert preview['shift_revision']==1
    temporary=BusinessDayApplicationService().report_preview(station,'2026-09-30',
        report_edits={'signature.handover_leader':'临时交班','signature.bookkeeper':'临时记账'})
    temporary_cells={c['address']:c for row in temporary['printable_sheets']['handover'][0]['rows'] for c in row['cells']}
    assert temporary_cells[f'A{signature_row}']['value']=='交班班长：临时交班'
    assert temporary_cells[f'I{signature_row}']['value']=='记账员：临时记账'
    reloaded=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    assert next(c['value'] for row in reloaded['printable_sheets']['handover'][0]['rows'] for c in row['cells'] if c['address']==f'A{signature_row}')=='交班班长：'
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    report=next(item for item in generated['files'] if item['type']=='shift_handover')
    book=load_workbook(report['path'],data_only=True)
    assert [book.active[f'{col}{signature_row}'].value for col in expected]==[item[0] for item in expected.values()]
    book.close()


def test_unlinked_pump_facts_do_not_append_a_second_table_after_signatures(station):
    facts=data()
    assert facts['pumps'][0].get('report_row_id') is None
    FinancialFactService().save(station,'2026-09-30',facts,0,'保留原始走字事实')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    sheet=preview['printable_sheets']['handover'][0]
    signature=next(row['number'] for row in sheet['rows'] if any(str(c['value']).startswith('交班班长：') for c in row['cells']))
    assert sheet['rows'][-1]['number']==signature
    assert sheet['print_area'].endswith(f'$M${signature}')
    assert all((row.get('action') or {}).get('group')!='pumps' for row in sheet['rows'])
    assert FinancialFactService().view(station,'2026-09-30')['data']['pumps']==facts['pumps']


def test_same_named_channels_keep_distinct_cells_and_bindings(station):
    service=FinancialFactService()
    for identifier in ('cash','same-name'):
        before=next((c for c in service.view(station,'2026-09-30')['channels'] if c['channel_id']==identifier),None)
        service.save_channel(station,identifier,{'label':'现金','kind':'receipt','active':True,'display_order':20,'keywords':[]},before['revision'] if before else 0,'同名渠道隔离核对')
    facts=data();facts['settlements'].append(dict(channel_id='same-name',fuel_sales='7',non_oil_sales='0',recharge_principal='0',recharge_bonus='0'))
    service.save(station,'2026-09-30',facts,0,'核对')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    cells=[c for sheet in preview['printable_sheets']['payment'] for row in sheet['rows'] for c in row['cells'] if c['descriptor'].get('fact_target',{}).get('field')=='fuel_sales']
    values={c['descriptor']['fact_target']['channel_id']:str(c['value']) for c in cells}
    assert values['cash']=='80' and values['same-name']=='7'
    assert len({c['address'] for c in cells})==len(cells)


def test_all_main_sheet_cells_merges_and_print_areas_equal_download(station):
    from petrol_station_app.manual_supplement_service import ManualSupplementService
    ManualSupplementService().save(station,'2026-09-30','return_oil',{'cash_actual':789.64},expected_revision=0,reason='交班现金原格保存')
    FinancialFactService().save(station,'2026-09-30',data(),0,'核对')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    cash=lambda result:next(c['value'] for r in result['printable_sheets']['payment'][0]['rows'] for c in r['cells'] if c['address']=='S4')
    assert Decimal(str(cash(preview)))==Decimal('789.64')
    draft=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=data(),report_edits={'shift_cash':0})
    assert Decimal(str(cash(draft)))==0
    assert Decimal(str(cash(BusinessDayApplicationService().report_preview(station,'2026-09-30'))))==Decimal('789.64')
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    keys={'sales_daily':'sales','payment_detail':'payment','shift_handover':'handover'}
    for item in generated['files']:
        book=load_workbook(Path(item['path']),data_only=True)
        for sheet in preview['printable_sheets'][keys[item['type']]]:
            if sheet.get('editing_only'):
                continue
            ws=book[sheet['name']]
            assert str(ws.print_area)==sheet['print_area']
            assert ws.page_setup.orientation==sheet['orientation']
            for row in sheet['rows']:
                for c in row['cells']:
                    actual=ws[c['address']].value;expected=c['value']
                    if isinstance(actual,(int,float,Decimal)) and expected is not None:
                        assert Decimal(str(actual))==Decimal(str(expected)),(sheet['name'],c['address'])
                    elif hasattr(actual,'strftime'):
                        assert actual.strftime('%Y年%m月%d日')==expected
                    else: assert actual==expected,(sheet['name'],c['address'],actual,expected)
                    if c['rowspan']>1 or c['colspan']>1:
                        assert any(r.min_row==row['number'] and r.min_col==ws[c['address']].column and r.max_row-r.min_row+1==c['rowspan'] and r.max_col-r.min_col+1==c['colspan'] for r in ws.merged_cells.ranges)
        book.close()


def test_screen_number_format_matches_excel_without_binary_rounding_or_precision_loss():
    from openpyxl import Workbook
    from petrol_station_app.printable_report_sheets import base, put, serialize
    from petrol_station_app.confirmed_report_models import cell
    ws=Workbook().active;base(ws,'=UNTRUSTED()',2,3)
    put(ws,'A2',cell('0.105',format='money'))
    put(ws,'B2',cell('9999999999999.999999999999',format='money'))
    values={c['address']:c for row in serialize(ws)['rows'] for c in row['cells']}
    assert values['A2']['display']=='0.11'
    assert values['B2']['display']=='9999999999999.999999999999'
    assert ws['A1'].data_type=='s'


@pytest.mark.parametrize('tier_count,tank_count',[(0,0),(1,1),(14,4),(18,5),(19,6),(24,8),(50,12)])
def test_dynamic_handover_counts_survive_save_reload_and_export(station,tier_count,tank_count):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    facts=data();facts.update(pumps=[],price_tiers=[],confirmed=False)
    for i in range(tier_count):
        facts['pumps'].append(dict(oil='92#',report_row_id=str(i),gross_liters='10',returned_liters='0'))
        facts['price_tiers'].append(dict(oil='92#',report_row_id=str(i),unit_price='5',net_liters='10',report_channels={'cash':'10'}))
    tanks=[dict(tank_no=i+1,oil='92#',closing_liters=100+i) for i in range(tank_count)]
    service=BusinessDayApplicationService()
    draft=service.report_preview(station,'2026-09-30',draft=facts,report_edits={'tank_rows':tanks})
    FinancialFactService().save(station,'2026-09-30',facts,0,'动态行数测试')
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[],'tank_rows':tanks},station,0,reason='动态行数测试')
    reloaded=service.report_preview(station,'2026-09-30')
    for preview in (draft,reloaded):
        sheets=preview['printable_sheets']['handover']
        assert len(sheets)==1
        sheet=sheets[0];rows=sheet['rows'];cells={c['address']:c for r in rows for c in r['cells']}
        prices=[r for r in rows if (r.get('action') or {}).get('group')=='price_tiers']
        stocks=[r for r in rows if (r.get('action') or {}).get('group')=='legacy-tank']
        assert len(prices)==max(1,tier_count) and len(stocks)==max(1,tank_count)
        assert [r['action']['index'] for r in prices]==(list(range(tier_count)) or [-1])
        assert [r['action']['index'] for r in stocks]==(list(range(tank_count)) or [-1])
        total=19+max(1,tier_count);signature=total+2+max(1,tank_count)
        assert cells[f'A{total}']['value']=='合计'
        assert str(cells[f'A{signature}']['value']).startswith('交班班长：')
        if tier_count:
            assert Decimal(str(cells[f'B{total}']['value']))==tier_count*10
            assert Decimal(str(cells[f'D{total}']['value']))==tier_count*10
            assert Decimal(str(cells[f'J{total}']['value']))==tier_count*50
        assert sum(c['value']=='交接班表' for c in cells.values())==1
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    file=next(f for f in generated['files'] if f['type']=='shift_handover')
    book=load_workbook(file['path']);ws=book.active
    assert book.sheetnames==['油交接班表'] and ws.page_setup.fitToHeight==0
    for row in sheet['rows']:
        for c in row['cells']:
            actual=ws[c['address']].value
            if isinstance(actual,(int,float,Decimal)) and c['value'] is not None:
                assert Decimal(str(actual))==Decimal(str(c['value']))
            elif not hasattr(actual,'strftime'):
                assert actual==c['value'],c['address']
    book.close()


def test_ordered_tank_draft_wins_over_stale_cell_indexes_after_insertion():
    from petrol_station_app.report_preview_edits import apply_preview_edits
    rows=[{'tank_no':1,'closing_liters':100},{'tank_no':9,'closing_liters':900},{'tank_no':2,'closing_liters':250}]
    result=apply_preview_edits({}, {'tank_rows':rows,'tank.1.closing_liters':250})
    assert result['tank_rows']==rows


def test_new_empty_tier_does_not_replace_table_total_with_order_reference(station):
    facts=data();facts.update(confirmed=False,pumps=[{'oil':'92#','report_row_id':'a','gross_liters':'100','returned_liters':'0'}, {'oil':'92#','report_row_id':'b','gross_liters':'','returned_liters':''}],price_tiers=[{'oil':'92#','report_row_id':'a','unit_price':'5','net_liters':'100'}, {'oil':'92#','report_row_id':'b','unit_price':'','net_liters':''}])
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)
    cells={c['address']:c for row in preview['printable_sheets']['handover'][0]['rows'] for c in row['cells']}
    assert Decimal(str(cells['D21']['value']))==100
    assert cells['D21']['descriptor']['partial']
    assert cells['D21']['descriptor']['missing_count']==2
    facts['pumps'][1].update(gross_liters='25',returned_liters='5')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)
    cells={c['address']:c for row in preview['printable_sheets']['handover'][0]['rows'] for c in row['cells']}
    assert Decimal(str(cells['D21']['value']))==120


def test_saved_empty_tanks_are_not_recreated_from_configuration_with_shift_report(station):
    from petrol_station_app.report_service import assemble_report_input
    context=assemble_report_input('2026-09-30',station,'preview',None,{'tank_rows':[]},{'guns':[],'tanks':[]}, {}, [])
    assert context['tank_rows']==[]
