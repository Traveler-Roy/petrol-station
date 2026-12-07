"""Readonly comparisons must not silently become current-day business facts."""
from copy import deepcopy
from decimal import Decimal
from uuid import uuid4
import json
import hashlib

import pandas as pd
import pytest
from openpyxl import load_workbook

from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.database import connect
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.shift import default_shift_input
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.tank_opening_reference import opening_reference
from test_financial_fact_service import station, data

DAY='2026-09-30';PREVIOUS='2026-09-29'


def row(price,quantity,identity,**fields):
    return dict(oil='92#',unit_price=str(price),net_liters=None if quantity is None else str(quantity),report_tier_id=identity,**fields)


def save(station,day,rows=None,**fields):
    facts={**data(),'confirmed':False,**fields}
    fixed_receipts(facts)
    if rows is not None:facts['sales_price_rows']=rows
    return FinancialFactService().save(station,day,facts,0,'合成跨日比较')


def sheet(result,name):
    return next(s for values in result['printable_sheets'].values() for s in values if s['name']==name)


def cells(result,name):
    return {c['address']:c for r in sheet(result,name)['rows'] for c in r['cells']}


def preview(station,**fields):return BusinessDayApplicationService().report_preview(station,DAY,**fields)


def fixed_receipts(facts):
    labels={'cash':'现金','member':'本站会员卡消费'}
    for receipt in facts.get('settlements',[]):
        if receipt['channel_id'] in labels:
            receipt['channel_id']='legacy-'+hashlib.sha256(labels[receipt['channel_id']].encode()).hexdigest()[:20]


def recharge_cells(result):
    values=cells(result,'销售快报')
    row=next(cell['address'][1:] for cell in values.values() if cell['value']=='油充值金额')
    return {col:values[col+row] for col in 'BDE'}


def totals(result,name):
    sh=sheet(result,name);last=next(r for r in sh['rows'] if any(c['address'].startswith('A') and c['value']=='合计' for c in r['cells']))
    return {c['address'].rstrip('0123456789'):c for c in last['cells']}


def snapshots():
    with connect() as connection:
        return {name:[tuple(row) for row in connection.execute('SELECT * FROM '+name)] for name in
                ('financial_day_facts','business_fact_revisions','manual_supplements','shift_tank_readings')}


def test_previous_only_tier_is_readonly_and_restores_comparison_totals(station):
    save(station,PREVIOUS,[row(8,7,'old'),row(9,4,'same')])
    current=save(station,DAY,[row(9,10,'a'),row(10,5,'b')])
    before=snapshots();result=preview(station);sh=sheet(result,'快报明细')
    old=next(r for r in sh['rows'] if any(c['address'].startswith('B') and c['value']=='8' for c in r['cells']))
    values={c['address'][0]:c for c in old['cells']}
    assert old['action'] is None
    assert Decimal(str(values['C']['value']))==0 and Decimal(str(values['E']['value']))==7 and Decimal(str(values['F']['value']))==-7
    assert all('fact_target' not in values[col]['descriptor'] for col in 'ABCE')
    summed=totals(result,'快报明细')
    assert Decimal(summed['C']['value'])==15 and Decimal(summed['E']['value'])==11 and Decimal(summed['F']['value'])==4
    assert snapshots()==before
    assert FinancialFactService().view(station,DAY)['data']==current['data']


def test_previous_duplicate_prices_are_aggregated_once_in_reference_row(station):
    save(station,PREVIOUS,[row(8,3,'old-a'),row('8.00',4,'old-b')])
    save(station,DAY,[row(9,10,'today')])
    result=preview(station);sh=sheet(result,'快报明细')
    assert sum(any(c['descriptor'].get('comparison_only') for c in r['cells']) for r in sh['rows'])==1
    assert Decimal(totals(result,'快报明细')['E']['value'])==7


@pytest.mark.parametrize('manual,expected', [('absent','9'),('0','0'),(None,None),('5','5')])
def test_current_duplicate_prices_do_not_multiply_previous_total(station,manual,expected):
    save(station,PREVIOUS,[row(9,9,'old')]);rows=[row(9,4,'a'),row(9,6,'b')]
    if manual!='absent':rows[1]['report_previous_volume']=manual
    save(station,DAY,rows)
    value=totals(preview(station),'快报明细')['E']['value']
    assert value is None if expected is None else Decimal(value)==Decimal(expected)


def test_previous_reference_does_not_resurrect_current_explicit_empty_table(station):
    save(station,PREVIOUS,[row(8,7,'old')]);saved=save(station,DAY,[])
    result=preview(station);quick=cells(result,'快报明细')
    assert quick['C3']['value'] is None and quick['B3']['value'] is None
    assert FinancialFactService().view(station,DAY)['data']==saved['data']


