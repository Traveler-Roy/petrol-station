"""Customer payment receivable follows paid orders, independently of pump tiers."""
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest
from openpyxl import load_workbook

from petrol_station_app import database
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_application_service import ReportApplicationService
from test_financial_fact_service import station, data
from station_client import provision_station

DAY = '2026-09-30'


def add_orders(station, tmp_path, amounts, day=DAY):
    rows = [{'订单号':uuid4().hex, '支付时间':day+' 10:00:00',
             '订单状态':status, '消单状态':'未消单', '支付方式':'未映射的付款方式',
             '应付金额':999, '实付金额':amount, '油号':'92#', '油量(升)':1}
            for status, amount in amounts]
    workbook = OrderWorkbook('paid-orders.xlsx', pd.DataFrame(rows), pd.DataFrame(), pd.DataFrame(), [])
    return OrderImportWorkflowService().record(
        'paid-orders.xlsx', uuid4().hex, tmp_path/'paid-orders.xlsx', {day:workbook}, station)


def test_preview_and_export_use_paid_amount_without_changing_volume_or_facts(station, tmp_path):
    add_orders(station, tmp_path, [('已支付',12.34), ('已支付',0), ('已取消',20),
                                  ('已退款',30), ('部分退款',40), ('待支付',50), ('未知状态',60)])
    other = '隔离站-'+uuid4().hex
    provision_station(other)
    add_orders(other, tmp_path, [('已支付',777)])
    facts = data()
    facts['price_tiers'][0]['unit_price'] = '20'  # pump receivable 200, orders 112.34
    service = FinancialFactService()
    service.save(station, DAY, facts, 0, '独立泵码及价档')
    before = service.view(station, DAY)
    preview = BusinessDayApplicationService().report_preview(station, DAY)
    table = preview['payment']['customer_block']
    due = table['rows'][0][2]
    assert Decimal(due['value']) == Decimal('112.34')
    assert '已支付' in due['source'] and '实付金额' in due['source']
    assert not due.get('editable') and 'fact_target' not in due
    assert Decimal(table['rows'][0][1]['value']) == 10  # keep pump quantity
    assert Decimal(table['rows'][0][table['headers'].index('差额(优惠金额）')]['value']) == Decimal('12.34')
    assert Decimal(before['settlement']['metrics']['fuel_receivable']['value']) == 200
    assert Decimal(service.view(station,'2026-09-29')['order_report_reference']['fuel_paid_amount']) == 100
    assert before['order_report_reference']['paid_fuel_order_count'] == 3
    result = ReportApplicationService().generate(station, DAY, 'preview', {}, None)
    path = Path(next(item['path'] for item in result['files'] if item['type']=='payment_detail'))
    book = load_workbook(path, data_only=True)
    ws = book['班结收款明细']
    assert ws['C4'].value == 112.34 and ws['B4'].value == 10
    assert ws['Q4'].value == 12.34
    assert ws['C8'].value == float(Decimal(table['total_row'][2]['value']))
    book.close()
    after = service.view(station, DAY)
    assert after['data'] == before['data'] and after['revision'] == before['revision']
    # All source rows remain stored, including excluded statuses.
    with database.connect() as connection:
        count = connection.execute('SELECT COUNT(*) FROM order_records r JOIN business_days d '
            'ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?', (station,DAY)).fetchone()[0]
    assert count == 8


@pytest.mark.parametrize('value', [None, 'NaN', -1])
def test_invalid_paid_amount_is_missing_not_partial_sum_or_pump_fallback(station, tmp_path, value):
    add_orders(station, tmp_path, [('已支付',value)])
    FinancialFactService().save(station, DAY, data(), 0, '泵码仍完整')
    preview = BusinessDayApplicationService().report_preview(station, DAY)
    due = preview['payment']['customer_block']['rows'][0][2]
    assert due['value'] is None and due['missing']


def test_zero_successes_is_zero_but_absent_fuel_source_is_missing(station, tmp_path):
    day = '2026-09-28'
    add_orders(station, tmp_path, [('已取消',123), ('已退款',100)], day=day)
    view = FinancialFactService().view(station, day)
    assert view['order_report_reference']['fuel_paid_amount'] == '0.00'
    assert view['order_report_reference']['paid_fuel_order_count'] == 0
    absent = FinancialFactService().view(station, '2026-09-27')
    assert absent['order_report_reference']['fuel_paid_amount'] is None
