import json
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor

import pytest
from decimal import Decimal

import pandas as pd

from test_financial_fact_service import data, station
from petrol_station_app.analytics_query_service import AnalyticsQueryService
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.source_payment_channels import effective_order

DAY = '2026-09-30'


def test_followed_merge_preserves_previous_volume_in_preview_and_excel(station):
    svc = FinancialFactService()
    prior = data()
    prior['pumps'] = [{'oil':'92#','gross_liters':'15','returned_liters':'0'}]
    prior['price_tiers'] = [{'oil':'92#','unit_price':'10','net_liters':'7'}, {'oil':'92#','unit_price':'11','net_liters':'8'}]
    svc.save(station, '2026-09-29', prior, 0, '合成前日')
    current = data()
    current['price_tiers'] = [{'oil':'92#','report_tier_id':'merged','unit_price':'10.5','net_liters':'10',
        'report_merge_sources':[{'id':'a','unit_price':'10','net_liters':'5'},{'id':'b','unit_price':'11','net_liters':'5'}]}]
    svc.save(station, DAY, current, 0, '合成合并结果')
    preview = BusinessDayApplicationService().report_preview(station, DAY)
    sheet = next(s for s in preview['printable_sheets']['sales'] if s['name']=='快报明细')
    cells = {c['address']:c['value'] for row in sheet['rows'] for c in row['cells']}
    print('quick detail', {k:cells.get(k) for k in ('B3','C3','E3','F3','E4')})
    assert Decimal(str(cells['E6'])) == 15
    assert Decimal(str(cells['F6'])) == -5
    from petrol_station_app.report_application_service import ReportApplicationService
    from openpyxl import load_workbook
    output = ReportApplicationService().generate(station, DAY, 'preview', {}, None)
    book = load_workbook(next(f['path'] for f in output['files'] if f['type']=='sales_daily'),data_only=True)
    try:
        assert [book['快报明细'][k].value for k in ('E6','F6')] == [15,-5]
    finally:
        book.close()


def test_store_pickup_counts_in_payment_breakdown(station, tmp_path):
    order = {'订单号':'store-a','支付时间':DAY+' 10:00:00','支付方式':'cash柜台','订单状态':'已取货',
             '商品名称':'合成矿泉水','数量':1,'应付金额':80,'实付金额':80}
    assert effective_order('store', order)
    workbook = OrderWorkbook('synthetic-store.xlsx', pd.DataFrame(), pd.DataFrame(), pd.DataFrame([order]), ['便利店'])
    OrderImportWorkflowService().record('synthetic-store.xlsx','unique-store-a',tmp_path/'store.xlsx',{DAY:workbook},station)
    svc = FinancialFactService()
    facts = data()
    facts['settlements'][0]['non_oil_sales'] = '80'
    svc.save(station, DAY, facts, 0, '合成核对')
    dashboard = AnalyticsQueryService().load_selected_day(station,DAY)
    rows = dashboard['fact_breakdowns']['payment']
    cash = next(r for r in rows if r['channel_id']=='cash')
    print('store payment', cash['paid_amount'], cash['orders'])
    assert Decimal(cash['paid_amount']) == 160 and cash['orders'] == 1


