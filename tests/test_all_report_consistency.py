from copy import deepcopy
from decimal import Decimal
import json
from pathlib import Path

from openpyxl import load_workbook
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_application_service import ReportApplicationService
from petrol_station_app.report_origin_document import recover_system_document
from test_financial_fact_service import station, data
from test_handover_review import prepare_cash
from test_daily_returns import confirm


def sheet(preview,report,name=None):
    return next(s for s in preview['printable_sheets'][report] if name is None or s['name']==name)


def cells(s):
    return {**{c['address']:c['descriptor'] for r in s['rows'] for c in r['cells']},**s.get('calculation_inputs',{})}


def test_sales_quantity_tons_cumulative_and_traffic_link_and_keep_origins_after_save(station):
    facts=data();facts['pumps'][0]['report_row_id']='row1';facts['price_tiers'][0]['report_row_id']='row1'
    financial=FinancialFactService();financial.save(station,'2026-09-30',facts,0,'合成核对')
    saved=financial.view(station,'2026-09-30');draft=deepcopy(saved['data'])
    draft['pumps'][0]['gross_liters']='21';draft['cumulative_before_92']='100';draft['traffic_92']='9'
    service=BusinessDayApplicationService();trial=service.report_preview(station,'2026-09-30',draft=draft)
    main=cells(sheet(trial,'sales','销售快报'));detail=cells(sheet(trial,'sales','快报明细'))
    assert Decimal(main['B3']['value'])==20
    assert Decimal(main['C3']['value'])==Decimal('.015')
    assert Decimal(main['G3']['value'])==Decimal('100.015')
    assert main['G3']['calculated_origin'] is None
    assert Decimal(detail['C3']['value'])==10  # Sales draft is independent of pump edits.
    assert Decimal(main['F3']['value'])==9
    assert main['F3']['edit_origin']!=main['F3']['value']
    assert any(d.get('change_label')=='销售快报 · 车流量合计' and Decimal(d['value'])==9 for d in main.values())
    financial.save(station,'2026-09-30',draft,saved['revision'],'原格调整销量和累计基数')
    after=cells(sheet(service.report_preview(station,'2026-09-30'),'sales','销售快报'))
    for address in ('B3','C3','G3'):
        assert after[address]['value']==main[address]['value']
        assert after[address]['calculated_origin']==main[address]['calculated_origin']
    assert saved['data']['pumps'][0]['gross_liters']=='11'


def test_payment_details_rows_columns_and_differences_allow_unused_blanks(station):
    financial=FinancialFactService();financial.save(station,'2026-09-30',data(),0,'合成核对')
    saved=financial.view(station,'2026-09-30');draft=deepcopy(saved['data'])
    draft['settlements'][0]['fuel_sales']='70';draft['settlements'][0]['recharge_principal']='110'
    service=BusinessDayApplicationService();trial=service.report_preview(station,'2026-09-30',draft=draft)
    pay=sheet(trial,'payment');current=cells(pay)
    assert Decimal(current['P4']['value'])==90
    assert Decimal(current['C4']['value'])==100  # Independent paid-order amount.
    assert Decimal(current['Q4']['value'])==10
    assert Decimal(current['P5']['value'])==130
    assert Decimal(current['C5']['value'])==130 and current['C5']['automatic_default']
    assert Decimal(current['Q5']['value'])==0
    assert Decimal(current['P8']['value'])==220
    assert any(c['status']=='mismatch' and c['label'].startswith('油品销售') for c in pay['checks'])
    column=next(c['address'].rstrip('0123456789') for row in pay['rows'] for c in row['cells'] if c['descriptor'].get('fact_target')=={'group':'settlements','field':'fuel_sales','channel_id':'cash'})
    draft['settlements'][0]['non_oil_sales']=None
    draft['payment_non_oil_receivable']='0'
    pending=cells(sheet(service.report_preview(station,'2026-09-30',draft=draft),'payment'))
    assert Decimal(pending[column+'8']['value'])==180
    assert not pending[column+'8'].get('partial')
    assert Decimal(pending['Q6']['value'])==0
    assert pending[column+'6']['value'] is None
    financial.save(station,'2026-09-30',draft,saved['revision'],'保存收款缺项草稿')
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    book=load_workbook(next(f['path'] for f in generated['files'] if f['type']=='payment_detail'),data_only=True)
    output=book['班结收款明细'][column+'8']
    assert output.value==180 and '*' not in output.number_format
    assert '缺项未计入' not in (book['班结收款明细'].oddFooter.left.text or '')
    book.close()
    reloaded=cells(sheet(service.report_preview(station,'2026-09-30'),'payment'))
    assert reloaded['P4']['calculated_origin']==current['P4']['calculated_origin']


