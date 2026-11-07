"""Customer report deduction is editable, scoped, and never invents a cash event."""
from copy import deepcopy
from decimal import Decimal
from hashlib import sha256
import pytest
from test_financial_fact_service import station,data,refund
from test_report_comparison_gaps import fixed_receipts
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.settlement_calculator import FinancialValidationError

DAY='2026-09-30'
def identifier(label):return 'legacy-'+sha256(label.encode()).hexdigest()[:20]
def synthetic_receipts():
    facts=data();facts['confirmed']=False;fixed_receipts(facts)
    facts['settlements']=[]
    for label,value in [('现金','17'),('富友收款','150'),('易宝收款','4800'),('电汇','2000')]:
        facts['settlements'].append(dict(channel_id=identifier(label),fuel_sales=None,non_oil_sales=None,recharge_principal=value,recharge_bonus=None))
    facts['recharge_bonus_total']='84'
    return facts

def preview(station,draft=None):return BusinessDayApplicationService().report_preview(station,DAY,draft=draft)
def cells(result,kind,name=None):
    sheet=next(s for s in result['printable_sheets'][kind] if name is None or s['name']==name)
    return {c['address']:c for r in sheet['rows'] for c in r['cells']}
def recharge(result):
    cc=cells(result,'sales','销售快报');address=next(a for a,c in cc.items() if c['value']=='油充值金额');return cc['B'+address[1:]]['value']


def test_editable_refund_restores_customer_total_and_recharge_principal(station):
    service=FinancialFactService();facts=synthetic_receipts();service.save(station,DAY,facts,0,'合成收款')
    before=service.view(station,DAY);facts=deepcopy(before['data']);facts['payment_recharge_refund']='83'
    transient=preview(station,facts);pay=cells(transient,'payment')
    assert pay['J5']['descriptor']['fact_target']=={'group':'report','field':'payment_recharge_refund'}
    for a,want in [('J5','83'),('P5','7134'),('C5','7134'),('Q5','0'),('J8','83')]:assert Decimal(str(pay[a]['value']))==Decimal(want)
    assert Decimal(str(recharge(transient)))==7050
    assert service.view(station,DAY)['data']==before['data']
    saved=service.save(station,DAY,facts,before['revision'],'补报表退卡',report_scope='payment')
    assert saved['data']['payment_recharge_refund']=='83'
    assert saved['refunds']==before['refunds']==[]
    assert saved['settlement']==before['settlement']
    for key in ['pumps','price_tiers','sales_price_rows']:assert saved['data'][key]==before['data'][key]
    assert Decimal(str(recharge(preview(station))))==7050
    next_day=confirmed_sales_history(station,'2026-10-01');assert Decimal(next_day['previous_recharge_principal'])==7050


@pytest.mark.parametrize('value,expected',[(None,None),('0','0'),('83','83')])
def test_zero_blank_and_saved_reload_remain_explicit(station,value,expected):
    service=FinancialFactService();facts=synthetic_receipts();facts['payment_recharge_refund']=value
    saved=service.save(station,DAY,facts,0,'合成退卡')
    assert saved['data']['payment_recharge_refund']==expected
    shown=cells(preview(station),'payment')['J5']['value']
    assert shown is None if expected is None else Decimal(str(shown))==Decimal(expected)
    assert saved['refunds']==[]


def test_legacy_refund_events_remain_automatic_until_explicit_override(station):
    service=FinancialFactService();facts=data();facts['confirmed']=False
    from petrol_station_app.database import connect
    from test_financial_fact_service import order_id
    with connect() as connection:connection.execute("UPDATE order_records SET order_type='recharge' WHERE id=?",(order_id(station),))
    service.save(station,DAY,facts,0,'合成旧报表');service.save_refund(station,DAY,refund(station),0,'合成实际退款')
    before=service.view(station,DAY);original=cells(preview(station),'payment')
    assert Decimal(str(original['J5']['value']))==Decimal(before['refunds'][0]['amount'])
    assert original['J5']['descriptor']['automatic_default']
    facts=deepcopy(before['data']);facts['payment_recharge_refund']=None
    after=service.save(station,DAY,facts,before['revision'],'明确清空表内显示',report_scope='payment')
    assert cells(preview(station),'payment')['J5']['value'] is None
    assert after['refunds']==before['refunds']
    assert after['settlement']==before['settlement']


def test_refund_only_does_not_invent_recharge_principal(station):
    service=FinancialFactService();facts=synthetic_receipts()
    for r in facts['settlements']:r['recharge_principal']=None
    facts['payment_recharge_refund']='83';service.save(station,DAY,facts,0,'只有退卡记录')
    assert recharge(preview(station)) is None
    assert confirmed_sales_history(station,'2026-10-01')['previous_recharge_principal'] is None


@pytest.mark.parametrize('bad',['-1','NaN','Infinity','abc'])
def test_invalid_refund_amount_rolls_back(station,bad):
    service=FinancialFactService();facts=synthetic_receipts();saved=service.save(station,DAY,facts,0,'初始')
    facts=deepcopy(saved['data']);facts['payment_recharge_refund']=bad
    with pytest.raises(FinancialValidationError):service.save(station,DAY,facts,saved['revision'],'错误数值',report_scope='payment')
    assert service.view(station,DAY)['data']==saved['data']


def test_other_report_cannot_change_refund(station):
    service=FinancialFactService();facts=synthetic_receipts();facts['payment_recharge_refund']='83'
    before=service.save(station,DAY,facts,0,'初始');wrong=deepcopy(before['data']);wrong['payment_recharge_refund']='999'
    for scope in ['sales','handover']:
        current=service.view(station,DAY)
        saved=service.save(station,DAY,wrong,current['revision'],'其他报表旧草稿',report_scope=scope)
        assert saved['data']['payment_recharge_refund']=='83'
    assert 'payment_recharge_refund' not in (service.view(station,'2026-09-29').get('data') or {})


def test_model_and_printable_recharge_totals_match(station):
    service=FinancialFactService();facts=synthetic_receipts();facts['payment_recharge_refund']='83';service.save(station,DAY,facts,0,'初始')
    result=preview(station);model=result['payment']['customer_block'];col=model['headers'].index('实收金额')
    assert Decimal(model['rows'][1][col]['value'])==7134
    assert Decimal(model['total_row'][col]['value'])==Decimal(str(cells(result,'payment')['P8']['value']))


def test_undo_first_refund_entry_restores_automatic_absence(station):
    service=FinancialFactService();facts=synthetic_receipts();before=service.save(station,DAY,facts,0,'初始自动参考')
    changed=deepcopy(before['data']);changed['payment_recharge_refund']='83'
    saved=service.save(station,DAY,changed,before['revision'],'第一次补退卡',report_scope='payment')
    restored=service.save(station,DAY,before['data'],saved['revision'],'撤销后再保存',report_scope='payment')
    assert 'payment_recharge_refund' not in restored['data']
    assert Decimal(str(cells(preview(station),'payment')['P5']['value']))==7051
    assert Decimal(str(recharge(preview(station))))==6967
