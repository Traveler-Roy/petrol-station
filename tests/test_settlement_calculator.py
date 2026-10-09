from copy import deepcopy

import pytest

from petrol_station_app.settlement_calculator import canonical_facts, calculate_settlement, FinancialValidationError


CHANNELS = {'cash':{'kind':'receipt'}, 'member':{'kind':'member'}}


def facts():
    return canonical_facts({
        'source':'合成确认凭证', 'confirmed':True,
        'pumps':[{'oil':'92#', 'gross_liters':'2.010', 'returned_liters':'0.010'}],
        'price_tiers':[{'oil':'92#','unit_price':'1.005','net_liters':'1'}, {'oil':'92#','unit_price':'1.005','net_liters':'1'}],
        'settlements':[
            {'channel_id':'cash','fuel_sales':'1.02','non_oil_sales':'3','recharge_principal':'100','recharge_bonus':'20'},
            {'channel_id':'member','fuel_sales':'1','non_oil_sales':'2','recharge_principal':'0','recharge_bonus':'0'}],
        'discount_amount':'0', 'discount_source':'明确零优惠凭证',
    })


def calculate(data, refunds=None):
    return calculate_settlement(data,refunds or [],CHANNELS,order_count=1)


def test_rounds_each_tier_before_total_preserves_volume_and_separates_funds():
    result = calculate(facts(),[{'event_key':'r1','status':'confirmed','refunded_at':'2026-09-30 10:00:00','channel_id':'cash','amount':'5'}])
    assert result['can_generate']
    assert result['tier_receivables'] == ['1.01','1.01']
    expected = {'net_liters':'2.000','fuel_receivable':'2.02','fuel_settlement':'2.02',
                'sales_settlement':'7.02','member_consumption':'3.00', 'recharge_principal':'100.00',
                'recharge_bonus':'20.00','actual_refunds':'5.00','net_cash_inflow':'99.02'}
    assert {k:result['metrics'][k]['value'] for k in expected} == expected


def test_zero_is_confirmed_but_missing_blocks_and_totals_stay_incomplete():
    data = facts()
    for row in data['pumps']:
        row.update(gross_liters='0',returned_liters='0')
    for row in data['price_tiers']:
        row.update(unit_price='0',net_liters='0')
    for row in data['settlements']:
        row.update(fuel_sales='0',non_oil_sales='0',recharge_principal='0',recharge_bonus='0')
    result = calculate(data)
    assert result['can_generate']
    assert result['metrics']['fuel_receivable']['value']=='0.00'
    data['settlements'][0]['recharge_principal']=None
    result = calculate(data)
    assert not result['can_generate']
    assert result['metrics']['net_cash_inflow']['value'] is None
    assert result['metrics']['fuel_settlement']['missing']


@pytest.mark.parametrize('mutation,code', [
    (lambda d:d['price_tiers'][0].update(net_liters='1.00001'),'price_volume_mismatch'),
    (lambda d:d['pumps'][0].update(returned_liters=None),'pump_or_return_missing'),
    (lambda d:d['price_tiers'][0].update(unit_price=None),'price_allocation_missing'),
    (lambda d:d.update(confirmed=False),'financial_facts_unconfirmed'),
    (lambda d:d['settlements'][0].update(channel_id='unknown'),'channel_unresolved'),
    (lambda d:d['pumps'][0].update(returned_liters='3'),'returned_exceeds_gross'),
])
def test_required_facts_do_not_use_order_average_or_fallback(mutation,code):
    data=facts()
    mutation(data)
    result=calculate(data)
    assert not result['can_generate']
    assert code in {r['code'] for r in result['missing_items']}


def test_unknown_discount_and_unexplained_balance_are_separate():
    data=facts()
    data.update(discount_amount=None,discount_source='')
    result=calculate(data)
    assert result['metrics']['discount']['missing']
    assert result['metrics']['unexplained_difference']['missing']
    assert result['warnings'][0]['code']=='discount_pending'
    data.update(discount_amount='0.10',discount_source='明确优惠行')
    result=calculate(data)
    assert result['metrics']['unexplained_difference']['value']=='-0.10'
    assert result['warnings'][0]['code']=='unexplained_balance'


@pytest.mark.parametrize('value', [0, 1.005, 'NaN', 'Infinity', '-1', '0.0000000000001', '1e100'])
def test_numeric_transport_is_decimal_text_and_bounded(value):
    data=facts()
    data['price_tiers'][0]['unit_price']=value
    with pytest.raises(FinancialValidationError):
        canonical_facts(data)


def test_refund_pending_never_enters_formal_cash_totals():
    result=calculate(facts(),[{'event_key':'unknown','status':'pending_confirmation','amount':'5','channel_id':'cash','refunded_at':None}])
    assert not result['can_generate']
    assert result['metrics']['net_cash_inflow']['missing']
    assert result['metrics']['fuel_settlement']['value']=='2.02'


def test_calculator_does_not_modify_confirmed_sources():
    data=facts()
    before=deepcopy(data)
    calculate(data)
    assert data==before