def test_original_gun_and_tank_tables_keep_edits_without_extra_summary_cards(station):
    prepare_cash(station);confirm(station,'2.5')
    from petrol_station_app import database
    from test_daily_returns import shift
    shift(station)
    with database.connect() as connection:
        connection.execute('UPDATE shift_report_imports SET gun_payload_json=?', (json.dumps({'guns':[{'gun_no':1,'oil':'92#','price':11,'start_volume':100,'end_volume':111}]}),))
    from petrol_station_app.fixed_tank_report import fixed_tank_rows
    tanks = fixed_tank_rows([])
    for index, tank in enumerate(tanks[:2]):
        tank.update(opening_liters='200', incoming_liters='15', transfer_liters='-2.5',
                    closing_liters='210', opening_total_height=str(100 + index))
    service=BusinessDayApplicationService()
    result=service.report_preview(station,'2026-09-30',report_edits={'tank_rows':tanks,'gun.1.end_meter':112})
    handover=sheet(result,'handover');current=cells(handover)
    assert Decimal(current['E4']['value'])==12
    assert Decimal(current['E4']['calculated_origin'])==11
    assert handover['review_outputs']==[]
    assert not any(k.startswith(('@guns:','@tanks:','@tank-order-sales:')) for k in current)
    for index in range(2):
        opening=next(d for d in current.values() if d.get('fact_target',{}).get('field')==f'tank.{index}.opening_liters')
        assert Decimal(str(opening['value']))==200
    tanks[1]['closing_liters']=None
    missing=cells(sheet(service.report_preview(station,'2026-09-30',report_edits={'tank_rows':tanks}),'handover'))
    closing=next(d for d in missing.values() if d.get('fact_target',{}).get('field')=='tank.1.closing_liters')
    assert closing['value'] is None


def test_previous_quantity_totals_allow_unused_rows_without_filling_history(station):
    prepare_cash(station);confirm(station,'2.5')
    facts=FinancialFactService().view(station,'2026-09-30')['data']
    facts['sales_price_rows'][0]['report_previous_volume']='12.3'
    facts['sales_price_rows'][1]['report_previous_volume']=None
    result=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)
    main=cells(sheet(result,'sales','销售快报'))
    assert Decimal(main['D3']['value'])==Decimal('12.3')
    assert not main['D3'].get('partial')
    assert Decimal(main['E3']['value'])==Decimal('-2.3')
    assert main['G3']['value'] is None
    assert not any(d.get('partial') or d.get('display_note') for d in main.values())
    detail=cells(sheet(result,'sales','快报明细'))
    assert detail['E4']['value'] is None


def test_system_document_reconstructs_removed_rows_and_keeps_automatic_regeneration():
    initial={'price_tiers':[{'report_tier_id':'a','net_liters':'10'},{'report_tier_id':'b','net_liters':'20'}]}
    removed={'price_tiers':[{'report_tier_id':'b','net_liters':'21'}]}
    revision=lambda a,b,auto=False:{'reason':'核对','payload_json':json.dumps({'before':a,'after':b,'system_update':auto})}
    assert recover_system_document(removed,[revision(initial,removed)])==initial
    changed={'price_tiers':[{'report_tier_id':'b','net_liters':'30'}]}
    result=recover_system_document(changed,[revision(initial,removed),revision(removed,changed,True)])
    assert result['price_tiers']==[initial['price_tiers'][0],changed['price_tiers'][0]]


def test_automatic_recharge_bonus_changes_are_derived_until_explicitly_overridden(station):
    financial=FinancialFactService();financial.save(station,'2026-09-30',data(),0,'合成核对')
    draft=financial.view(station,'2026-09-30')['data']
    assert 'recharge_bonus_total' not in draft
    draft['settlements'][0]['recharge_bonus']='30'
    current=cells(sheet(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft),'payment'))
    assert current['H5']['automatic_default']
    assert Decimal(current['H5']['value'])==30
    assert current['H5']['value']!=current['H5']['calculated_origin']
    assert Decimal(current['P5']['value'])==130
    draft['recharge_bonus_total']='25'
    manual=cells(sheet(BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft),'payment'))
    assert not manual['H5'].get('automatic_default')
    assert Decimal(manual['H5']['value'])==25


def test_unused_blank_business_fields_stay_blank_without_prompt_or_invented_history(station):
    facts=data();facts['confirmed']=False
    for row in facts['settlements']:
        for field in ('fuel_sales','non_oil_sales','recharge_principal','recharge_bonus'):row[field]=None
    original=deepcopy(facts)
    result=BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=facts)
    pay=cells(sheet(result,'payment'))
    assert pay['P4']['value'] is None
    assert pay['Q4']['value'] is None
    for report in ('sales','payment'):
        for ws in result['printable_sheets'][report]:
            for d in cells(ws).values():
                assert not d.get('partial')
                assert not d.get('display_note')
    sales=cells(sheet(result,'sales','销售快报'))
    assert sales['G3']['value'] is None
    assert facts==original
