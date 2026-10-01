from datetime import date
from uuid import uuid4

import pandas as pd
import pytest

from petrol_station_app import database
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.confirmed_report_history import confirmed_sales_history
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.refund_import_service import RefundImportService
from petrol_station_app.refund_import_repository import RefundImportRepository
from station_client import provision_station


@pytest.fixture
def context(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path))
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda:date(2026,9,30))))
    station = '历史财务-'+uuid4().hex
    provision_station(station)
    service = FinancialFactService()
    service.save_channel(station,'cash', {'label':'独立收款','kind':'receipt','active':True,'display_order':1,'keywords':['独立收款']},0,'隔离渠道')
    for day in ('2026-09-28','2026-09-29','2026-09-30'):
        row = {'订单号':day,'支付时间':day+' 10:00:00','订单状态':'已支付','消单状态':'已消单',
               '实付金额':100,'油号':'92#','油量(升)':10,'客户子编号':'001','手机号':'00138'}
        workbook = OrderWorkbook('test.xlsx',pd.DataFrame([row]),pd.DataFrame(),pd.DataFrame(),[])
        OrderImportWorkflowService().record('test.xlsx',uuid4().hex,tmp_path/'test.xlsx',{day:workbook},station)
    return station, service


def facts(quantity='10'):
    return {'confirmed':True,'source':'已确认班报及收款','pumps':[{'oil':'92#','gross_liters':quantity,'returned_liters':'0'}],
        'price_tiers':[{'oil':'92#','net_liters':quantity,'unit_price':'10'}],
        'settlements':[{'channel_id':'cash','fuel_sales':'100','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'}]}


def test_history_uses_confirmed_pump_and_stops_at_cutoff(context):
    station, service = context
    for day, quantity in [('2026-09-28','9.123'),('2026-09-29','11.001'),('2026-09-30','9999')]:
        service.save(station,day,facts(quantity),0,'确认泵码')
    history=confirmed_sales_history(station,'2026-09-29')
    assert history['previous_by_oil']=={'92#':'9.123'}
    assert not history['history_incomplete']
    assert float(history['cumulative_tons_by_oil']['92#']) < 1
    comparison=service.view(station,'2026-09-29')['settlement']['order_comparison'][0]
    assert comparison['difference_liters']=='1.001' and comparison['risk']
    comparison=service.view(station,'2026-09-28')['settlement']['order_comparison'][0]
    assert comparison['difference_liters']=='-0.877' and not comparison['risk']


def test_missing_previous_pump_does_not_use_orders_or_zero(context):
    station, service=context
    service.save(station,'2026-09-28',facts(),0,'确认')
    service.save(station,'2026-09-30',facts(),0,'确认')
    history=confirmed_sales_history(station,'2026-09-30')
    assert history['previous_by_oil']=={}
    assert history['cumulative_tons_by_oil']['92#'] is None
    assert history['unavailable_days']==['2026-09-29']


def test_refund_evidence_missing_fields_is_not_cash_outflow(context):
    station, service=context
    service.save(station,'2026-09-30',facts(),0,'确认')
    payload={'订单状态':'已退款','支付时间':'2026-09-28 10:00:00','实付金额':100}
    assert RefundImportService().consume(station,'2026-09-28','fuel','2026-09-28',payload,source='核对退款快照')
    view=service.view(station,'2026-09-30')
    assert view['settlement']['metrics']['actual_refunds']['value']=='0.00'
    assert len(view['pending_refunds'])==1
    assert {'退款日期缺失','退款金额缺失','退款渠道待确认'} <= set(view['pending_refunds'][0]['missing_items'])
    RefundImportService().consume(station,'2026-09-28','fuel','2026-09-28',payload,source='第二文件名')
    assert len(service.view(station,'2026-09-30')['pending_refunds'])==1


def test_refund_evidence_actual_day_and_repeated_import_keep_consumption(context):
    station, service=context
    for day in ('2026-09-28','2026-09-30'):
        service.save(station,day,facts(),0,'确认')
    payload={'订单状态':'部分退款','支付时间':'2026-09-28 10:00:00','实付金额':100,
        '退款时间':'2026-09-30 10:00:00','退款金额':'5.25','退款流水号':'partial-1','退款渠道':'独立收款'}
    for source in ('退款快照1','退款快照2'):
        assert RefundImportService().consume(station,'2026-09-28','fuel','2026-09-28',payload,source=source)
    assert service.view(station,'2026-09-28')['settlement']['metrics']['actual_refunds']['value']=='0.00'
    assert service.view(station,'2026-09-30')['settlement']['metrics']['net_cash_inflow']['value']=='94.75'
    with database.connect() as connection:
        original=RefundImportRepository(connection).original(station,'fuel','2026-09-28')
        assert '已支付' in original['payload_json']
