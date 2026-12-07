"""Saved-day carry-forward, independent sales history and explicit pump roles."""
from decimal import Decimal
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_pump_scope import active_pump_indices
from petrol_station_app.settlement_calculator import calculate_settlement
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from test_financial_fact_service import station, data

DAY='2026-09-30'

def preview(station):
    with TestClient(app) as client:
        response=client.get(f'/api/business-days/{DAY}/report-preview',headers={'X-Station':quote(station)})
        assert response.status_code==200,response.text
        return response.json()

def descriptors(result,group,name):
    sheet=next(sheet for sheet in result['printable_sheets'][group] if sheet['name']==name)
    return {cell['address']:cell['descriptor'] for row in sheet['rows'] for cell in row['cells']}

def linked_facts():
    facts=data();facts['confirmed']=False
    facts['pumps'][0]['report_row_id']='current'
    facts['price_tiers'][0]['report_row_id']='current'
    return facts

@pytest.mark.parametrize('old_quantity',['1455.86',None])
def test_unlinked_history_neither_adds_volume_nor_poison_missing_values(station,old_quantity):
    service=FinancialFactService();facts=linked_facts()
    facts['pumps'].append(dict(oil='92#',gross_liters=old_quantity,returned_liters='0'))
    saved=service.save(station,DAY,facts,0,'合成历史参考',system_update=True)
    result=preview(station);main=descriptors(result,'sales','销售快报')
    assert Decimal(main['B3']['value'])==10
    assert len(main['B3']['calculation']['refs'])==1
    after=service.view(station,DAY)
    assert after['revision']==saved['revision']
    assert after['data']['pumps']==saved['data']['pumps']
    assert after['data']['confirmed'] is False

def test_explicit_roles_preserve_other_oils_and_pure_legacy_meters():
    facts=linked_facts()
    facts['pumps'] += [dict(oil='92#',gross_liters='10',returned_liters='0'),dict(oil='95#',gross_liters='20',returned_liters='0')]
    assert active_pump_indices(facts)=={0,2}
    facts['price_tiers'][0].pop('report_row_id')
    assert active_pump_indices(facts)=={0,1,2}
    # Equal volumes are not a reason to drop a second explicitly linked row.
    facts=linked_facts();facts['pumps'].append({**facts['pumps'][0],'report_row_id':'second'})
    facts['price_tiers'].append({**facts['price_tiers'][0],'report_row_id':'second'})
    assert active_pump_indices(facts)=={0,1}
    # Mixed, still-visible legacy tiers do not justify excluding their meters.
    facts=linked_facts();facts['pumps'].append(dict(oil='92#',gross_liters='5',returned_liters='0'))
    facts['price_tiers'].append(dict(oil='92#',unit_price='9',net_liters='5'))
    assert active_pump_indices(facts)=={0,1}


def test_reading_legacy_roles_does_not_rewrite_the_original_json(station):
    import json
    from petrol_station_app.database import connect
    service=FinancialFactService();facts=linked_facts()
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    service.save(station,DAY,facts,0,'合成旧版格式',system_update=True)
    # Reconstruct the v3 representation without a reference-role flag.
    with connect() as connection:
        stored=connection.execute('SELECT business_day_id,payload_json FROM financial_day_facts').fetchone()
        value=json.loads(stored['payload_json']);value['pumps'][1].pop('report_reference_only',None)
        original=json.dumps(value)
        connection.execute('UPDATE financial_day_facts SET payload_json=? WHERE business_day_id=?',(original,stored['business_day_id']))
    assert service.view(station,DAY)['data']['pumps'][1]['report_reference_only'] is True
    with connect() as connection:
        assert connection.execute('SELECT payload_json FROM financial_day_facts').fetchone()[0]==original

def test_daily_oil_returns_are_subtracted_once_from_active_pumps():
    facts=linked_facts();facts.update(confirmed=True,return_oil_totals={'92#':'2'})
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    result=calculate_settlement(facts,[],{},order_count=1)
    assert result['oil_metrics']['92#']['net_liters']=='9'