def test_readonly_reference_does_not_spread_into_other_report_save(station):
    save(station,PREVIOUS,[row(8,7,'old')]);saved=save(station,DAY,[row(9,10,'today')])
    result=preview(station);draft=deepcopy(saved['data']);draft['payment_note']='本表备注'
    changed=FinancialFactService().save(station,DAY,draft,saved['revision'],'仅收款备注',report_scope='payment')
    assert changed['data']['sales_price_rows']==saved['data']['sales_price_rows']
    assert len(changed['data']['sales_price_rows'])==1
    assert Decimal(totals(result,'快报明细')['E']['value'])==7


def test_missing_previous_quantity_stays_blank_in_reference(station):
    save(station,PREVIOUS,[row(8,None,'old')]);save(station,DAY,[row(9,10,'today')])
    result=preview(station)
    old=next(r for r in sheet(result,'快报明细')['rows'] if any(c['descriptor'].get('comparison_only') for c in r['cells']))
    assert next(c['value'] for c in old['cells'] if c['address'].startswith('E')) is None


@pytest.mark.parametrize('principal,expected',[('700','700'),('0','0'),(None,None)])
def test_previous_recharge_is_known_principal_only_and_preserves_zero(station,principal,expected):
    facts=data();facts['confirmed']=False
    facts['settlements'][0].update(recharge_principal=principal,recharge_bonus='99')
    facts['settlements'][1]['recharge_principal']='123'
    prior=FinancialFactService().save(station,PREVIOUS,facts,0,'合成前日本金')
    current=save(station,DAY);before=snapshots();values=recharge_cells(preview(station))
    assert values['D']['value'] is None if expected is None else Decimal(values['D']['value'])==Decimal(expected)
    assert values['E']['value'] is None if expected is None else Decimal(values['E']['value'])==100-Decimal(expected)
    assert 'fact_target' not in values['D']['descriptor'] and values['E']['descriptor']['calculation']['refs']==[values['B']['address'],values['D']['address']]
    assert snapshots()==before
    assert FinancialFactService().view(station,PREVIOUS)['revision']==prior['revision']


def test_import_only_previous_recharge_uses_paid_principal_not_bonus_or_refund(station,tmp_path):
    rows=[{'订单号':identity,'支付时间':PREVIOUS+' 10:00:00','支付方式':'现金支付','应付金额':amount+20,
           '实付金额':amount,'优惠金额':20,'订单状态':status} for identity,amount,status in
          [('paid',600,'已支付'),('refunded',500,'已退款'),('cancelled',300,'已取消')]]
    wb=OrderWorkbook('synthetic-recharge.xlsx',pd.DataFrame(),pd.DataFrame(rows),pd.DataFrame(),[])
    OrderImportWorkflowService().record(wb.path,uuid4().hex,tmp_path/'synthetic-recharge.xlsx',{PREVIOUS:wb},station)
    assert confirmed_sales_history(station,DAY)['previous_recharge_principal']=='600'
    assert Decimal(recharge_cells(preview(station))['D']['value'])==600
    assert FinancialFactService().view(station,PREVIOUS)['data'] is None


def test_previous_recharge_does_not_skip_missing_day(station):
    save(station,'2026-09-28')
    assert recharge_cells(preview(station))['D']['value'] is None


def test_previous_recharge_is_not_taken_from_changed_source(station):
    from petrol_station_app.daily_price_service import DailyPriceService
    from test_daily_prices import set_order_method
    set_order_method(station);save(station,PREVIOUS)
    service=DailyPriceService();view=service.view(station,PREVIOUS)
    service.save(station,PREVIOUS,{'oils':[{'oil':'92#','prices':[],'listed_price':'9'}]},
                 view['revision'],view['financial_revision'],view['source_bindings'],False,'合成来源修订')
    assert recharge_cells(preview(station))['D']['value'] is None


def physical_rows():
    return [dict(tank_no=n,oil=oil,opening_total_height=99,opening_water_height=0,opening_liters=1000,
                 incoming_liters=77,transfer_liters=-2,closing_total_height=height,closing_liters=liters)
            for n,oil,height,liters in [(1,'0#',1183,5438),(1,'92#',2039,15265),(2,'92#',1774,22249),(3,'92#',1841,23183),(4,'95#',1882,23731)]]


def confirm_previous_tanks(station, rows):
    service = ShiftWorkflowService()
    saved = service.save_draft(PREVIOUS, {'tank_rows': rows}, station, 0, reason='前日读数')
    service.confirm_tank_closing(PREVIOUS, station, saved['revision'])


