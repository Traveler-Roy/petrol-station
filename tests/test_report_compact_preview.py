"""Compact trial calculations retain every displayed dependency and never rebase editors."""
from copy import deepcopy
import json
import pytest
from test_financial_fact_service import station, data
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService


@pytest.mark.parametrize('scope',['sales','payment','handover'])
def test_compact_preview_matches_full_for_independent_report_edits(station,scope):
    service=FinancialFactService();facts=data()
    facts['sales_price_rows']=[{'oil':'92#','unit_price':'10','net_liters':'10','report_tier_id':'sales-1'}]
    before=service.save(station,'2026-09-30',facts,0,'initial')
    draft=deepcopy(before['data'])
    if scope=='sales':draft['sales_price_rows'][0]['net_liters']='12.34'
    elif scope=='payment':draft['settlements'][0]['recharge_principal']='567.89'
    else:draft['price_tiers'][0]['unit_price']='9.87'
    app=BusinessDayApplicationService()
    full=app.report_preview(station,'2026-09-30',draft=draft)
    compact=app.report_preview(station,'2026-09-30',draft=draft,compact=True)
    assert compact['printable_sheets']==full['printable_sheets']
    assert compact['fact_settlement']==full['fact_settlement']
    for name in ('sales','payment','handover'):
        assert all(value==full[name][key] for key,value in compact[name].items())
    assert not {'financial_view','snapshot_revisions','mutation_permissions','fact_document'} & compact.keys()
    assert len(json.dumps(compact))<len(json.dumps(full))
    after=service.view(station,'2026-09-30')
    assert after['revision']==before['revision']
    assert after['data']==before['data']
    assert after['report_tokens']==before['report_tokens']