def test_financial_day_has_matching_detail_total_and_daily_average(station, tmp_path):
    no_orders = '2026-09-28'
    svc = FinancialFactService()
    svc.save(station, no_orders, data(), 0, '只有确认财务')
    dashboard = AnalyticsQueryService().load_selected_day(station,DAY)
    summary = dashboard['rolling_30_summary']
    series = dashboard['daily_series_30']
    print('rolling', summary['paid_amount'], list(summary['completeness']['sources']), [(r['business_date'],r['paid_amount']) for r in series])
    assert no_orders in summary['completeness']['sources']
    assert next(row for row in series if row['business_date']==no_orders)['paid_amount'] == '100.00'
    import subprocess
    chart_input = {key:dashboard.get(key) for key in ('data_quality','daily_series_30','rolling_30_summary','current_business_date','current_day_summary')}
    code = "import {trendPeriod} from './frontend/analytics-trend-model.js'; console.log(JSON.stringify(trendPeriod(JSON.parse(process.argv[1]),'month')));"
    chart = json.loads(subprocess.check_output(['node','--experimental-default-type=module','--input-type=module','-e',code,
        json.dumps(chart_input,default=list)],text=True))
    row = next(r for r in chart['rows'] if r['date']==no_orders)
    print('frontend trend row', row, 'sum', chart['totals']['paid_amount'])
    assert row['paid_amount'] == '100.00' and chart['totals']['paid_amount']=='100.00'
    print('partial daily average', summary['average_paid_per_business_day'], len(summary['completeness']['missing_days']))
    assert summary['average_paid_per_business_day']=='100.00' and summary['average_basis_days']['paid_amount']==1 and len(summary['completeness']['missing_days'])==27


def test_old_sales_window_cannot_pin_stale_handover_quantity(station):
    svc = FinancialFactService()
    initial = svc.save(station, DAY, data(), 0, '合成确认')
    sales = svc.view(station, DAY)
    draft = deepcopy(initial['data'])
    draft['price_tiers'][0]['net_liters'] = '20'
    saved = svc.save(station, DAY, draft, initial['revision'], '窗口甲更新价档', report_scope='handover',
                     expected_report_token=initial['report_tokens']['handover'])
    stale = deepcopy(sales['data'])
    stale['sales_price_rows'][0]['unit_price'] = '9'
    from petrol_station_app.revision_service import RevisionConflictError
    with pytest.raises(RevisionConflictError):
        svc.save(station, DAY, stale, sales['revision'], '窗口乙只改价', report_scope='sales',
                 expected_report_token=sales['report_tokens']['sales'])
    current = svc.view(station, DAY)
    assert current['data']['sales_price_rows'] == saved['data']['sales_price_rows']
    assert current['data']['sales_price_rows'][0]['net_liters'] == '20'
    assert current['sales_follow_handover']


def test_mixed_pumps_keep_their_basis_after_tiers_merge(station):
    import subprocess
    from pathlib import Path
    root = Path.cwd()
    facts = data()
    facts['pumps'] = [{'oil':'92#','report_row_id':'linked','gross_liters':'10','returned_liters':'0'},
                      {'oil':'92#','gross_liters':'20','returned_liters':'0'}]
    facts['price_tiers'] = [{'oil':'92#','report_row_id':'linked','unit_price':'10','net_liters':'10'},
                           {'oil':'92#','report_tier_id':'unlinked','unit_price':'11','net_liters':'5'}]
    svc = FinancialFactService()
    before = svc.save(station, DAY, facts, 0, '合成混合走字')
    script = """import {prepareMerge,applyMerge} from './frontend/report-row-merge.js';
    const doc=JSON.parse(process.argv[1]);const plan=prepareMerge(doc,'price_tiers',[0,1]);
    console.log(JSON.stringify(applyMerge(doc,plan,'10',{},[])));"""
    merged = json.loads(subprocess.check_output(['node','--experimental-default-type=module','--input-type=module','-e',script,json.dumps(before['data'])],cwd=root,text=True))
    after = svc.save(station, DAY, merged, before['revision'], '合成只合并价档', report_scope='handover')
    print('pump net', before['settlement']['metrics']['net_liters']['value'], after['settlement']['metrics']['net_liters']['value'], after['data']['pumps'])
    assert before['settlement']['metrics']['net_liters']['value']=='30'
    assert after['settlement']['metrics']['net_liters']['value']=='30'
    assert after['data']['pumps']==before['data']['pumps']
    assert after['data']['price_tiers'][0]['net_liters']=='15'


