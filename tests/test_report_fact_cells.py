"""The report edit path never changes accounting or writes trial calculations."""
from copy import deepcopy
from decimal import Decimal
from urllib.parse import quote
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from test_financial_fact_service import station, data


def test_draft_preview_uses_decimal_calculator_and_never_saves(station):
    service = FinancialFactService()
    before = service.view(station, '2026-09-30')
    draft = data()
    draft['settlements'] = [dict(channel_id='cash',fuel_sales='90',non_oil_sales='0',recharge_principal='0',recharge_bonus='0')]
    draft.update(discount_amount='10', discount_source='明确优惠凭证')
    result = TestClient(app).post('/api/business-days/2026-09-30/report-draft-preview',
        headers={'X-Station':quote(station)}, json={'data':draft,'expected_revision':0,'reason':'草稿试算'})
    assert result.status_code == 200, result.text
    body = result.json()
    for key, value in [('fuel_receivable','100.00'),('fuel_settlement','90.00'),('discount','10.00'),('unexplained_difference','0.00')]:
        assert body['fact_settlement']['metrics'][key]['value'] == value
    after = service.view(station, '2026-09-30')
    assert (after['data'],after['revision'],after['source_revision']) == (before['data'],before['revision'],before['source_revision'])
    assert not service.readiness(station, '2026-09-30')['can_generate']


def test_missing_zero_reference_and_confirmed_are_distinct(station):
    service = FinancialFactService()
    draft = data(); draft['confirmed'] = False; draft['pumps'][0]['returned_liters'] = '0'
    view = BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft)
    cell = view['sales']['comparison_block']['rows'][0][2]
    assert cell['value'] == '0' and cell['status'] == 'reference'
    receivable=view['fact_settlement']['metrics']['fuel_receivable']
    assert Decimal(receivable['value'])==Decimal('100') and receivable['status']=='reference'
    assert not receivable['missing']
    assert service.view(station,'2026-09-30')['data'] is None
    draft['confirmed'] = True; draft['pumps'][0]['returned_liters'] = None
    assert BusinessDayApplicationService().report_preview(station,'2026-09-30',draft=draft)['sales']['comparison_block']['rows'][0][2]['pending']
    draft = data();service.save(station,'2026-09-30',draft,0,'核对')
    view = BusinessDayApplicationService().report_preview(station,'2026-09-30')
    assert view['sales']['comparison_block']['rows'][0][2]['status'] == 'confirmed'


def test_formula_and_total_cells_cannot_be_targeted(station):
    FinancialFactService().save(station,'2026-09-30',data(),0,'核对')
    view = BusinessDayApplicationService().report_preview(station,'2026-09-30')
    for report in ('sales','payment','handover'):
        for key,block in view[report].items():
            if not key.endswith('_block'): continue
            assert all(not c.get('fact_target') for c in (block.get('total_row') or []))
    payment = view['payment']['customer_block']
    for index,row in enumerate(payment['rows']):
        for col in (1,2,payment['headers'].index('实收金额'),payment['headers'].index('充值返利')):
            if index==1 and col==2:
                assert row[col]['fact_target']=={'group':'report','field':'payment_recharge_receivable'}
            else:
                assert not row[col].get('fact_target')
    tiers=view['sales']['price_reference_block']['rows'][0]
    assert tiers[1]['fact_target']['field']=='unit_price'
    assert not tiers[3].get('fact_target')


def test_same_channel_has_same_identity_across_reports(station):
    FinancialFactService().save(station,'2026-09-30',data(),0,'核对')
    view = BusinessDayApplicationService().report_preview(station,'2026-09-30')
    for report,key in [('payment','split_block'),('handover','channel_block')]:
        b=view[report][key]; i=b['headers'].index('cash')
        assert b['rows'][0][i]['fact_target']=={'group':'settlements','field':'fuel_sales','channel_id':'cash'}
        assert b['rows'][0][i]['value']=='80'


def test_invalid_trial_value_does_not_change_saved_facts(station):
    FinancialFactService().save(station,'2026-09-30',data(),0,'核对')
    draft=data();draft['pumps'][0]['gross_liters']='NaN'
    response=TestClient(app).post('/api/business-days/2026-09-30/report-draft-preview',headers={'X-Station':quote(station)},json={'data':draft,'expected_revision':1,'reason':''})
    assert response.status_code==422
    assert FinancialFactService().view(station,'2026-09-30')['revision']==1
