from datetime import date
from urllib.parse import quote
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy, BusinessDateLockedError
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from station_client import provision_station


@pytest.fixture(autouse=True)
def local_clock(monkeypatch):
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2026, 9, 30))))


def workbook(day):
    return OrderWorkbook('synthetic.xlsx', pd.DataFrame([{
        '订单号': day, '支付时间': day+' 10:00:00', '支付方式': '微信', '应付金额': 100,
        '实付金额': 100, '优惠金额': 0, '油量(升)': 10, '油号': '92#',
        '订单状态': '已支付', '消单状态': '已消单', '客户子编号': '001', '手机号': '00138',
    }]), pd.DataFrame(), pd.DataFrame(), [])


def test_batch_delete_checks_all_dates_and_rolls_back_when_one_is_future(tmp_path, monkeypatch):
    station = '跨日删除-'+uuid4().hex
    provision_station(station)
    service = OrderImportWorkflowService()
    results = service.record('synthetic.xlsx', uuid4().hex, tmp_path/'synthetic.xlsx',
                             {day:workbook(day) for day in ('2026-08-31','2026-09-30')}, station)
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', lambda: date(2026, 9, 29)))
    with pytest.raises(BusinessDateLockedError) as error:
        service.delete(results[0]['import_batch_id'], station)
    assert set(error.value.detail['affected_dates']) == {'2026-08-31','2026-09-30'}
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=?', (station,)).fetchone()[0] == 2


def test_direct_future_import_rejected_before_writing_any_facts(tmp_path):
    station = '未来写入-'+uuid4().hex
    provision_station(station)
    with pytest.raises(BusinessDateLockedError):
        OrderImportWorkflowService().record('future.xlsx', uuid4().hex, tmp_path/'future.xlsx',
                                            {'2026-10-01':workbook('2026-10-01')}, station)
    assert BusinessDayQueryService().days_with_orders(station, 100) == []


def test_locked_day_direct_supplement_api_returns_same_policy_and_no_revision(tmp_path):
    station = '直接接口锁定-'+uuid4().hex
    provision_station(station)
    OrderImportWorkflowService().record('old.xlsx', uuid4().hex, tmp_path/'old.xlsx',
                                        {'2026-08-31':workbook('2026-08-31')}, station)
    client = TestClient(app)
    headers = {'X-Station':quote(station,safe='')}
    permissions = client.get('/api/business-days/2026-10-01/mutation-permissions', headers=headers)
    assert permissions.status_code == 200
    assert permissions.json()['can_modify'] is False
    response = client.put('/api/business-days/2026-10-01/supplements/non_oil', headers=headers, json={
        'data':{'cash_amount':0, 'manual_confirmed':True}, 'expected_revision':0,
    })
    assert response.status_code == 409, response.text
    detail = response.json()['detail']
    assert detail['code'] == 'business_date_read_only'
    assert detail['allowed_to'] == permissions.json()['allowed_to']
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM manual_supplements m JOIN business_days d ON d.id=m.business_day_id WHERE d.station_name=?', (station,)).fetchone()[0] == 0
        assert connection.execute('SELECT COUNT(*) FROM business_fact_revisions WHERE station_name=?', (station,)).fetchone()[0] == 0
