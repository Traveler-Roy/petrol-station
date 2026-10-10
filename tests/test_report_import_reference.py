from copy import deepcopy
import pytest
from petrol_station_app.report_import_reference import preview_financial_view, imported_reference
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.settlement_calculator import canonical_facts, FinancialValidationError
from test_financial_fact_service import station, data


def test_preview_calculates_partial_draft_without_confirming_or_mutating(station):
    draft=data();draft['confirmed']=False
    service=FinancialFactService();view=service.view(station,'2026-09-30',draft=draft);before=deepcopy(view)
    preview=preview_financial_view(view)
    assert preview['settlement']['metrics']['net_liters']['value']=='10'
    assert preview['settlement']['metrics']['net_liters']['status']=='reference'
    assert not preview['settlement']['can_generate'] and not preview['data']['confirmed']
    assert view==before


def test_incomplete_discount_can_be_saved_as_draft_but_not_confirmed(station):
    draft=data();draft.update(confirmed=False,discount_amount='10',discount_source='')
    service=FinancialFactService();saved=service.save(station,'2026-09-30',draft,0,'先暂存，凭证待补')
    assert saved['data']['discount_amount']=='10' and not saved['settlement']['can_generate']
    draft['confirmed']=True
    with pytest.raises(FinancialValidationError):canonical_facts(draft)


def test_reference_does_not_write_financial_facts_or_guess_missing_cash(station):
    service=FinancialFactService();view=service.view(station,'2026-09-30')
    assert view['data'] is None and view['revision']==0
    assert view['reference_data']['confirmed'] is False
    assert all(p['returned_liters'] is None for p in view['reference_data']['pumps'])
    assert service.view(station,'2026-09-30')['data'] is None
