from copy import deepcopy

import pytest

from petrol_station_app.settlement_calculator import FinancialValidationError, canonical_facts, calculate_settlement


def evidence(key, amount, *, scope='detail', kind='price_discount', group='油品92', source='明确优惠原流水'):
    return {'source': source, 'evidence_key': key, 'group_key': group, 'scope': scope, 'kind': kind, 'amount': amount}


def facts(rows, **changes):
    return canonical_facts({'source': '合成确认资料', 'confirmed': True,
        'pumps': [{'oil': '92#', 'gross_liters': '10', 'returned_liters': '0'}],
        'price_tiers': [{'oil': '92#', 'unit_price': '10', 'net_liters': '10'}],
        'settlements': [{'channel_id': 'cash', 'fuel_sales': '95', 'non_oil_sales': '0',
            'recharge_principal': '100', 'recharge_bonus': '20'}],
        'discount_amount': None, 'discount_source': '', 'discount_evidence': rows, **changes})


def result(rows, **changes):
    return calculate_settlement(facts(rows, **changes), [], {'cash': {'kind': 'receipt'}}, order_count=1)


def test_summary_detail_and_exact_identity_repeats_are_counted_once():
    detail = evidence('D1', '2.005')
    rows = [evidence('SUM', '5.005', scope='summary'), detail,
            deepcopy(detail), evidence('D2', '3')]
    value = result(rows)
    assert value['metrics']['discount']['value'] == '5.01'
    assert value['metrics']['price_discount']['value'] == '5.01'
    assert value['metrics']['unexplained_difference']['value'] == '-0.01'
    assert value['metrics']['net_cash_inflow']['value'] == '195.00'
    assert sum(row['included'] for row in value['discount_evidence']) == 2
    assert {row['status'] for row in value['discount_evidence']} == {'confirmed', 'duplicate', 'covered_by_details'}


def test_redemptions_gifts_and_refunds_stay_separate_without_inventing_classification():
    value = result([evidence('D1', '2'), evidence('R1', '3', group='消费抵扣', kind='consumption_redemption')])
    assert value['metrics']['discount']['value'] == '5.00'
    assert value['metrics']['consumption_redemption']['value'] == '3.00'
    assert value['metrics']['recharge_bonus']['value'] == '20.00'
    assert value['metrics']['actual_refunds']['value'] == '0.00'
    assert value['metrics']['unexplained_difference']['value'] == '0.00'
    legacy = result([], discount_amount='5', discount_source='人工核对明确总额')
    assert legacy['metrics']['discount']['value'] == '5.00'
    assert legacy['metrics']['consumption_redemption']['missing']


@pytest.mark.parametrize('rows,code', [
    ([evidence('S', '5', scope='summary'), evidence('D', '4')], 'discount_summary_detail_mismatch'),
    ([evidence('S1', '5', scope='summary'), evidence('S2', '5', scope='summary')], 'discount_summary_detail_mismatch'),
    ([evidence('S', '5', scope='summary'), evidence('D', '5', kind='consumption_redemption')], 'discount_summary_detail_mismatch'),
    ([evidence('D', '5'), evidence('D', '6')], 'discount_evidence_conflict'),
    ([evidence('', '5')], 'discount_evidence_pending'),
    ([evidence('D', '5', kind='')], 'discount_evidence_pending'),
    ([evidence('D', None)], 'discount_evidence_pending'),
    ([evidence('D', '5', group='')], 'discount_evidence_pending'),
])
def test_unreliable_evidence_remains_pending_without_balance_fallback(rows, code):
    value = result(rows, discount_amount='5', discount_source='明确人工合计')
    assert code in {warning['code'] for warning in value['warnings']}
    assert value['metrics']['discount']['missing']
    assert value['metrics']['unexplained_difference']['missing']
    assert value['metrics']['fuel_settlement']['value'] == '95.00'


def test_different_sources_and_ranges_are_not_fuzzy_deduplicated():
    value = result([evidence('D1', '2'), evidence('D1', '3', source='另一优惠流水')])
    assert value['metrics']['discount']['value'] == '5.00'
    wrong_total = result([evidence('D1', '2')], discount_amount='5', discount_source='人工合计')
    assert wrong_total['metrics']['discount']['missing']
    assert any(row['code'] == 'discount_declared_total_mismatch' for row in wrong_total['warnings'])


def test_zero_evidence_is_valid_and_malformed_scope_rejected():
    zero = result([evidence('D0', '0')])
    assert zero['metrics']['discount']['value'] == '0.00'
    with pytest.raises(FinancialValidationError):
        facts([evidence('D', '5', scope='猜测范围')])
    with pytest.raises(FinancialValidationError):
        facts([evidence('D', 5)])