def test_overview_reads_order_and_finance_in_one_snapshot(station, tmp_path, monkeypatch):
    from petrol_station_app.order_record_query_service import OrderRecordQueryService
    svc = FinancialFactService()
    saved = svc.save(station, DAY, data(), 0, '合成旧账')
    load_workbook = OrderRecordQueryService.load_business_day_workbook
    migrated = False

    import sqlite3
    from petrol_station_app.paths import database_path

    connection = sqlite3.connect(database_path())
    connection.execute('PRAGMA journal_mode=WAL')
    connection.close()

    def write_new_facts():
        order = {'订单号':'audit-later-order','支付时间': DAY+' 12:00:00', '支付方式':'现金', '实付金额':200,
                 '应付金额':200, '订单状态':'已支付', '油量(升)':20, '油号':'92#'}
        extra = OrderWorkbook('extra.xlsx', pd.DataFrame([order]), pd.DataFrame(), pd.DataFrame(), [])
        OrderImportWorkflowService().record('extra.xlsx', 'audit-unique-new-order', tmp_path/'extra.xlsx', {DAY:extra}, station)
        facts = data()
        facts['pumps'][0]['gross_liters'] = '31'
        facts['price_tiers'][0]['net_liters'] = '30'
        latest = svc.view(station,DAY)
        svc.save(station, DAY, facts, latest['revision'], '合成新账')

    def load_then_write(self, station_name, business_date):
        nonlocal migrated
        workbook = load_workbook(self, station_name, business_date)
        if business_date == DAY and not migrated:
            migrated = True
            with ThreadPoolExecutor(1) as worker:
                worker.submit(write_new_facts).result(timeout=10)
        return workbook

    monkeypatch.setattr(OrderRecordQueryService,'load_business_day_workbook',load_then_write)
    query = AnalyticsQueryService()
    chart = query.build_v2(station, DAY, selected_business_date=DAY)['current_day_summary']
    assert chart['fuel_order_count'] == 1 and chart['volume_liters'] == '10'
    assert chart['completeness']['sources'][DAY]['financial_revision'] == saved['revision']
    latest = query.build_v2(station, DAY, selected_business_date=DAY)['current_day_summary']
    assert latest['fuel_order_count'] == 2 and latest['volume_liters'] == '30'


def test_channel_rounding_difference_is_explained_in_preview_and_excel(station):
    svc = FinancialFactService()
    facts = data()
    facts['pumps'][0].update(gross_liters='1',returned_liters='0')
    facts['price_tiers'] = [{'oil':'92#','unit_price':'8.01','net_liters':'1',
        'report_channels':{'cash':'0.5','member':'0.5','bank':'0','third_party':'0'},
        'report_channel_prices':{'cash':'8.01','member':'8.01'}}]
    saved = svc.save(station, DAY, facts, 0, '合成精度边界')
    detail = BusinessDayApplicationService().report_preview(station, DAY)
    sheet = next(s for s in detail['printable_sheets']['handover'] if s['name']=='油交接班表')
    cells = {c['address']:c['value'] for row in sheet['rows'] for c in row['cells']}
    amounts = {key:cells[key] for key in ('J19','M19')}
    print('rounding basis', saved['settlement']['metrics']['fuel_receivable']['value'], amounts)
    assert Decimal(saved['settlement']['metrics']['fuel_receivable']['value']) == Decimal('8.01')
    assert sum(Decimal(str(v)) for v in amounts.values()) == Decimal('8.02')
    note = '渠道逐项舍入尾差 +0.01 元'
    price = next(c['descriptor'] for row in sheet['rows'] for c in row['cells'] if c['address']=='I19')
    assert price['rounding_note'] == note
    from petrol_station_app.report_application_service import ReportApplicationService
    from openpyxl import load_workbook
    output = ReportApplicationService().generate(station, DAY, 'preview', {}, None)
    book = load_workbook(next(f['path'] for f in output['files'] if f['type']=='shift_handover'),data_only=True)
    try:
        assert '尾差 +0.01 元' in book['油交接班表']['I19'].number_format
        assert Decimal(str(book['油交接班表']['I19'].value)) == Decimal('8.01')
    finally:
        book.close()