def test_actual_five_tank_layout_and_only_closing_values_carry_without_saving(station):
    rows=physical_rows();confirm_previous_tanks(station, rows)
    before=snapshots();current=preview(station)['tank_rows']
    assert [(r['tank_no'],r['oil']) for r in current]==[(r['tank_no'],r['oil']) for r in rows]
    for old,new in zip(rows,current):
        assert new['opening_total_height']==old['closing_total_height'] and new['opening_liters']==old['closing_liters']
        assert new['opening_water_height'] == 0
        assert all(new[field] is None for field in ['incoming_liters','transfer_liters','closing_total_height','closing_liters'])
    assert snapshots()==before


def test_first_gun_only_save_retains_five_tank_layout(station):
    rows=physical_rows();service=ShiftWorkflowService();confirm_previous_tanks(station, rows)
    saved=service.save_draft(DAY,{'gun_rows':[dict(gun_no=1,oil='92#',start_meter=0,end_meter=1)]},station,0,reason='合成先存枪')
    assert len(saved['tank_rows'])==5
    assert saved['tank_rows'][3]['opening_liters']==23183
    assert preview(station)['tank_rows']==saved['tank_rows']


@pytest.mark.parametrize('rows',[[],[dict(tank_no=7,oil='95#',opening_liters=0)],
                                    [dict(tank_no=7,oil='95#',opening_liters=None)]])
def test_saved_current_layout_empty_and_zero_keep_priority(station,rows):
    service=ShiftWorkflowService();service.save_draft(PREVIOUS,{'tank_rows':physical_rows()},station,0,reason='合成五罐')
    saved=service.save_draft(DAY,{'tank_rows':rows},station,0,reason='合成今日自定')
    shown=preview(station)['tank_rows']
    assert [(r['tank_no'],r['oil']) for r in shown]==[(r['tank_no'],r['oil']) for r in physical_rows()]
    assert all(r['opening_liters'] is None for r in shown)
    assert service.shift_queries.for_business_day(DAY,station,'shift')['tank_rows']==saved['tank_rows']


def test_explicit_new_template_does_not_inherit_old_oil_or_rows(station):
    confirm_previous_tanks(station, physical_rows())
    new=default_shift_input({'tank_map':[dict(tank_no=1,oil='95#'),dict(tank_no=4,oil='95#')]})['tank_rows']
    rows=opening_reference(new,station,DAY)
    assert len(rows)==2 and rows[0]['opening_liters'] is None and rows[1]['opening_liters']==23731


@pytest.mark.parametrize('cash,sales,expected',[('1101.02','1090','11.02'),('0','0','0'),('5','8','-3'),(None,'8',None),('5',None,None)])
def test_cash_difference_is_readonly_separate_from_notes_and_receipts(station,cash,sales,expected):
    facts={**data(),'confirmed':False,'payment_fuel_note':'用户原备注'};facts['settlements'][0]['fuel_sales']=sales
    fixed_receipts(facts)
    before=deepcopy(facts);result=preview(station,draft=facts,report_edits={'shift_cash':cash});values=cells(result,'班结收款明细')
    assert values['U4']['value'] is None if expected is None else Decimal(values['U4']['value'])==Decimal(expected)
    assert values['U8']['value']==values['U4']['value']
    assert 'fact_target' not in values['U4']['descriptor'] and values['U4']['descriptor']['allow_negative']
    assert values['T4']['value']=='用户原备注' and values['T4']['descriptor']['fact_target']['field']=='payment_fuel_note'
    assert values['U4']['descriptor']['calculation']['refs']==['S4','D4']
    assert facts==before


def test_all_comparison_outputs_and_cash_difference_match_excel(station):
    save(station,PREVIOUS,[row(8,7,'old')]);current=save(station,DAY,[row(9,10,'today')],payment_fuel_note='保留备注')
    ShiftWorkflowService().save_draft(DAY,{'cash_actual':91.02},station,0,reason='合成实点现金')
    before=snapshots();result=preview(station);generated=ReportApplicationService().generate(station,DAY,'preview',{},None)
    for output in generated['files']:
        book=load_workbook(output['path'],data_only=True)
        if output['type']=='sales_daily':
            fund=recharge_cells(result)
            assert Decimal(str(book['销售快报'][fund['D']['address']].value))==100 and Decimal(str(book['销售快报'][fund['E']['address']].value))==0
            total=totals(result,'快报明细');r=next(c['address'][1:] for c in cells(result,'快报明细').values() if c['value']=='合计')
            assert Decimal(str(book['快报明细']['E'+r].value))==Decimal(total['E']['value'])==7
        if output['type']=='payment_detail':
            ws=book['班结收款明细'];assert Decimal(str(ws['U4'].value))==Decimal('11.02') and ws['T4'].value=='保留备注'
            assert 'U2:U3' in {str(r) for r in ws.merged_cells.ranges}
            assert ws['U4'].number_format=='0.00'
        book.close()
    assert snapshots()==before and FinancialFactService().view(station,DAY)['data']==current['data']
