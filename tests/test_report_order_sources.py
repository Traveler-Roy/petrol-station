from test_financial_fact_service import station
import pytest
from petrol_station_app.report_order_sources import report_order_sources, canonical_order_allocations, validate_changed_allocations
from petrol_station_app.report_fact_scope import canonical_sales_rows
from petrol_station_app.settlement_calculator import FinancialValidationError, canonical_facts


def order(**extra):
    return {'订单号':'sample-1','订单状态':'已支付','油号':'92#车用乙醇汽油','油量(升)':'22.53','实付金额':'174.45','支付方式':'个人储值卡支付','优惠券优惠':'10','手机号':'private',**extra}


def test_evidence_is_minimal_and_exact_with_stable_revision():
    source=report_order_sources([order()]);row=source['rows'][0]
    assert row['unit_price']=='7.74' and row['channel']=='member'
    assert row['discounts']=={'优惠券优惠':'10'}
    assert '手机号' not in row and '订单号' not in row
    assert source==report_order_sources([order()])
    assert source['binding']!=report_order_sources([order(**{'实付金额':'175'})])['binding']
    assert report_order_sources([order(**{'订单状态':'已退款'})])['rows']==[]


def test_allocations_survive_canonical_save_and_reject_stale_sources():
    source=report_order_sources([order()]);r=source['rows'][0]
    row={'oil':'92#','unit_price':'7.79','net_liters':'22.6','report_tier_id':'split-1',
         'report_order_allocations':[{'id':r['id'],'liters':'22.6'}], 'report_order_binding':source['binding'],
         'report_merge_adjustment':{'taken':'22.53','adopted':'22.6','note':'核对修正'}}
    clean=canonical_sales_rows([row])[0]
    assert clean['report_order_allocations']==row['report_order_allocations']
    assert clean['report_merge_adjustment']==row['report_merge_adjustment']
    data={'sales_price_rows':[clean]}
    validate_changed_allocations(data,{},source)
    with pytest.raises(FinancialValidationError,match='来源已变化'):
        validate_changed_allocations(data,{},report_order_sources([order(**{'实付金额':'175'})]))
    # Existing historical provenance is retained when saving unrelated fields.
    validate_changed_allocations(data,data,report_order_sources([]))


def test_invalid_and_duplicate_provenance_rejected():
    for allocations in [[],[{'id':'bad','liters':'1'}],[{'id':'a'*64,'liters':'-1'}],[{'id':'a'*64,'liters':'1'}]*2]:
        with pytest.raises(FinancialValidationError):
            canonical_order_allocations({'report_order_allocations':allocations,'report_order_binding':'f'*64})


def test_new_allocations_reject_wrong_oil():
    source=report_order_sources([order()]);r=source['rows'][0]
    row={'oil':'95#','net_liters':'22.53','report_tier_id':'new','report_order_allocations':[{'id':r['id'],'liters':'22.53'}],'report_order_binding':source['binding']}
    with pytest.raises(FinancialValidationError,match='油品'):
        validate_changed_allocations({'sales_price_rows':[row]}, {}, source)


@pytest.mark.parametrize(('scope', 'group'), [('sales', 'sales_price_rows'), ('handover', 'price_tiers')])
def test_oil_edit_detaches_only_edited_report_and_undo_restores_source(station, scope, group):
    from copy import deepcopy
    from petrol_station_app.financial_fact_service import FinancialFactService
    from test_financial_fact_service import data
    service = FinancialFactService()
    day = '2026-09-30'
    source = service.order_sources(station, day)
    order_row, = source['rows']
    facts = data()
    row = dict(oil='92#', net_liters='10', unit_price='10', report_tier_id='merge-1',
               report_order_binding=source['binding'], report_order_allocations=[dict(id=order_row['id'], liters='10')],
               report_merge_sources=[dict(id='one', unit_price='10', net_liters='10')])
    facts.update(sales_price_rows=[deepcopy(row)], price_tiers=[deepcopy(row)])
    saved = service.save(station, day, facts, 0, '初始')
    edited = deepcopy(saved['data'])
    edited[group][0].update(oil='95#', net_liters='10.03')
    service.save(station, day, edited, saved['revision'], '改油品', report_scope=scope)
    after = service.view(station, day)
    current = after['data'][group][0]
    assert current['oil'] == '95#' and current['net_liters'] == '10.03'
    assert current['report_order_source_detached']
    assert not current.keys() & {'report_order_binding', 'report_order_allocations', 'report_merge_sources'}
    other = 'price_tiers' if scope == 'sales' else 'sales_price_rows'
    assert after['data'][other] == saved['data'][other]
    restored = service.save(station, day, saved['data'], after['revision'], '撤销油品修改', report_scope=scope)
    assert restored['data'][group] == saved['data'][group]
