from datetime import date
from decimal import Decimal
from uuid import uuid4
from urllib.parse import quote

from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.analytics_query_service import AnalyticsQueryService
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station, data
from test_analytics_v2_api import workbook


def test_explicit_dashboard_day_scopes_finance_orders_periods_and_cache(station,tmp_path,monkeypatch):
    service=OrderImportWorkflowService()
    for day,amount in [('2026-06-25',100),('2026-10-18',9000)]:
        monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None,day=day:setattr(self,'today',today or (lambda:date.fromisoformat(day))))
        service.record(day+'.xlsx',uuid4().hex,tmp_path/(day+'.xlsx'),{day:workbook(day,[{'customer_id':day,'amount':amount}])},station)
        facts=data();facts['settlements'][0]['fuel_sales']=str(amount-20)
        facts['price_tiers'][0]['net_liters']=str(amount/10)
        facts['pumps'][0]['gross_liters']=str(amount/10+1)
        FinancialFactService().save(station,day,facts,0,'所选日隔离测试')
    client=TestClient(app);headers={'X-Station':quote(station,safe='')}
    def overview(query=''):
        response=client.get('/api/analytics/overview'+query,headers=headers)
        assert response.status_code==200,response.text
        return response.json()
    latest=overview();assert latest['current_business_date']=='2026-10-18'
    selected=overview('?business_date=2026-06-25')
    assert selected['current_business_date']==selected['selected_business_date']=='2026-06-25'
    assert selected['data_quality']['cutoff']=='2026-06-25'
    assert selected['current_day_has_orders']
    assert Decimal(selected['current_day_summary']['fuel_paid_amount'])==100
    assert selected['current_day_summary']['fuel_order_count']==1
    assert selected['current_day_summary']['completeness']['expected_days']==['2026-06-25']
    assert all(row['business_date']<='2026-06-25' for key in ['daily_series','daily_series_30'] for row in selected[key])
    assert all(day<='2026-06-25' for day in selected['data_quality']['customer_business_dates'])
    assert overview('?business_date=2026-10-18')['current_day_summary']['fuel_paid_amount']!=selected['current_day_summary']['fuel_paid_amount']
    assert overview('?business_date=2026-06-25')['current_day_summary']==selected['current_day_summary']
    assert overview()['current_business_date']=='2026-10-18'  # separate default cache
    assert client.get('/api/analytics/overview?business_date=2026-99-99',headers=headers).status_code==422
    assert client.get('/api/analytics/overview?business_date=2026-06-25&cutoff=2026-10-18',headers=headers).status_code==422


def test_selected_missing_day_never_substitutes_an_earlier_day(station):
    # The fixture contains Sep 29/30 orders. Oct 1 must stay empty, even after
    # a normal cutoff request has populated its latest-available-day cache.
    queries=AnalyticsQueryService()
    assert queries.load_v2(station,'2026-10-01')['current_business_date']=='2026-09-30'
    selected=queries.load_selected_day(station,'2026-10-01')
    assert selected['current_business_date']=='2026-10-01'
    assert selected['data_quality']['cutoff']=='2026-10-01'
    assert not selected['current_day_has_orders']
    assert selected['current_day_summary']['fuel_paid_amount'] is None
    assert selected['current_day_summary']['volume_liters'] is None
    assert selected['current_day_summary']['fuel_order_count']==0
    assert selected['fact_breakdowns']=={'oil':[],'payment':[]}
    assert selected['current_day_summary']['completeness']['missing_days']==['2026-10-01']
