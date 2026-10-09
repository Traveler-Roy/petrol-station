from copy import deepcopy
from datetime import date
from decimal import Decimal
from urllib.parse import quote

from fastapi.testclient import TestClient
import pytest

from petrol_station_app.app import app
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.operational_analysis_service import OperationalAnalysisService, prior_calendar_days
from petrol_station_app.analysis_configuration_service import AnalysisConfigurationService
from petrol_station_app.revision_service import RevisionConflictError
from test_financial_fact_service import station, data


def test_period_finance_price_decomposition_and_cash_are_distinct(station):
    service = FinancialFactService()
    previous = data()
    service.save(station, '2026-09-29', previous, 0, '合成上期')
    current = deepcopy(previous)
    current['pumps'][0]['gross_liters'] = '13'
    current['price_tiers'][0].update(unit_price='11', net_liters='12')
    current['settlements'][0]['fuel_sales'] = '112'
    service.save(station, '2026-09-30', current, 0, '合成本期')
    result = OperationalAnalysisService().compare(station, '2026-09-30', '2026-09-30', '2026-09-29', '2026-09-29')
    assert result['completeness']['complete']
    assert result['current']['paid_amount'] == '132.00'
    assert result['current']['net_cash_inflow'] == '212.00'
    assert result['current']['fuel_order_count'] == 1
    effect = result['price_analysis']['oils'][0]
    assert effect['price_effect'] == '12.00'
    assert effect['volume_effect'] == '20.00'
    assert effect['receivable_change'] == '32.00'
    assert effect['rounding_difference'] == '0.00'
    assert result['price_analysis']['discount_change'] == '0.00'
    assert Decimal(result['comparison']['paid_amount']['relative_change']) == Decimal('.32')
    headers = {'X-Station': quote(station, safe='')}
    response = TestClient(app).get('/api/analytics/period-comparison', headers=headers, params={
        'current_start':'2026-09-30', 'current_end':'2026-09-30',
        'previous_start':'2026-09-29', 'previous_end':'2026-09-29', 'cutoff':'2026-09-30'})
    assert response.status_code == 200
    assert response.json()['price_analysis'] == result['price_analysis']


def test_missing_day_and_unconfirmed_prices_never_become_zero(station):
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成确认')
    service = OperationalAnalysisService()
    result = service.compare(station, '2026-09-28', '2026-09-30', '2026-09-29', '2026-09-29')
    assert result['current']['completeness']['missing_days'] == ['2026-09-28']
    assert result['current']['completeness']['unconfirmed_days'] == ['2026-09-29']
    assert result['current']['paid_amount'] is None
    assert result['comparison']['paid_amount']['status'] == 'unavailable'
    assert not result['price_analysis']['oils'][0]['can_calculate']
    headers = {'X-Station': quote(station, safe='')}
    response = TestClient(app).get('/api/analytics/year-over-year', headers=headers,
                                   params={'start':'2026-09-30', 'end':'2026-09-30', 'cutoff':'2026-09-29'})
    assert response.status_code == 422
    assert '截止日' in response.json()['detail']


def test_zero_base_is_new_but_zero_quantity_price_cannot_be_invented(station):
    zero = data()
    zero['pumps'][0].update(gross_liters='1', returned_liters='1')
    zero['price_tiers'][0]['net_liters'] = '0'
    for row in zero['settlements']:
        row.update(fuel_sales='0', recharge_principal='0', recharge_bonus='0')
    service = FinancialFactService()
    service.save(station, '2026-09-29', zero, 0, '合成真实零')
    service.save(station, '2026-09-30', data(), 0, '合成销售')
    result = OperationalAnalysisService().compare(station, '2026-09-30', '2026-09-30', '2026-09-29', '2026-09-29')
    assert result['previous']['paid_amount'] == '0.00'
    assert result['comparison']['paid_amount']['status'] == 'new'
    assert result['comparison']['paid_amount']['relative_change'] is None
    assert result['previous']['oil_metrics']['92#']['weighted_price'] is None
    assert not result['price_analysis']['oils'][0]['can_calculate']


def test_same_calendar_year_comparison_deduplicates_leap_destination(station):
    assert prior_calendar_days(['2024-02-28', '2024-02-29', '2024-03-01']) == ['2023-02-28', '2023-03-01']
    result = OperationalAnalysisService().compare(station, '2024-02-28', '2024-03-01', year_over_year=True)
    assert result['previous']['business_dates'] == ['2023-02-28', '2023-03-01']
    assert result['previous']['completeness']['missing_days'] == ['2023-02-28', '2023-03-01']
    assert result['previous']['paid_amount'] is None
    assert result['current']['business_dates'] == ['2024-02-28', '2024-02-29', '2024-03-01']
    with pytest.raises(ValueError):
        OperationalAnalysisService().compare(station, '2026-09-30', '2026-09-29', '2026-09-29', '2026-09-29')


def test_compare_requires_explicit_station_and_isolates_other_station(station):
    FinancialFactService().save(station, '2026-09-30', data(), 0, '合成确认')
    from station_client import provision_station
    other = '对比隔离站'
    provision_station(other)
    result = OperationalAnalysisService().compare(other, '2026-09-30', '2026-09-30', '2026-09-29', '2026-09-29')
    assert result['current']['paid_amount'] is None
    response = TestClient(app).get('/api/analytics/period-comparison', params={
        'current_start':'2026-09-30', 'current_end':'2026-09-30',
        'previous_start':'2026-09-29', 'previous_end':'2026-09-29'})
    assert response.status_code == 409