def test_report_calculation_inputs_use_the_saved_return_total_once(station):
    facts=linked_facts();facts['return_oil_totals']={'92#':'2'}
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    FinancialFactService().save(station,DAY,facts,0,'合成回罐合计',system_update=True)
    result=preview(station);main=descriptors(result,'sales','销售快报')
    assert Decimal(main['B3']['value'])==9
    assert main['B3']['calculation']['operation']=='subtract'
    assert [Decimal(item['value']) for item in main['B3']['calculation_sources']]==[11,2]


def test_reference_role_survives_removing_last_link_and_cannot_resurrect_old_quantity(station):
    service=FinancialFactService();facts=linked_facts()
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    saved=service.save(station,DAY,facts,0,'合成旧参考',system_update=True)
    assert saved['data']['pumps'][1]['report_reference_only'] is True
    changed=saved['data'];changed['price_tiers']=[];changed['pumps']=changed['pumps'][1:]
    saved=service.save(station,DAY,changed,saved['revision'],'合成清空当前价档',report_scope='handover')
    assert active_pump_indices(saved['data'])==set()
    assert saved['data']['pumps'][0]['gross_liters']=='1455.86'


def test_reference_role_survives_price_regeneration(station):
    from petrol_station_app.daily_price_service import DailyPriceService
    from test_daily_prices import set_order_method
    set_order_method(station)
    service=FinancialFactService();facts=linked_facts()
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    service.save(station,DAY,facts,0,'合成价档前旧参考',system_update=True)
    prices=DailyPriceService();view=prices.view(station,DAY)
    prices.save(station,DAY,{'oils':[{'oil':'92#','prices':[],'listed_price':'10'}]},
                view['revision'],view['financial_revision'],view['source_bindings'],True,'合成重新生成价档')
    saved=service.view(station,DAY)
    assert active_pump_indices(saved['data'])=={0}
    assert saved['data']['pumps'][1]['report_reference_only'] is True


def test_legacy_index_only_added_rows_do_not_leave_empty_origin_records():
    import json
    from petrol_station_app.report_origin_document import recover_system_document
    base={'source':'合成','confirmed':True,'pumps':[],'settlements':[],
          'price_tiers':[dict(oil='92#',unit_price='10',net_liters='5'),dict(oil='92#',unit_price='10',net_liters='6')]}
    before={**base,'price_tiers':[]}
    restored=recover_system_document(base,[{'reason':'人工补录','payload_json':json.dumps({'before':before,'after':base,'system_update':False})}])
    assert restored['price_tiers']==[]

def test_saved_unconfirmed_previous_day_is_available_without_confirmation_write(station):
    service=FinancialFactService();facts=linked_facts()
    saved=service.save(station,'2026-09-29',facts,0,'合成已保存未确认',system_update=True)
    history=confirmed_sales_history(station,DAY)
    assert history['previous_by_oil']=={'92#':'10'}
    after=service.view(station,'2026-09-29')
    assert after['revision']==saved['revision'] and after['data']['confirmed'] is False
    assert confirmed_sales_history(station,'2026-10-02')['previous_by_oil']=={}

@pytest.mark.parametrize('manual,expected',[(False,'9'),(True,None)])
def test_previous_quick_uses_owned_sales_aggregates_duplicate_prices_and_respects_manual_blank(station,manual,expected):
    service=FinancialFactService();facts=linked_facts()
    facts['sales_price_rows']=[dict(oil='92#',unit_price='10',net_liters=liters,report_tier_id=identity)
                             for liters,identity in [('7','one'),('2','two')]]
    facts['price_tiers'][0]['net_liters']='10'
    service.save(station,'2026-09-29',facts,0,'合成独立前日销售',system_update=True)
    current=linked_facts();current['sales_price_rows']=[dict(oil='92#',unit_price='10',net_liters='10',report_tier_id='today')]
    if manual:current['sales_price_rows'][0]['report_previous_volume']=None
    service.save(station,DAY,current,0,'合成当前销售',system_update=True)
    detail=descriptors(preview(station),'sales','快报明细')
    assert detail['E3']['value']==expected
    assert service.view(station,'2026-09-29')['data']['sales_price_rows'][0]['net_liters']=='7'

