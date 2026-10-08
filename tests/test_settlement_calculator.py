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
    assert {'discount_type_pending','unexplained_balance'} <= {row['code'] for row in result['warnings']}


def test_missing_return_retains_known_gross_without_claiming_net_or_receivable():
    data = facts()
    data['pumps'][0]['returned_liters'] = None
    result = calculate(data)
    assert not result['can_generate']
    assert result['oil_metrics']['92#']['gross_liters'] == '2.010'
    assert result['oil_metrics']['92#']['returned_liters'] is None
    assert result['oil_metrics']['92#']['net_liters'] is None
    assert result['metrics']['fuel_receivable']['missing']
    data['pumps'].append({'oil':'92#','gross_liters':None,'returned_liters':'0'})
    assert calculate(data)['oil_metrics']['92#']['gross_liters'] is None


def test_source_bonus_total_is_not_allocated_to_cash_and_never_added_twice():
    data = facts()
    for row in data['settlements']:
        row['recharge_bonus'] = None
    data.update(recharge_bonus_total='20', recharge_bonus_source='来源日合计赠金')
    result = calculate(canonical_facts(data))
    assert result['can_generate']
    assert result['metrics']['recharge_bonus']['value'] == '20.00'
    assert result['metrics']['recharge_bonus']['source'] == '来源日合计赠金'
    assert result['channel_metrics']['cash']['recharge_bonus']['missing']
    assert result['metrics']['net_cash_inflow']['value'] == '104.02'
    data['settlements'][0]['recharge_bonus'] = '20'
    data['settlements'][1]['recharge_bonus'] = '0'
    assert calculate(canonical_facts(data))['metrics']['recharge_bonus']['value'] == '20.00'
    data['recharge_bonus_total'] = '19'
    with pytest.raises(FinancialValidationError, match='不一致'):
        canonical_facts(data)


def test_missing_bonus_does_not_replace_it_with_zero_or_block_actual_funds():
    data = facts()
    data['settlements'][0]['recharge_bonus'] = None
    result = calculate(data)
    assert result['can_generate']
    assert result['metrics']['recharge_bonus']['missing']
    assert result['metrics']['sales_settlement']['value'] == '7.02'
    assert result['metrics']['net_cash_inflow']['value'] == '104.02'
    assert 'recharge_bonus_pending' in {row['code'] for row in result['warnings']}


def test_sourced_discount_items_are_classified_without_counting_summary_again():
    data=facts()
    data.update(discount_amount=None,discount_source='',discount_items=[
        {'source_key':'coupon-1','coverage_key':'order-1','kind':'platform','amount':'0.10','source':'订单明确券额'},
        {'source_key':'member-1','coverage_key':'order-1','kind':'member','amount':'0.05','source':'订单明确会员折扣'},
    ])
    confirmed=canonical_facts(data)
    result=calculate(confirmed)
    assert result['metrics']['discount']['value']=='0.15'
    assert [row['kind'] for row in result['discount_breakdown']]==['platform','member']
    assert result['metrics']['unexplained_difference']['value']=='-0.15'
    data.update(discount_amount='0.15',discount_source='来源汇总')
    assert calculate(canonical_facts(data))['metrics']['discount']['value']=='0.15'
    data['discount_items'].append({'source_key':'summary-1','coverage_key':'order-1','level':'summary','kind':'other','amount':'0.15','source':'同范围汇总'})
    with pytest.raises(FinancialValidationError,match='重叠汇总'):
        canonical_facts(data)


def test_repeated_discount_voucher_and_summary_mismatch_are_rejected():
    data=facts()
    item={'source_key':'same','kind':'unclassified','source':'明确字段','amount':'0.10'}
    data.update(discount_amount=None,discount_source='',discount_items=[item,item.copy()])
    with pytest.raises(FinancialValidationError,match='重复优惠'):
        canonical_facts(data)
    data.update(discount_items=[item],discount_amount='0.20',discount_source='汇总')
    with pytest.raises(FinancialValidationError,match='不一致'):
        canonical_facts(data)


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


def test_channel_sales_total_rounds_raw_components_once_and_keeps_missing():
    data = facts()
    data['settlements'] = [{'channel_id':'cash','fuel_sales':'0.005','non_oil_sales':'0.005',
                            'recharge_principal':'100','recharge_bonus':'20'}]
    data = canonical_facts(data)
    result = calculate(data)
    cash = result['channel_metrics']['cash']
    assert result['can_generate']
    assert cash['fuel_sales']['value'] == '0.01'
    assert cash['non_oil_sales']['value'] == '0.01'
    assert cash['sales_settlement']['value'] == '0.01'
    assert result['metrics']['sales_settlement']['value'] == '0.01'
    assert data['settlements'][0]['fuel_sales'] == '0.005'

    data['settlements'][0]['non_oil_sales'] = None
    cash = calculate(data)['channel_metrics']['cash']
    assert cash['sales_settlement']['value'] is None
    assert cash['sales_settlement']['missing']
    data['settlements'][0]['non_oil_sales'] = '0'
    data['settlements'][0]['fuel_sales'] = '0'
    cash = calculate(data)['channel_metrics']['cash']
    assert cash['sales_settlement']['value'] == '0.00'
    assert not cash['sales_settlement']['missing']
