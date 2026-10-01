"""Business expectations for confirmed finance comparisons and team assignment."""
from datetime import date
import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database
from petrol_station_app.app import app
from petrol_station_app.business_day_repository import BusinessDayRepository
from petrol_station_app.financial_fact_repository import FinancialFactRepository
from petrol_station_app.operating_analysis_repository import install_operating_analysis_schema
from petrol_station_app.operating_analysis_service import OperatingAnalysisService
from petrol_station_app.revision_service import RevisionConflictError
from petrol_station_app.settlement_calculator import FinancialValidationError
from station_client import provision_station


@pytest.fixture
def context(tmp_path,monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    station = '经营分析-'+uuid4().hex
    provision_station(station)
    with database.connect() as connection:
        install_operating_analysis_schema(connection)
        FinancialFactRepository(connection).save_channel(station,'cash',{'label':'现金','kind':'receipt','active':True,'display_order':1,'keywords':['现金']},0)
    return station,OperatingAnalysisService(today=lambda:date(2026,9,30))


def seed(station,day,quantity='10',price='8',paid='75',discount='5',attendant='001',**payload_changes):
    with database.connect() as connection:
        day_id = BusinessDayRepository(connection).ensure_day(station,day,'2026-09-30 12:00:00')
        batch = uuid4().hex
        connection.execute('INSERT INTO order_import_batches(id,filename,file_hash,station_name,stored_path,created_at) VALUES (?,?,?,?,?,?)',(batch,'isolated.xlsx',batch,station,'/tmp/isolated.xlsx','2026-09-30 12:00:00'))
        payload = {'订单号':batch,'支付时间':day+' 12:00:00','订单状态':'已支付','消单状态':'已消单','油号':'92#','油量(升)':quantity,'实付金额':paid,'加油员':attendant,**payload_changes}
        connection.execute('INSERT INTO order_records(business_day_id,import_batch_id,order_type,order_no,payment_time,payload_json,created_at) VALUES (?,?,?,?,?,?,?)',(day_id,batch,'fuel',batch,day+' 12:00:00',json.dumps(payload,ensure_ascii=False),'2026-09-30 12:00:00'))
        facts = {'confirmed':True,'source':'确认测试班报','pumps':[{'oil':'92#','gross_liters':quantity,'returned_liters':'0'}],
            'price_tiers':[{'oil':'92#','net_liters':quantity,'unit_price':price}],
            'settlements':[{'channel_id':'cash','fuel_sales':paid,'non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'}],
            'discount_amount':discount,'discount_source':'优惠记录'}
        FinancialFactRepository(connection).save_facts(day_id,facts,1,'2026-09-30 12:00:00')
    return day_id


def test_compare_confirmed_finance_and_price_decomposition(context):
    station,service=context
    seed(station,'2025-09-30',quantity='10',price='8',paid='75',discount='5')
    seed(station,'2026-09-30',quantity='12',price='9',paid='100',discount='8')
    result=service.compare(station,'2026-09-30','2026-09-30','2025-09-30','2025-09-30','2026-09-30')
    assert result['current']['metrics']['sales_settlement']['value']=='100.00'
    assert result['changes']['sales_settlement']['absolute_change']=='25.00'
    assert result['current']['order_count']==1
    oil=result['oil_price_factors']['oils'][0]
    assert oil['price_effect']=='12.00'
    assert oil['volume_effect']=='16.00'
    assert oil['receivable_change']=='28.00'
    assert oil['rounding_residual']=='0.00'
    assert result['oil_price_factors']['discount_change']['absolute_change']=='3.00'


def test_missing_day_keeps_subtotal_but_no_fake_complete_total_or_growth(context):
    station,service=context
    seed(station,'2026-09-29')
    seed(station,'2025-09-29')
    result=service.compare(station,'2026-09-29','2026-09-30','2025-09-29','2025-09-30')
    assert result['current']['missing_dates']==['2026-09-30']
    assert result['current']['metrics']['net_liters']['value'] is None
    assert result['current']['metrics']['net_liters']['observed_subtotal']=='10'
    assert result['changes']['net_liters']['status']=='insufficient'
    assert result['current']['order_count'] is None
    assert result['current']['observed_order_count']==1


def test_zero_baseline_is_new_and_zero_values_remain_present(context):
    station,service=context
    seed(station,'2025-09-30',quantity='0',paid='0',discount='0')
    seed(station,'2026-09-30')
    result=service.year_over_year(station,'2026-09-30','2026-09-30')
    assert result['previous']['metrics']['sales_settlement']['value']=='0.00'
    assert result['changes']['sales_settlement']['status']=='new'
    assert result['changes']['sales_settlement']['percent_change'] is None
    assert result['oil_price_factors']['oils'][0]['price_effect'] is None


def test_leapday_maps_to_prior_month_end_without_doublecount(context):
    station,service=context
    seed(station,'2024-02-28',paid='10',quantity='1',price='10',discount='0')
    seed(station,'2024-02-29',paid='20',quantity='2',price='10',discount='0')
    seed(station,'2023-02-28',paid='5',quantity='0.5',price='10',discount='0')
    result=service.year_over_year(station,'2024-02-28','2024-02-29','2024-02-29')
    assert result['previous']['dates']==['2023-02-28']
    assert result['previous']['metrics']['sales_settlement']['value']=='5.00'
    assert result['current']['metrics']['sales_settlement']['value']=='30.00'


def test_future_cutoff_and_future_interval_are_rejected(context):
    station,service=context
    with pytest.raises(FinancialValidationError):
        service.overview(station,'2026-10-01')
    with pytest.raises(FinancialValidationError):
        service.compare(station,'2026-09-30','2026-09-30','2026-10-01','2026-10-01','2026-09-30')
    with pytest.raises(FinancialValidationError):
        service.compare(station,'2026-09-30','2026-09-29','2025-09-29','2025-09-30')


def test_month_target_is_full_month_not_daily_prorated(context):
    station,service=context
    seed(station,'2026-09-01',paid='100',quantity='10',price='10',discount='0')
    seed(station,'2026-09-02',paid='200',quantity='20',price='10',discount='0')
    service.save_target(station,'2026-09',{'sales_settlement_target':'1000','net_liters_target':'100','source':'月计划'},0,'录入月计划')
    result=service.overview(station,'2026-09-02')
    assert result['target_progress']['sales_settlement']['completion_percent']=='30.00'
    assert result['target_progress']['net_liters']['completion_percent']=='30.00'
    assert result['current']['metrics']['sales_settlement']['value']=='300.00'
    # An order after selected cutoff cannot enter the selected period.
    seed(station,'2026-09-03',paid='9999')
    assert service.overview(station,'2026-09-02')['target_progress']['sales_settlement']['actual']=='300.00'


def test_missing_target_zero_target_and_missing_days_provide_reasons(context):
    station,service=context
    assert service.overview(station,'2026-09-01')['target_progress']['sales_settlement']['reason']=='缺少月目标'
    service.save_target(station,'2026-09',{'sales_settlement_target':'0','net_liters_target':'100','source':'计划'},0,'记录零目标')
    result=service.overview(station,'2026-09-01')
    assert '为零' in result['target_progress']['sales_settlement']['reason']
    assert result['target_progress']['net_liters']['reason']=='当月样本不足'
    assert result['target_progress']['net_liters']['completion_percent'] is None


def test_target_revision_reason_and_audit_station_isolation(context):
    station,service=context
    data={'sales_settlement_target':'100','net_liters_target':None,'source':'计划'}
    with pytest.raises(FinancialValidationError):
        service.save_target(station,'2026-09',data,0,'')
    with pytest.raises(FinancialValidationError):
        service.save_target(station,'2026-09',data,None,'计划')
    before=service._revision()
    service.save_target(station,'2026-09',data,0,'初次录入')
    assert service._revision()>before
    with pytest.raises(RevisionConflictError):
        service.save_target(station,'2026-09',data,0,'旧窗口')
    service.save_target(station,'2026-09',{**data,'sales_settlement_target':'200'},1,'修订计划')
    other='其他-'+uuid4().hex;provision_station(other)
    assert service.target(other,'2026-09')['data'] is None
    with database.connect() as connection:
        rows=connection.execute("SELECT payload_json,reason,source_id FROM business_fact_revisions WHERE station_name=? AND object_type='monthly_target' ORDER BY id",(station,)).fetchall()
        assert len(rows)==2
        assert json.loads(rows[1][0])['before']['sales_settlement_target']=='100'
        assert json.loads(rows[1][0])['after']['sales_settlement_target']=='200'
        assert rows[1][1]=='修订计划'
        assert rows[1][2]=='计划'


def mapping(attendant='001',team='早班',start='2026-09-01',end=None):
    return {'attendant':attendant,'team_name':team,'effective_from':start,'effective_to':end,'source':'排班登记'}


def test_team_effective_dates_nonoverlap_and_unmatched_orders(context):
    station,service=context
    service.save_mapping(station,mapping(end='2026-09-01'),0,'历史班次')
    service.save_mapping(station,mapping(team='晚班',start='2026-09-02'),0,'新班次')
    with pytest.raises(FinancialValidationError):
        service.save_mapping(station,mapping(start='2026-09-01',end='2026-09-02'),0,'重叠班次')
    seed(station,'2026-09-01',quantity='10',paid='75')
    seed(station,'2026-09-02',quantity='20',paid='150')
    seed(station,'2026-09-02',quantity='5',paid='30',attendant='未知')
    result=service.overview(station,'2026-09-02')['teams']
    by_team={row['team_name']:row for row in result['teams']}
    assert by_team['早班']['order_liters']=='10'
    assert by_team['晚班']['order_liters']=='20'
    assert result['unmatched']['order_count']==1
    assert result['unmatched']['sales_settlement']=='30.00'
    assert result['reference']
    assert '不分摊泵码量' in result['source']


def test_team_missing_order_money_does_not_default_to_zero(context):
    station,service=context
    service.save_mapping(station,mapping(),0,'班组')
    seed(station,'2026-09-01',**{'实付金额':None})
    teams=service.overview(station,'2026-09-01')['teams']
    assert teams['teams'][0]['sales_settlement'] is None
    assert teams['teams'][0]['missing_order_ids']


def test_team_revision_and_cross_station_key_cannot_be_used(context):
    station,service=context
    result=service.save_mapping(station,mapping(),0,'班组')
    key=result['mapping_key']
    with pytest.raises(RevisionConflictError):
        service.save_mapping(station,mapping(),0,'旧窗口',key)
    other='隔离-'+uuid4().hex;provision_station(other)
    with pytest.raises(FinancialValidationError):
        service.save_mapping(other,mapping(),1,'跨站修改',key)
    assert service.mappings(other)['mappings']==[]


def test_missing_price_makes_decomposition_unavailable(context):
    station,service=context
    seed(station,'2025-09-30')
    day_id=seed(station,'2026-09-30')
    with database.connect() as connection:
        repo=FinancialFactRepository(connection);facts=repo.facts(day_id)['data'];facts['price_tiers'][0]['unit_price']=None;repo.save_facts(day_id,facts,2,'test')
    result=service.year_over_year(station,'2026-09-30','2026-09-30')
    assert result['oil_price_factors']['oils'][0]['price_effect'] is None
    assert result['current']['metrics']['fuel_receivable']['value'] is None


def test_snapshot_revision_change_rejects_mixed_analysis(context,monkeypatch):
    station,service=context
    seed(station,'2026-09-30')
    original=service.financial.view
    def changed(*args):
        value=original(*args)
        with database.connect() as connection:
            connection.execute('UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1')
        return value
    monkeypatch.setattr(service.financial,'view',changed)
    with pytest.raises(RevisionConflictError):
        service.compare(station,'2026-09-30','2026-09-30','2026-09-30','2026-09-30')


def test_multiple_tiers_rounding_residual_is_explicit(context):
    station,service=context
    seed(station,'2025-09-30',quantity='1',price='0.01',paid='0.01',discount='0')
    day_id=seed(station,'2026-09-30',quantity='1',price='0.01',paid='0.02',discount='0')
    with database.connect() as connection:
        repo=FinancialFactRepository(connection);facts=repo.facts(day_id)['data'];facts['price_tiers']=[{'oil':'92#','net_liters':'0.5','unit_price':'0.01'},{'oil':'92#','net_liters':'0.5','unit_price':'0.01'}];repo.save_facts(day_id,facts,2,'test')
    result=service.year_over_year(station,'2026-09-30','2026-09-30')
    oil=result['oil_price_factors']['oils'][0]
    assert oil['price_effect']=='0.00'
    assert oil['volume_effect']=='0.00'
    assert oil['receivable_change']=='0.01'
    assert oil['rounding_residual']=='0.01'


def test_http_requires_station_and_preserves_revision_detail(context):
    from urllib.parse import quote
    station,service=context
    request={'data':{'sales_settlement_target':'100','source':'计划'},'expected_revision':0,'reason':'录入'}
    client=TestClient(app)
    response=client.put('/api/analytics/targets/2026-09',json=request)
    assert response.status_code==409
    headers={'X-Station':quote(station,safe='')}
    response=client.put('/api/analytics/targets/2026-09',json=request,headers=headers)
    assert response.status_code==200
    assert response.json()['revision']==1
    response=client.put('/api/analytics/targets/2026-09',json=request,headers=headers)
    assert response.status_code==409
    assert response.json()['detail']['code']=='revision_conflict'
    response=client.get('/api/analytics/compare?start=2026-09-30&end=2026-09-29&previous_start=2025-09-29&previous_end=2025-09-30',headers=headers)
    assert response.status_code==422


def test_recharge_only_confirmed_zero_fuel_day_is_complete_sample(context):
    station,service=context
    day_id=seed(station,'2026-09-30',quantity='0',paid='0',discount='0')
    with database.connect() as connection:
        connection.execute("UPDATE order_records SET order_type='recharge' WHERE business_day_id=?",(day_id,))
    result=service.compare(station,'2026-09-30','2026-09-30','2026-09-30','2026-09-30')
    assert result['current']['missing_dates']==[]
    assert result['current']['order_count']==0  # Recharge excluded from sales orders.
    assert result['current']['metrics']['net_liters']['value']=='0'
    assert result['current']['metrics']['sales_settlement']['value']=='0.00'
    assert result['current']['complete']


def test_refunded_store_requires_valid_original_payment_evidence(context):
    station,service=context
    day_id=seed(station,'2026-09-30',**{'订单状态':'已部分退款'})
    with database.connect() as connection:
        connection.execute("UPDATE order_records SET order_type='store' WHERE business_day_id=?",(day_id,))
    result=service.compare(station,'2026-09-30','2026-09-30','2026-09-30','2026-09-30')
    assert result['current']['order_count']==1
    with database.connect() as connection:
        row=connection.execute('SELECT id,payload_json FROM order_records WHERE business_day_id=?',(day_id,)).fetchone()
        payload=json.loads(row['payload_json']);payload['支付时间']='来源日期缺失'
        connection.execute('UPDATE order_records SET payload_json=? WHERE id=?',(json.dumps(payload,ensure_ascii=False),row['id']))
    result=service.compare(station,'2026-09-30','2026-09-30','2026-09-30','2026-09-30')
    assert result['current']['missing_dates']==['2026-09-30']
    assert result['current']['observed_order_count']==0


def test_team_start_date_is_required_not_silently_today(context):
    station,service=context
    with pytest.raises(ValueError):
        service.save_mapping(station,{**mapping(),'effective_from':''},0,'缺开始日')
    with pytest.raises(ValueError):
        service.compare(station,'','2026-09-30','2025-09-30','2025-09-30')