def test_changed_prices_have_zero_for_absent_known_tier_but_keep_main_previous_total(station):
    service=FinancialFactService();facts=linked_facts()
    facts['sales_price_rows']=[dict(oil='92#',unit_price='8.38',net_liters='7',report_tier_id='prior')]
    service.save(station,'2026-09-29',facts,0,'合成昨日销售',system_update=True)
    current=linked_facts();current['sales_price_rows']=[dict(oil='92#',unit_price='9',net_liters='10',report_tier_id='today')]
    service.save(station,DAY,current,0,'合成今日新单价',system_update=True)
    result=preview(station)
    cells = descriptors(result,'sales','快报明细')
    previous = {Decimal(cells[f'B{r}']['value']): Decimal(cells[f'E{r}']['value']) for r in (3,4)}
    assert previous == {Decimal('8.38'): 7, Decimal('9'): 0}
    assert Decimal(descriptors(result,'sales','销售快报')['D3']['value'])==10

def test_imported_unsaved_previous_day_is_a_readonly_quantity_reference(station):
    assert Decimal(confirmed_sales_history(station,DAY)['previous_by_oil']['92#'])==10
    tiers = confirmed_sales_history(station,DAY)['previous_price_tiers']
    assert sum(Decimal(t['net_liters']) for t in tiers if t['oil']=='92#') == 10
    view = FinancialFactService().view(station,'2026-09-29')
    assert view['data'] is None and view['revision'] == 0


def test_saved_report_with_incomplete_meters_keeps_its_labelled_order_reference(station):
    service=FinancialFactService();facts=linked_facts();facts['pumps'][0]['gross_liters']=None
    service.save(station,'2026-09-29',facts,0,'合成已保存订单参考',system_update=True)
    history=confirmed_sales_history(station,DAY)
    assert Decimal(history['previous_by_oil']['92#'])==10
    assert service.view(station,'2026-09-29')['data']['pumps'][0]['gross_liters'] is None
    assert service.view(station,'2026-09-29')['data']['confirmed'] is False


def test_changed_source_is_not_used_as_valid_previous_history(station):
    from petrol_station_app.daily_price_service import DailyPriceService
    from test_daily_prices import set_order_method
    set_order_method(station)
    service=FinancialFactService();facts=linked_facts()
    service.save(station,'2026-09-29',facts,0,'合成已保存昨日',system_update=True)
    prices=DailyPriceService();current=prices.view(station,'2026-09-29')
    prices.save(station,'2026-09-29',{'oils':[{'oil':'92#','prices':[],'listed_price':'9'}]},
                current['revision'],current['financial_revision'],current['source_bindings'],False,'合成来源已改变')
    assert service.view(station,'2026-09-29')['source_binding_status']=='changed'
    assert confirmed_sales_history(station,DAY)['previous_by_oil']=={}


def test_generated_workbooks_use_active_pumps_and_keep_original_records(station,tmp_path):
    from openpyxl import load_workbook
    service=FinancialFactService();facts=linked_facts()
    facts['pumps'].append(dict(oil='92#',gross_liters='1455.86',returned_liters='0'))
    saved=service.save(station,DAY,facts,0,'合成导出旧记录边界',system_update=True)
    with TestClient(app) as client:
        headers={'X-Station':quote(station)}
        response=client.post('/api/reports/generate',headers=headers,json={'business_date':DAY,'mode':'preview'})
        assert response.status_code==200,response.text
        for file in response.json()['files']:
            output=tmp_path/file['filename'];download=client.get(file['download_url'],headers=headers)
            assert download.status_code==200;output.write_bytes(download.content)
            book=load_workbook(output,data_only=True)
            if file['type']=='sales_daily':assert Decimal(str(book['销售快报']['B3'].value))==10
            if file['type']=='shift_handover':
                sheet=book['油交接班表']
                total_row=next(row for row in sheet if row[0].value=='合计')
                assert Decimal(str(total_row[1].value))==11
            book.close()
    after=service.view(station,DAY)
    assert after['revision']==saved['revision'] and len(after['data']['pumps'])==2

