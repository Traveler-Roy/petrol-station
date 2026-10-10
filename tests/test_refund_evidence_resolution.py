"""Refund evidence needs a real event identity or explicit human reconciliation."""
from datetime import date
from urllib.parse import quote

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.refund_import_repository import RefundImportRepository
from petrol_station_app.revision_service import RevisionService
from station_client import provision_station


@pytest.fixture
def sample(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'app'))
    today = {'value':date(2026, 10, 9)}
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, selected=None, **kwargs: setattr(
        self, 'today', selected or kwargs.get('today') or (lambda:today['value'])))
    station = '退款核对隔离站'
    provision_station(station)
    row = {'订单号':'original-1','支付时间':'2026-10-08 10:00:00','实付金额':100,'应付金额':100,
        '油量(升)':10,'油号':'92#','订单状态':'已支付','消单状态':'已消单'}
    workbook = OrderWorkbook('synthetic.xlsx',pd.DataFrame([row]),pd.DataFrame(),pd.DataFrame(),[])
    OrderImportWorkflowService().record('synthetic.xlsx','refund-evidence-sample',tmp_path/'synthetic.xlsx',{'2026-10-08':workbook},station)
    service = FinancialFactService()
    service.save_channel(station,'cash',{'label':'现金退款','kind':'receipt','active':True,'display_order':1,'keywords':['synthetic-cash']},0,'合成退款渠道')
    with database.connect() as connection:
        order_id = connection.execute('SELECT id FROM order_records').fetchone()[0]
        for key in ('evidence-1','evidence-2'):
            RefundImportRepository(connection).remember(key,station,'fuel','original-1','合成退款来源',
                {'订单号':'original-1','订单状态':'已退款'},['退款事件身份待确认'],'2026-10-09 12:00:00')
    return {'station':station,'service':service,'order_id':order_id,'today':today,
        'client':TestClient(app,headers={'X-Station':quote(station,safe='')})}


def resolution(**changes):
    return {'data':{'business_date':'2026-10-09','refunded_at':'2026-10-09 10:00:00',
        'amount':'5','channel_id':'cash',**changes},'expected_revision':1,'reason':'合成逐笔核对退款'}


def test_missing_event_identity_cannot_be_inferred_from_evidence_fingerprint(sample):
    client = sample['client']
    response = client.put('/api/refund-evidence/evidence-1',json=resolution())
    assert response.status_code == 422 and '独立事件' in response.json()['detail']
    assert len(client.get('/api/refund-evidence').json()['items']) == 2
    assert sample['service'].view(sample['station'],'2026-10-09')['refunds'] == []
    saved = client.put('/api/refund-evidence/evidence-1',json=resolution(manually_confirmed=True))
    assert saved.status_code == 200, saved.text
    assert saved.json()['data']['source_event_id'] is None
    assert saved.json()['data']['status'] == 'confirmed'
    history = RevisionService().fact_history(sample['station'],'2026-10-09')
    audit = next(row for row in history if row['object_type']=='refund_evidence')
    assert audit['data']['before']['resolved_event_key'] is None
    assert audit['data']['after']['resolved_event_key'] == saved.json()['event_key']


def test_two_evidence_snapshots_can_link_one_existing_event_without_double_count(sample):
    client = sample['client']
    first = client.put('/api/refund-evidence/evidence-1',json=resolution(source_event_id='actual-stream-1')).json()
    event = sample['service'].view(sample['station'],'2026-10-09')['refunds'][0]
    payload = resolution(existing_event_key=first['event_key'],existing_event_revision=event['revision'])
    # Changing the selected event after the list was loaded invalidates linking.
    sample['service'].save_refund(sample['station'],'2026-10-09',{
        **event,'amount':'6'},event['revision'],'核对后更正实际退款金额',event_key=event['event_key'])
    stale = client.put('/api/refund-evidence/evidence-2',json=payload)
    assert stale.status_code == 409
    assert len(client.get('/api/refund-evidence').json()['items']) == 1
    payload['data']['existing_event_revision'] += 1
    linked = client.put('/api/refund-evidence/evidence-2',json=payload)
    assert linked.status_code == 200 and linked.json()['duplicate'] is True
    view = sample['service'].view(sample['station'],'2026-10-09')
    assert len(view['refunds']) == 1 and view['settlement']['metrics']['actual_refunds']['value'] == '6.00'
    assert client.get('/api/refund-evidence').json()['items'] == []
    with database.connect() as connection:
        original = connection.execute('SELECT payload_json FROM order_records WHERE id=?',(sample['order_id'],)).fetchone()[0]
        assert '已支付' in original and '已退款' not in original


def test_reliable_stream_identity_deduplicates_manual_evidence_confirmation(sample):
    first = sample['client'].put('/api/refund-evidence/evidence-1',json=resolution(source_event_id='stream-duplicate')).json()
    second = sample['client'].put('/api/refund-evidence/evidence-2',json=resolution(source_event_id='stream-duplicate'))
    assert second.status_code == 200 and second.json()['duplicate'] is True
    assert second.json()['event_key'] == first['event_key']
    assert len(sample['service'].view(sample['station'],'2026-10-09')['refunds']) == 1


def test_link_requires_same_actual_day_and_rejects_locked_event(sample):
    first = sample['client'].put('/api/refund-evidence/evidence-1',json=resolution(manually_confirmed=True)).json()
    payload = resolution(existing_event_key=first['event_key'],existing_event_revision=first['revision'])
    payload['data']['business_date'] = '2026-10-08'
    assert sample['client'].put('/api/refund-evidence/evidence-2',json=payload).status_code == 422
    payload['data']['business_date'] = '2026-10-09'
    sample['today']['value'] = date(2026,11,9)
    locked = sample['client'].put('/api/refund-evidence/evidence-2',json=payload)
    assert locked.status_code == 409 and locked.json()['detail']['code']=='business_date_read_only'
    assert len(sample['client'].get('/api/refund-evidence').json()['items']) == 1
