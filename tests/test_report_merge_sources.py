import pytest
from petrol_station_app.report_fact_scope import canonical_sales_rows
from petrol_station_app.sales_comparison_rows import comparison_rows
from petrol_station_app.settlement_calculator import FinancialValidationError, canonical_facts


def test_merged_previous_prices_are_not_reintroduced_and_provenance_survives():
    sources=[{'id':'a','unit_price':'7.74','net_liters':'10'}, {'id':'b','unit_price':'7.75','net_liters':'20'}]
    rows=canonical_sales_rows([{'oil':'92#','report_tier_id':'merge-a','unit_price':'7.74','net_liters':'30','report_previous_volume':'12','report_merge_sources':sources}])
    history=[{'oil':'92#','unit_price':'7.74','net_liters':'5'},{'oil':'92#','unit_price':'7.75','net_liters':'7'},{'oil':'92#','unit_price':'7.80','net_liters':'1'}]
    compared=comparison_rows(rows,history)
    assert len(compared)==2
    assert compared[0][1]['report_previous_volume']=='12'
    assert compared[1][1]['unit_price']=='7.80'
    assert rows[0]['report_merge_sources']==sources


def test_merge_sources_reject_unbounded_or_invalid_payload():
    from petrol_station_app.report_merge_sources import canonical_merge_sources
    for sources in [[], [{}]*1001, ['invalid'], [{'id':'a','net_liters':'-1'},{}]]:
        with pytest.raises(FinancialValidationError):canonical_merge_sources({'report_merge_sources':sources})


def test_first_handover_save_freezes_legacy_sales_reference():
    from petrol_station_app.report_fact_scope import merge_report_facts
    before={'price_tiers':[{'oil':'92#','unit_price':'7.74','net_liters':'10'}], 'pumps':[]}
    incoming={'price_tiers':[{'oil':'92#','unit_price':'7.75','net_liters':'20'}]}
    result=merge_report_facts(before,incoming,'handover')
    assert result['sales_price_rows'][0]['unit_price']=='7.74'
    assert result['sales_price_rows'][0]['net_liters']=='10'
    assert result['price_tiers'][0]['net_liters']=='20'