@pytest.mark.parametrize('closing_height,closing_liters',[(1183,5488),(0,0),(None,None)])
def test_new_day_tank_opening_uses_previous_closing_and_reads_do_not_save(station,closing_height,closing_liters):
    from petrol_station_app.fixed_tank_report import fixed_tank_rows
    rows=fixed_tank_rows([])
    for row in rows:row.update(closing_total_height=0,closing_liters=0)
    rows[0].update(closing_total_height=closing_height,closing_liters=closing_liters)
    service=ShiftWorkflowService()
    saved=service.save_draft('2026-09-29',{'tank_rows':rows},station,0,reason='合成昨天交班')
    if closing_height is not None and closing_liters is not None:
        service.confirm_tank_closing('2026-09-29',station,saved['revision'])
    result=preview(station);tank=next(row for row in result['tank_rows'] if row['tank_no']==1)
    assert tank['opening_total_height']==closing_height and tank['opening_liters']==closing_liters
    assert ShiftWorkflowService().shift_queries.for_business_day(DAY,station,'shift') is None

@pytest.mark.parametrize('rows',[[],[dict(tank_no=1,oil='0#',opening_total_height=0,opening_liters=0)],
                                    [dict(tank_no=1,oil='0#',opening_total_height=None,opening_liters=None)]])
def test_saved_tank_values_and_deliberate_empty_snapshot_are_not_overwritten(station,rows):
    service=ShiftWorkflowService()
    service.save_draft('2026-09-29',{'tank_rows':[dict(tank_no=1,oil='0#',closing_total_height=1183,closing_liters=5488)]},station,0,reason='合成昨天')
    saved=service.save_draft(DAY,{'tank_rows':rows},station,0,reason='合成今天人工数据')
    shown = preview(station)['tank_rows']
    assert [(row['tank_no'], row['oil']) for row in shown] == [(1,'0#'),(1,'92#'),(2,'92#'),(3,'92#'),(4,'95#')]
    assert all(row['opening_water_height'] == 0 for row in shown)
    for item in shown:
        source = next((r for r in rows if (r['tank_no'],r['oil']) == (item['tank_no'],item['oil'])), {})
        for name in ('opening_total_height','opening_liters'):
            assert item[name] == source.get(name)
    assert service.shift_queries.for_business_day(DAY,station,'shift')['tank_rows'] == saved['tank_rows']

def test_explicit_new_tank_oil_does_not_match_by_number_only(station):
    from petrol_station_app.tank_opening_reference import opening_reference
    ShiftWorkflowService().save_draft('2026-09-29',{'tank_rows':[dict(tank_no=1,oil='92#',closing_liters=5488)]},station,0,reason='合成换油品')
    tank=opening_reference([dict(tank_no=1,oil='0#',opening_liters=None)],station,DAY)[0]
    assert tank['oil']=='0#' and tank['opening_liters'] is None


def test_first_gun_only_save_retains_carried_opening_and_later_saves_keep_manual_values(station):
    service=ShiftWorkflowService()
    from petrol_station_app.fixed_tank_report import fixed_tank_rows
    rows=fixed_tank_rows([])
    for row in rows:row.update(closing_total_height=0,closing_liters=0)
    rows[0].update(closing_total_height=1183,closing_liters=5488)
    previous=service.save_draft('2026-09-29',{'tank_rows':rows},station,0,reason='合成昨天')
    service.confirm_tank_closing('2026-09-29',station,previous['revision'])
    saved=service.save_draft(DAY,{'gun_rows':[dict(gun_no=1,oil='92#',start_meter=0,end_meter=10)]},station,0,reason='合成先保存油枪')
    tank=next(row for row in saved['tank_rows'] if row['tank_no']==1)
    assert tank['opening_liters']==5488 and tank['opening_total_height']==1183
    tank['opening_liters']=5400
    saved=service.save_draft(DAY,{'tank_rows':saved['tank_rows']},station,saved['revision'],reason='合成人工修正')
    saved=service.save_draft(DAY,{'gun_rows':[dict(gun_no=1,oil='92#',end_meter=11)]},station,saved['revision'],reason='合成再次保存油枪')
    assert next(row for row in saved['tank_rows'] if row['tank_no']==1)['opening_liters']==5400