def test_month_targets_use_full_month_denominator_and_require_audited_revision(station, monkeypatch, tmp_path):
    import pandas as pd
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    from petrol_station_app.models import OrderWorkbook
    from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
    from petrol_station_app import database
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(self, 'today', today or (lambda: date(2026, 10, 1))))
    workbook = OrderWorkbook('october.xlsx', pd.DataFrame([{'订单号':'十月合成', '支付时间':'2026-10-01 10:00:00',
        '实付金额':100, '油量(升)':10, '订单状态':'已支付', '消单状态':'已消单', '油号':'92#'}]), pd.DataFrame(), pd.DataFrame(), [])
    OrderImportWorkflowService().record('october.xlsx', 'october-target-test', tmp_path/'october.xlsx', {'2026-10-01':workbook}, station)
    FinancialFactService().save(station, '2026-10-01', data(), 0, '十月确认')
    configuration = AnalysisConfigurationService()
    saved = configuration.save_target(station, '2026-10', {'sales_settlement':'1000', 'volume_liters':'100'}, 0, '合成整月目标')
    assert saved['revision'] == 1 and saved['data']['sales_settlement'] == '1000'
    progress = OperationalAnalysisService().monthly_progress(station, '2026-10-01')
    assert progress['metrics']['sales_settlement']['actual'] == '100.00'
    assert Decimal(progress['metrics']['sales_settlement']['completion_ratio']) == Decimal('0.1')
    assert Decimal(progress['metrics']['volume_liters']['completion_ratio']) == Decimal('0.1')
    with pytest.raises(RevisionConflictError):
        configuration.save_target(station, '2026-10', {'sales_settlement':'2000'}, 0, '旧窗口')
    with pytest.raises(ValueError):
        configuration.save_target(station, '2026-10', {'sales_settlement':'2000'}, 1, '')
    with database.connect() as connection:
        row = connection.execute("SELECT payload_json,reason FROM business_fact_revisions WHERE station_name=? AND object_type='monthly_target'", (station,)).fetchone()
        assert 'after' in row[0] and row[1] == '合成整月目标'
    configuration.save_target(station, '2026-10', {'sales_settlement':'0'}, 1, '合成零目标')
    assert OperationalAnalysisService().monthly_progress(station, '2026-10-01')['metrics']['sales_settlement']['completion_ratio'] is None
    assert OperationalAnalysisService().monthly_progress(station, '2026-09-30')['metrics']['sales_settlement']['target'] is None


def test_crew_closed_date_boundaries_overlap_unmatched_and_fact_cutoff(station, monkeypatch, tmp_path):
    import pandas as pd
    from petrol_station_app.models import OrderWorkbook
    from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
    from petrol_station_app.analytics_query_service import AnalyticsQueryService
    configuration = AnalysisConfigurationService()
    configuration.save_mapping(station, 'old', {'attendant':'合成员工', 'crew':'早班', 'start_date':'2026-09-01', 'end_date':'2026-09-29'}, 0, '合成早班')
    configuration.save_mapping(station, 'new', {'attendant':'合成员工', 'crew':'晚班', 'start_date':'2026-09-30'}, 0, '合成晚班')
    with pytest.raises(ValueError, match='重叠'):
        configuration.save_mapping(station, 'overlap', {'attendant':'合成员工', 'crew':'重复班', 'start_date':'2026-09-29', 'end_date':'2026-09-30'}, 0, '不能重叠')
    with pytest.raises(RevisionConflictError):
        configuration.save_mapping(station, 'new', {'attendant':'合成员工', 'crew':'新班', 'start_date':'2026-09-30'}, 0, '旧修订')
    for day, number in [('2026-09-29','001'), ('2026-09-30','002')]:
        workbook = OrderWorkbook(number+'.xlsx', pd.DataFrame([{'订单号':'班组'+number, '支付时间':day+' 10:00:00',
            '加油员':'合成员工', '实付金额':'50.01', '油量(升)':'5.001', '订单状态':'已支付', '消单状态':'已消单', '油号':'92#'}]), pd.DataFrame(), pd.DataFrame(), [])
        OrderImportWorkflowService().record(number+'.xlsx', 'crew-'+number, tmp_path/(number+'.xlsx'), {day:workbook}, station)
    result = OperationalAnalysisService().crew_results(station, '2026-09-29', '2026-09-30')
    groups = {row['label']:row for row in result['groups']}
    assert groups['早班']['order_volume_liters'] == '5.001'
    assert groups['晚班']['order_sales_settlement'] == '50.01'
    assert groups['未匹配']['order_count'] == 2
    previous = OperationalAnalysisService().crew_results(station, '2026-09-29', '2026-09-29')
    assert '晚班' not in [row['label'] for row in previous['groups']]
    assert previous['mapping_revisions'] == {'old':1}
    with pytest.raises(ValueError, match='截止日'):
        OperationalAnalysisService().crew_results(station, '2026-09-29', '2026-09-30', '2026-09-29')
    cached = AnalyticsQueryService().load_v2(station, '2026-09-30')
    configuration.save_mapping(station, 'new', {'attendant':'合成员工', 'crew':'修订班', 'start_date':'2026-09-30'}, 1, '合成修订')
    changed = AnalyticsQueryService().load_v2(station, '2026-09-30')
    assert changed['operations']['crew_results']['mapping_revisions']['new'] == 2
    assert cached['operations']['crew_results']['mapping_revisions']['new'] == 1
