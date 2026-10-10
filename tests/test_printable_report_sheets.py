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
    for i in range(5):
        assert int(cells[f'A{39+i}']['value'])==i+1
        assert cells[f'A{39+i}']['descriptor']['fact_target']['field']==f'tank.{i}.tank_no'
        assert cells[f'B{39+i}']['value']==tanks[i]['oil']


def test_saved_physical_readings_without_imported_shift_survive_preview_reload(station):
    from petrol_station_app.shift_workflow_service import ShiftWorkflowService
    tanks=[{'tank_no':i+1,'oil':oil,'closing_liters':100+i} for i,oil in enumerate(['0#','92#','0#','95#','92#'])]
    ShiftWorkflowService().save_draft('2026-09-30',{'gun_rows':[{'gun_no':1,'oil':'92#','start_meter':191707.65,'end_meter':192014.43}],'tank_rows':tanks},station,0,reason='原表读数')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')
    cells={c['address']:c for r in preview['printable_sheets']['handover'][0]['rows'] for c in r['cells']}
    assert Decimal(str(cells['C4']['value']))==Decimal('191707.65')
    assert Decimal(str(cells['I43']['value']))==104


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


def test_nineteenth_linked_row_creates_printable_continuation_without_repeating_totals(station):
    facts=data();facts['pumps']=[];facts['price_tiers']=[];facts['confirmed']=False
    for i in range(19):
        facts['pumps'].append(dict(oil='92#',report_row_id=str(i),gross_liters='10',returned_liters='0'))
        facts['price_tiers'].append(dict(oil='92#',report_row_id=str(i),unit_price='5',net_liters='10'))
    FinancialFactService().save(station,'2026-09-30',facts,0,'续页测试')
    sheets=BusinessDayApplicationService().report_preview(station,'2026-09-30')['printable_sheets']['handover']
    assert len(sheets)==2
    for sheet,expected in zip(sheets,(180,10)):
        assert sheet['print_area'].endswith('$A$1:$J$45')
        cells={c['address']:c for row in sheet['rows'] for c in row['cells']}
        assert Decimal(str(cells['B37']['value']))==expected and Decimal(str(cells['D37']['value']))==expected
    assert cells['C4']['value'] is None
