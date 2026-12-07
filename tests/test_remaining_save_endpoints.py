from uuid import uuid4
from urllib.parse import quote
import pytest
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.daily_return_service import DailyReturnService
from petrol_station_app.daily_price_service import DailyPriceService
from petrol_station_app.shift_query_service import ShiftQueryService
from petrol_station_app.financial_fact_service import FinancialFactService
from test_financial_fact_service import station
from test_daily_returns import prepare
from test_daily_prices import config, set_order_method

@pytest.mark.parametrize('kind',['returns','prices','tank'])
def test_postwrite_read_error_rolls_back_then_same_request_retries(station,monkeypatch,kind):
    day='2026-09-30';headers={'X-Station':quote(station,safe=''),'X-Save-Request':str(uuid4())}
    if kind=='returns':
        prepare(station);service=DailyReturnService();v=service.view(station,day)
        url=f'/api/business-days/{day}/daily-returns'
        body=dict(value={'rows':[{'oil':'92#','liters':'1'}]},expected_revision=v['revision'],financial_revision=v['financial_revision'],source_bindings=v['source_bindings'],reason='测试')
        cls,method=DailyReturnService,'view'
    elif kind=='prices':
        set_order_method(station);service=DailyPriceService();v=service.view(station,day)
        url=f'/api/business-days/{day}/daily-prices'
        body=dict(config=config('10'),expected_revision=v['revision'],financial_revision=v['financial_revision'],source_bindings=v['source_bindings'],apply=False,reason='测试')
        cls,method=DailyPriceService,'_view'
    else:
        url=f'/api/shifts/{day}/draft';body=dict(payload={'tank_rows':[{'tank_no':1,'oil':'92#','opening_liters':123}]},expected_revision=0,reason='测试')
        cls,method=ShiftQueryService,'for_business_day'
    client=TestClient(app,raise_server_exceptions=False)
    with monkeypatch.context() as m:
        m.setattr(cls,method,lambda *a,**k:(_ for _ in ()).throw(RuntimeError('read failed')))
        assert client.put(url,json=body,headers=headers).status_code==500
    if kind=='tank':assert ShiftQueryService().for_business_day(day,station,'shift') is None
    else:assert service.view(station,day)['revision']==v['revision']
    first=client.put(url,json=body,headers=headers)
    assert first.status_code==200,first.text
    again=client.put(url,json=body,headers=headers)
    assert again.status_code==200 and again.json()==first.json()

def test_maintenance_rollback_and_receipt(station):
    client=TestClient(app);headers={'X-Station':quote(station,safe=''),'X-Save-Request':str(uuid4())}
    body={'channel':{'id':'atomic-test','data':{'label':'测试','kind':'receipt','active':True,'display_order':1,'keywords':[]},'expected_revision':0,'reason':'测试'},
          'financial':{'business_date':'2026-09-30','data':{},'expected_revision':99,'reason':'测试'}}
    assert client.post('/api/financial-maintenance/save',json=body,headers=headers).status_code>=400
    assert not any(c['channel_id']=='atomic-test' for c in FinancialFactService().channels(station)['channels'])
    body.pop('financial');first=client.post('/api/financial-maintenance/save',json=body,headers=headers)
    assert first.status_code==200,first.text
    assert client.post('/api/financial-maintenance/save',json=body,headers=headers).json()==first.json()

def test_receipt_rejects_changed_payload_and_maintenance_validates_before_write(station):
    client=TestClient(app)
    headers={'X-Station':quote(station,safe=''),'X-Save-Request':str(uuid4())}
    channel={'id':'receipt-test','data':{'label':'原名称','kind':'receipt','active':True,'display_order':1,'keywords':[]},'expected_revision':0,'reason':'测试'}
    assert client.post('/api/financial-maintenance/save',json={'channel':channel,'refund':{'id':'bad'}},headers=headers).status_code==422
    assert not any(c['channel_id']=='receipt-test' for c in FinancialFactService().channels(station)['channels'])
    assert client.post('/api/financial-maintenance/save',json={'channel':channel},headers=headers).status_code==200
    channel['data']['label']='不可重复写入'
    assert client.post('/api/financial-maintenance/save',json={'channel':channel},headers=headers).status_code==409
    saved=next(c for c in FinancialFactService().channels(station)['channels'] if c['channel_id']=='receipt-test')
    assert saved['label']=='原名称'
