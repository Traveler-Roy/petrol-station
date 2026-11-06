from copy import deepcopy
from datetime import date
import json
from uuid import uuid4
from urllib.parse import quote

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, migrations
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy, BusinessDateLockedError
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.revision_service import RevisionConflictError
from petrol_station_app.settlement_calculator import FinancialValidationError
from station_client import provision_station


@pytest.fixture
def station(tmp_path,monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,9,30))))
    name='确认财务-'+uuid4().hex
    provision_station(name)
    workbook=OrderWorkbook('synthetic.xlsx',pd.DataFrame([{'订单号':'原始订单', '支付时间':'2026-09-29 10:00:00',
        '应付金额':100,'实付金额':100,'油量(升)':10,'订单状态':'已支付','消单状态':'已消单','油号':'92#','手机号':'00138','客户子编号':'001'}]),pd.DataFrame(),pd.DataFrame(),[])
    OrderImportWorkflowService().record('synthetic.xlsx',uuid4().hex,tmp_path/'synthetic.xlsx',{'2026-09-29':workbook,'2026-09-30':workbook},name)
    service=FinancialFactService()
    for identifier,kind in [('cash','receipt'),('member','member')]:
        service.save_channel(name,identifier,{'label':identifier,'kind':kind,'active':True,'display_order':1,'keywords':[identifier]},0,'合成渠道')
    return name


def data():
    return {'source':'隔离确认资料', 'confirmed':True,
        'pumps':[{'oil':'92#','gross_liters':'11','returned_liters':'1'}],
        'price_tiers':[{'oil':'92#','unit_price':'10','net_liters':'10'}],
        'settlements':[{'channel_id':'cash','fuel_sales':'80','non_oil_sales':'0','recharge_principal':'100','recharge_bonus':'20'},
                       {'channel_id':'member','fuel_sales':'20','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'}],
        'discount_amount':'0','discount_source':'已确认零优惠'}


def order_id(station):
    with database.connect() as connection:
        return connection.execute('SELECT r.id FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?',(station,'2026-09-29')).fetchone()[0]


def refund(station,**changes):
    return {'source':'合成退款流水', 'source_event_id':'refund-01', 'original_order_record_id':order_id(station),
            'refunded_at':'2026-09-30 10:00:00','amount':'5','channel_id':'cash','original_fact_source':'原消费凭证',**changes}


def test_confirmed_facts_persist_as_text_revision_and_raw_orders_unchanged(station):
    service=FinancialFactService()
    before=service.readiness(station,'2026-09-30')
    assert not before['can_generate']
    assert before['message']=='数据缺失，无法进入下一步骤'
    saved=service.save(station,'2026-09-30',data(),0,'确认原始泵码与收款')
    assert saved['revision']==1
    assert saved['data']['pumps'][0]['gross_liters']=='11'
    ready=service.readiness(station,'2026-09-30')
    assert ready['financial_inputs_complete']
    assert ready['can_generate']
    assert ready['source_revision']>before['source_revision']
    assert ready['financial_rule_version']=='pump-settlement-v4-linked-pumps'
    assert ready['generated_financial_rule_version']=='pump-settlement-v4-linked-pumps'
    with database.connect() as connection:
        assert migrations.schema_version(connection)==migrations.CURRENT_SCHEMA_VERSION
        assert connection.execute('SELECT COUNT(*) FROM order_records').fetchone()[0]==2
        audit=connection.execute("SELECT payload_json,reason FROM business_fact_revisions WHERE object_type='financial_facts'").fetchone()
        assert 'before' in audit[0] and 'after' in audit[0]
        assert audit[1]=='确认原始泵码与收款'
    with pytest.raises(RevisionConflictError):
        service.save(station,'2026-09-30',data(),0,'第二窗口旧修订')
    assert service.view(station,'2026-09-30')['revision']==1


def test_new_station_has_stable_migrated_channels_and_unknown_goes_pending(station):
    service=FinancialFactService()
    channels=service.channels(station)['channels']
    assert any(r['label']=='本站会员卡消费' and r['kind']=='member' for r in channels)
    cash=next(r for r in channels if r['label']=='现金' and r['channel_id'].startswith('legacy-'))
    assert service.map_channel(station,'现金现场收款')==cash['channel_id']
    assert service.map_channel(station,'来源不明')=='other'
    other='相邻新站-'+uuid4().hex
    provision_station(other)
    assert next(r for r in service.channels(other)['channels'] if r['label']=='现金')['channel_id']==cash['channel_id']
    value=data();value['settlements'][0]['channel_id']='other'
    service.save(station,'2026-09-30',value,0,'未知渠道保留核对')
    assert not service.readiness(station,'2026-09-30')['financial_inputs_complete']


def test_first_report_save_records_system_origin_for_future_edit_markers(station):
    service = FinancialFactService()
    facts = data()
    facts['cumulative_before_92'] = '242.3292'
    service.save(station, '2026-09-30', facts, 0, '报表原格保存')
    with database.connect() as connection:
        audit = connection.execute("SELECT payload_json FROM business_fact_revisions WHERE object_type='financial_facts' AND business_date='2026-09-30'").fetchone()
    payload = json.loads(audit[0])
    assert payload['before'] is None
    assert payload['system_initial'].get('cumulative_before_92') is None
    assert payload['after']['cumulative_before_92'] == '242.3292'


def test_actual_partial_refunds_deduplicate_and_preserve_original_consumption(station):
    service=FinancialFactService()
    service.save(station,'2026-09-30',data(),0,'确认')
    event=service.save_refund(station,'2026-09-30',refund(station),0,'实际退款')
    repeat=service.save_refund(station,'2026-09-30',refund(station),0,'重复上传')
    assert repeat['duplicate'] and repeat['event_key']==event['event_key']
    service.save_refund(station,'2026-09-30',refund(station,source_event_id='refund-02',amount='2'),0,'第二部分退款')
    result=service.readiness(station,'2026-09-30')
    assert result['metrics']['actual_refunds']['value']=='7.00'
    assert result['metrics']['net_cash_inflow']['value']=='173.00'
    assert result['metrics']['fuel_settlement']['value']=='100.00'
    assert service.view(station,'2026-09-29')['refunds']==[]
    with database.connect() as connection:
        assert connection.execute('SELECT payload_json FROM order_records WHERE id=?',(order_id(station),)).fetchone()[0].find('100')>=0
        batch=connection.execute('SELECT import_batch_id FROM order_records WHERE id=?',(order_id(station),)).fetchone()[0]
    from import_mutations import deletion_args
    response=TestClient(app).request('DELETE','/api/imports/'+batch,
        headers={'X-Station':quote(station,safe='')},json=deletion_args(batch,station))
    assert response.status_code==409 and '保留原消费事实' in response.json()['detail']
    assert len(service.view(station,'2026-09-30')['refunds'])==2


def test_refund_time_boundary_missing_identity_and_conflicting_repeat(station):
    service=FinancialFactService()
    # Default site boundary is 07:00; resolve it rather than assume.
    from petrol_station_app.station_settings_service import StationSettingsService
    boundary=StationSettingsService().get_for_station(station)['business_day_boundary']
    timestamp='2026-09-30 '+boundary+':00'
    service.save_refund(station,'2026-09-30',refund(station,refunded_at=timestamp),0,'切点退款')
    with pytest.raises(FinancialValidationError,match='应归入'):
        service.save_refund(station,'2026-09-29',refund(station,refunded_at=timestamp,source_event_id='other'),0,'错归日')
    with pytest.raises(FinancialValidationError,match='已存在'):
        service.save_refund(station,'2026-09-30',refund(station,refunded_at=timestamp,amount='6'),0,'冲突重复')
    pending=service.save_refund(station,'2026-09-30',refund(station,source_event_id=None),0,'缺可靠流水身份')
    assert pending['data']['status']=='pending_confirmation'
    confirmed=service.save_refund(station,'2026-09-30',refund(station,source_event_id=None,manually_confirmed=True),1,'人工核对单个退款',event_key=pending['event_key'])
    assert confirmed['data']['status']=='confirmed'
    missing_original=service.save_refund(station,'2026-09-30',refund(station,source_event_id='original-unavailable',original_fact_source=''),0,'无法恢复原消费凭证')
    assert missing_original['data']['status']=='pending_confirmation'
    assert 'refund_unconfirmed' in {r['code'] for r in service.readiness(station,'2026-09-30')['missing_items']}


def test_channel_disable_retains_existing_facts_kind_is_immutable_and_unknown_pending(station):
    service=FinancialFactService()
    service.save(station,'2026-09-30',data(),0,'确认')
    service.save_channel(station,'cash',{'label':'现金历史','kind':'receipt','active':False,'display_order':9,'keywords':['cash']},1,'停用保留历史')
    service.save(station,'2026-09-30',data(),1,'保留既有渠道复核')
    assert service.readiness(station,'2026-09-30')['financial_inputs_complete']
    with pytest.raises(FinancialValidationError,match='已停用'):
        service.save(station,'2026-09-29',data(),0,'新增已停用渠道')
    with pytest.raises(FinancialValidationError,match='不可更改'):
        service.save_channel(station,'cash',{'label':'现金历史','kind':'member','active':False,'display_order':9,'keywords':[]},2,'错误类型')
    assert service.map_channel(station,'cash')=='other'


def test_locked_facts_and_cross_station_refund_rejected(station):
    service=FinancialFactService()
    with pytest.raises(BusinessDateLockedError):
        service.save(station,'2026-08-31',data(),0,'绕过锁定')
    other='其他站-'+uuid4().hex
    provision_station(other)
    with pytest.raises(FinancialValidationError,match='其他站点'):
        service.save_refund(other,'2026-09-30',refund(station),0,'跨站退款')


def test_http_revision_reason_text_amount_and_readiness(station):
    client=TestClient(app)
    headers={'X-Station':quote(station,safe='')}
    url='/api/business-days/2026-09-30/financial-facts'
    assert client.get('/api/business-days/2026-09-30/report-readiness',headers=headers).json()['can_generate'] is False
    assert client.put(url,headers=headers,json={'data':data(),'expected_revision':0,'reason':''}).status_code==422
    bad=deepcopy(data()); bad['price_tiers'][0]['unit_price']=10.0
    assert client.put(url,headers=headers,json={'data':bad,'expected_revision':0,'reason':'错误数值传输'}).status_code==422
    assert client.put(url,headers=headers,json={'data':data(),'expected_revision':0,'reason':'确认'}).status_code==200
    response=client.put(url,headers=headers,json={'data':data(),'expected_revision':0,'reason':'旧修订'})
    assert response.status_code==409 and response.json()['detail']['code']=='revision_conflict'
    readiness=client.get('/api/business-days/2026-09-30/report-readiness',headers=headers).json()
    assert readiness['financial_inputs_complete'] and readiness['can_generate']


def test_readiness_shared_by_today_preview_and_formal_gate_rechecks_sources(station):
    client=TestClient(app)
    headers={'X-Station':quote(station,safe='')}
    ready=client.get('/api/business-days/2026-09-30/report-readiness',headers=headers).json()
    for path in ('/api/business-days/2026-09-30?include_analytics=false','/api/business-days/2026-09-30/report-preview'):
        response=client.get(path,headers=headers)
        assert response.status_code==200, response.text
        assert response.json()['report_readiness']['missing_items']==ready['missing_items']
    response=client.post('/api/reports/generate',headers=headers,json={'business_date':'2026-09-30','mode':'formal'})
    assert response.status_code==409
    assert response.json()['detail']['missing_items']==ready['missing_items']
    assert response.json()['detail']['message']=='数据缺失，无法进入下一步骤'
    FinancialFactService().save(station,'2026-09-30',data(),0,'确认')
    response=client.post('/api/reports/generate',headers=headers,json={'business_date':'2026-09-30','mode':'preview','expected_source_revision':ready['source_revision']})
    assert response.status_code==409
    assert response.json()['detail']['code']=='report_source_changed'
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM report_batches').fetchone()[0]==0


def test_three_reference_workbooks_and_preview_share_confirmed_snapshot_and_keep_version(station):
    from decimal import Decimal
    from pathlib import Path
    from openpyxl import load_workbook
    from petrol_station_app.report_application_service import ReportApplicationService
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    service=FinancialFactService()
    value=data()
    value['pumps'][0].update(gross_liters='10000.000000000001',returned_liters='0')
    value['price_tiers'][0]['net_liters']='10000.000000000001'
    value.update(discount_amount=None,discount_source='')
    service.save(station,'2026-09-30',value,0,'隔离逐项复算')
    preview=BusinessDayApplicationService().report_preview(station,'2026-09-30')['financial_snapshot']
    generated=ReportApplicationService().generate(station,'2026-09-30','preview',{},None)
    assert generated['financial_rule_version']=='pump-settlement-v4-linked-pumps'
    assert len(generated['files'])==3
    for item in generated['files']:
        workbook=load_workbook(Path(item['path']))
        sheet=workbook['确认财务复算']
        assert sheet.page_setup.orientation=='landscape' and int(sheet.page_setup.paperSize)==9
        assert sheet.print_title_rows=='$1:$3' and sheet.print_area
        for index,cells in enumerate(preview['rows'],4):
            assert sheet.cell(index,1).value==cells[0]['value']
            expected=cells[1]['value']
            actual=sheet.cell(index,2).value
            if expected is None:
                assert actual is None
            else:
                assert Decimal(str(actual))==Decimal(expected)
        assert sheet['B4'].value=='10000.000000000001'  # Beyond Excel's 15-digit numeric precision.
        assert any(cell.value=='复核签字：' for row in sheet for cell in row)
        assert 'pump-settlement-v4-linked-pumps' in workbook.properties.subject
    ready=service.readiness(station,'2026-09-30')
    response=TestClient(app).post('/api/reports/generate',headers={'X-Station':quote(station,safe='')},json={'business_date':'2026-09-30','mode':'formal','expected_source_revision':ready['source_revision']})
    assert response.status_code==200, response.text
    assert response.json()['mode']=='formal'
    assert 'discount_pending' in {r['code'] for r in response.json()['report_readiness']['warnings']}


def test_main_tables_preview_and_dashboard_use_confirmed_facts_not_order_averages(station):
    from decimal import Decimal
    from pathlib import Path
    from openpyxl import load_workbook
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    from petrol_station_app.report_application_service import ReportApplicationService
    from petrol_station_app.analytics_query_service import AnalyticsQueryService
    service = FinancialFactService()
    facts = data()
    facts['pumps'][0]['gross_liters'] = '12.001'
    facts['price_tiers'] = [{'oil': '92#', 'unit_price': '10.005', 'net_liters': '5.001'},
                            {'oil': '92#', 'unit_price': '10.005', 'net_liters': '6'}]
    service.save(station, '2026-09-30', facts, 0, '多价档确认复算')
    service.save_refund(station, '2026-09-30', refund(station, amount='7'), 0, '当日实际退款')
    view = service.view(station, '2026-09-30')
    assert view['settlement']['metrics']['fuel_receivable']['value'] == '110.07'
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30')
    assert preview['sales']['summary_block']['rows'][0][1]['value'] == '11.001'
    assert preview['handover']['classified_block']['rows'][0][4]['value'] == '110.07'
    customer = preview['payment']['customer_block']
    assert customer['rows'][0][customer['headers'].index('实收金额')]['value'] == '100.00'
    assert customer['total_row'][customer['headers'].index('实收金额')]['value'] == '100.00'
    assert customer['total_row'][0]['value'] == '合计'
    assert customer['complete']  # Inapplicable principal/refund columns do not spoil sales completeness.
    assert customer['headers'].index('cash') >= 20  # extra channels preserve the original A:T columns
    assert not preview['sales']['price_block']['rows']  # No automatic manual quick-report fallback.
    assert preview['sales']['price_reference_block']['rows']
    analytics = AnalyticsQueryService().build_v2(station, '2026-09-30')
    current = analytics['current_day_summary']
    assert current['volume_liters'] == '11.001'
    assert current['fuel_gross_amount'] == '110.07'
    assert current['paid_amount'] == '100.00'
    assert current['net_cash_inflow'] == '173.00'
    assert current['member_consumption'] == '20.00'
    assert current['recharge_bonus'] == '20.00'
    assert current['completeness']['complete']
    assert analytics['recent_summary']['paid_amount'] is None  # Previous day lacks confirmation.
    assert analytics['rolling_30_summary']['paid_amount'] is None  # Missing days are not filled with zero.
    assert analytics['daily_series'][0]['paid_amount'] is None
    assert analytics['order_finance_reference']['current_day_summary']['paid_amount'] == 100
    generated = ReportApplicationService().generate(station, '2026-09-30', 'preview', {}, None)
    for item in generated['files']:
        document = load_workbook(Path(item['path']))
        report_key = {'sales_daily': 'sales', 'payment_detail': 'payment', 'shift_handover': 'handover'}[item['type']]
        model = preview[report_key]
        if report_key == 'handover':
            original = document.worksheets[0]
            assert original.title == '油交接班表'
            assert [original.cell(44, col).value for col in (1, 4, 7, 9)] == [
                '交班班长：', '接班班长：', '收银员：', '记账员：']
            assert str(original.print_area) == preview['printable_sheets']['handover'][0]['print_area']
            # Confirmed finance remains identical to preview in its named annex;
            # restoring the customer's first page must not relabel these figures.
            sheet = document['确认交接班结算']
        else:
            sheet = document['销售快报' if report_key == 'sales' else '收款明细']
        model_block = model['summary_block' if report_key == 'sales' else 'customer_block' if report_key == 'payment' else 'classified_block']
        assert [sheet.cell(3, index).value for index in range(1, len(model_block['headers']) + 1)] == model_block['headers']
        for row_index, row in enumerate(model_block['rows'], 4):
            for column, descriptor in enumerate(row, 1):
                expected = descriptor['value']
                actual = sheet.cell(row_index, column).value
                if expected is None:
                    assert actual is None
                elif descriptor['format'] in ('money', 'volume', 'tons', 'price', 'count'):
                    assert Decimal(str(actual)) == Decimal(str(expected))
                else:
                    assert actual == expected
        assert sheet.print_title_rows == '$1:$3'
        assert any(cell.value == '复核签字：' for row in sheet for cell in row)
        assert sheet.page_setup.orientation == 'landscape'
        assert int(sheet.page_setup.paperSize) == 9


@pytest.mark.parametrize('delta,risk', [('0.99', False), ('1', False), ('1.01', True)])
def test_pump_order_comparison_keeps_exact_difference_and_one_liter_threshold(station, delta, risk):
    from decimal import Decimal
    facts = data()
    net = Decimal(10) + Decimal(delta)
    facts['pumps'][0]['gross_liters'] = str(net + Decimal(1))
    facts['price_tiers'][0]['net_liters'] = str(net)
    saved = FinancialFactService().save(station, '2026-09-30', facts, 0, '泵码订单差异边界')
    comparison = saved['settlement']['order_comparison'][0]
    assert comparison['difference_liters'] == delta
    assert comparison['risk'] is risk


def test_missing_confirmation_never_backfills_main_report_or_dashboard_and_zero_is_valid(station):
    from petrol_station_app.business_day_application_service import BusinessDayApplicationService
    from petrol_station_app.analytics_query_service import AnalyticsQueryService
    preview = BusinessDayApplicationService().report_preview(station, '2026-09-30')
    assert preview['sales']['summary_cards'][0]['value'] is None
    assert preview['payment']['summary_cards'][0]['value'] is None
    assert AnalyticsQueryService().build_v2(station, '2026-09-30')['current_day_summary']['volume_liters'] is None
    facts = data()
    facts['pumps'][0].update(gross_liters='0', returned_liters='0')
    facts['price_tiers'][0]['net_liters'] = '0'
    for row in facts['settlements']:
        for field in ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus'):
            row[field] = '0'
    FinancialFactService().save(station, '2026-09-30', facts, 0, '确认无发生')
    current = AnalyticsQueryService().build_v2(station, '2026-09-30')['current_day_summary']
    assert current['volume_liters'] == '0'
    assert current['paid_amount'] == '0.00'
    assert current['net_cash_inflow'] == '0.00'
    assert current['completeness']['complete']


def test_first_historical_batch_requires_complete_staged_facts_and_preserves_retry(station):
    import io
    from petrol_station_app.smart_import import load_preview
    client = TestClient(app)
    headers = {'X-Station': quote(station, safe='')}
    content = io.BytesIO()
    with pd.ExcelWriter(content, engine='openpyxl') as writer:
        pd.DataFrame([{'订单号': '历史原消费', '支付时间': '2026-06-25 10:00:00', '支付方式': 'cash',
                       '应付金额': 100, '实付金额': 100, '油量(升)': 10, '油号': '92#', '枪号': 1,
                       '订单状态': '已支付', '消单状态': '已消单', '手机号': '000138', '客户子编号': '001'}]).to_excel(writer, sheet_name='油品', index=False)
        pd.DataFrame(columns=['订单号', '支付时间', '支付方式', '应付金额', '实付金额']).to_excel(writer, sheet_name='加油卡充值', index=False)
    from pathlib import Path
    shift_bytes = (Path(__file__).parent / 'fixtures/shift_report_2026-06-25.xlsx').read_bytes()
    preview_response = client.post('/api/smart-import/preview', headers=headers, data={'station': station},
                                   files=[('files', ('历史确认.xlsx', content.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
                                          ('files', ('历史班报.xlsx', shift_bytes, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))])
    assert preview_response.status_code == 200, preview_response.text
    preview = preview_response.json()
    assert preview['historical_initial_dates'] == ['2026-06-25'], preview
    request = {'preview_id': preview['preview_id'], 'selections': [{'file_id': item['id'], 'selected': True} for item in preview['files']]}
    failed = client.post('/api/smart-import/commit', headers=headers, json=request)
    assert failed.status_code == 409
    assert failed.json()['detail']['code'] == 'historical_batch_incomplete'
    assert load_preview(preview['preview_id'])
    # The browser initially sends an empty staged document. It must receive the
    # same actionable incomplete response, rather than lose its draft/preview.
    empty_stage = {**request, 'financial_facts': [{'business_date': '2026-06-25', 'data': {'source': ''},
                                                 'expected_revision': 0, 'reason': ''}]}
    empty_response = client.post('/api/smart-import/commit', headers=headers, json=empty_stage)
    assert empty_response.status_code == 409
    assert empty_response.json()['detail']['code'] == 'historical_batch_incomplete'
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?', (station, '2026-06-25')).fetchone()[0] == 0
        assert connection.execute('SELECT COUNT(*) FROM financial_day_facts f JOIN business_days d ON d.id=f.business_day_id WHERE d.station_name=? AND d.business_date=?', (station, '2026-06-25')).fetchone()[0] == 0
    # The same retained preview can be corrected and submitted atomically.
    request['financial_facts'] = [{'business_date': '2026-06-25', 'data': data(), 'expected_revision': 0, 'reason': '历史原始凭证核对'}]
    request['shift_confirmations'] = [{'business_date':'2026-06-25','confirmed_by':'隔离核对',
        'reason':'本批核对原班报后确认','expected_revision':0}]
    request['manual_supplements'] = [{'business_date':'2026-06-25','category':'price_detail',
        'expected_revision':0,'reason':'本批原人工快报凭证','data':{'rows':[{'oil':'92#','unit_price':10,
        'today_volume':10,'previous_volume':8,'traffic_count':1}]}},
        {'business_date':'2026-06-25','category':'return_oil','expected_revision':0,'reason':'本批交班现金凭证',
        'data':{'rows':[],'cash_actual':100}}]
    absent_confirmation = client.post('/api/smart-import/commit',headers=headers,
        json={**request,'shift_confirmations':[]})
    assert absent_confirmation.status_code == 409
    assert any(item['code']=='original_shift_confirmation_missing'
        for item in absent_confirmation.json()['detail']['days'][0]['missing_items'])
    assert FinancialFactService().view(station,'2026-06-25')['data'] is None
    without_shift = {**request, 'selections': [entry for entry in request['selections']
        if next(item for item in preview['files'] if item['id'] == entry['file_id'])['kind'] != 'shift_report']}
    absent_shift = client.post('/api/smart-import/commit', headers=headers, json=without_shift)
    assert absent_shift.status_code == 409
    assert absent_shift.json()['detail']['days'][0]['missing_items'][0]['code'] == 'original_shift_report_missing'
    assert FinancialFactService().view(station, '2026-06-25')['data'] is None
    assert load_preview(preview['preview_id'])
    saved = client.post('/api/smart-import/commit', headers=headers, json=request)
    assert saved.status_code == 200, saved.text
    view = FinancialFactService().view(station, '2026-06-25')
    assert view['revision'] == 1 and view['settlement']['can_generate']
    assert view['mutation_permissions']['can_modify'] is False
    assert client.get('/api/business-days/2026-06-25',headers=headers).json()['business_day_status']=='confirmed'
    manual = client.get('/api/business-days/2026-06-25/supplements',headers=headers).json()['supplements']
    assert manual['price_detail']['data']['rows'][0]['today_volume'] == 10
    assert manual['return_oil']['data']['cash_actual'] == 100
    assert client.put('/api/business-days/2026-06-25/financial-facts', headers=headers,
                      json={'data': data(), 'expected_revision': 1, 'reason': '试图覆盖锁定日'}).status_code == 409
    # Complete repeat upload neither creates another fact nor touches revisions.
    before = view['source_revision']
    repeated = client.post('/api/smart-import/preview', headers=headers, data={'station': station},
                           files=[('files', ('历史确认.xlsx', content.getvalue(), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'))]).json()
    result = client.post('/api/smart-import/commit', headers=headers,
                         json={'preview_id': repeated['preview_id'], 'selections': [{'file_id': repeated['files'][0]['id']}]})
    assert result.status_code == 200, result.text
    assert FinancialFactService().view(station, '2026-06-25')['source_revision'] == before


def test_raw_shift_confirmation_is_part_of_every_readiness_entry(station, monkeypatch):
    from pathlib import Path
    from petrol_station_app.shift_report_import_service import ShiftReportImportService
    from petrol_station_app.shift_report_parser import load_shift_report
    from petrol_station_app import financial_fact_service
    monkeypatch.setattr(financial_fact_service,'GENERATED_FINANCIAL_RULE_VERSION','pump-settlement-v4-linked-pumps')
    service=FinancialFactService()
    fixture=Path(__file__).parent/'fixtures/shift_report_2026-06-25.xlsx'
    shifts=ShiftReportImportService()
    shifts.record('合成原班报.xlsx',uuid4().hex,fixture,load_shift_report(fixture),'2026-09-30',station)
    service.save(station,'2026-09-30',data(),0,'合成确认财务')
    client=TestClient(app);headers={'X-Station':quote(station,safe='')}
    ready=client.get('/api/business-days/2026-09-30/report-readiness',headers=headers).json()
    assert ready['financial_inputs_complete'] and not ready['can_generate']
    assert ready['message']=='数据缺失，无法进入下一步骤'
    assert {item['code'] for item in ready['missing_items']}=={'shift_confirmation_missing'}
    for endpoint in ('','/report-preview'):
        view=client.get('/api/business-days/2026-09-30'+endpoint,headers=headers).json()
        assert view['report_readiness']['missing_items']==ready['missing_items']
    response=client.post('/api/reports/generate',headers=headers,json={'business_date':'2026-09-30','mode':'formal'})
    assert response.status_code==409 and response.json()['detail']['missing_items']==ready['missing_items']
    shifts.confirm('2026-09-30','隔离核对人',station,expected_revision=1,reason='核对本日原班报')
    assert service.readiness(station,'2026-09-30')['can_generate']


def test_v2_formal_export_uses_confirmed_facts_without_legacy_order_fallback(station, monkeypatch):
    from petrol_station_app import financial_rules, financial_fact_service, report_application_service
    from petrol_station_app import report_batch_repository, report_batch_query_service, paths
    from openpyxl import load_workbook
    # Verify the real source switch; no version monkeypatch can mask a missing activation.
    assert financial_rules.GENERATED_FINANCIAL_RULE_VERSION == 'pump-settlement-v4-linked-pumps'
    service=FinancialFactService();service.save(station,'2026-09-30',data(),0,'合成独立泵码与财务确认')
    client=TestClient(app);headers={'X-Station':quote(station,safe='')}
    ready=client.get('/api/business-days/2026-09-30/report-readiness',headers=headers).json()
    assert ready['can_generate']
    response=client.post('/api/reports/generate',headers=headers,json={'business_date':'2026-09-30',
        'mode':'formal','expected_source_revision':ready['source_revision']})
    assert response.status_code==200,response.text
    assert response.json()['financial_rule_version']=='pump-settlement-v4-linked-pumps'
    exported=list(paths.reports_dir().rglob('*.xlsx'));assert len(exported)==3
    for path in exported:
        book=load_workbook(path,data_only=True)
        financial_sheet = book['确认交接班结算'] if book.worksheets[0].title == '油交接班表' else book['销售快报' if book.worksheets[0].title == '销售日报' else '收款明细']
        assert '确认事实·正式' in financial_sheet['A1'].value
        assert 'pump-settlement-v4-linked-pumps' in book.properties.subject
        book.close()


def test_source_binding_detects_edits_and_requires_explicit_financial_reconfirmation(station):
    service=FinancialFactService()
    before=service.save(station,'2026-09-30',data(),0,'核对原来源后确认')
    assert before['source_binding_status']=='bound'
    workbook=OrderWorkbook('added.xlsx',pd.DataFrame([{'订单号':'新增合成02','支付时间':'2026-09-30 10:00:00',
        '实付金额':10,'油号':'92#','油量(升)':1,'订单状态':'已支付'}]),pd.DataFrame(),pd.DataFrame(),[])
    from petrol_station_app import paths
    OrderImportWorkflowService().record('added.xlsx',uuid4().hex,paths.uploads_dir()/'added.xlsx',{'2026-09-30':workbook},station)
    changed=service.view(station,'2026-09-30')
    assert changed['source_binding_status']=='changed'
    assert changed['data']==before['data']  # original confirmation is not rewritten
    assert changed['settlement']['metrics']['net_liters']['missing']
    assert 'financial_source_changed' in {item['code'] for item in service.readiness(station,'2026-09-30')['missing_items']}
    confirmed=service.save(station,'2026-09-30',data(),1,'核对新增消费后重新确认')
    assert confirmed['source_binding_status']=='bound'
    assert confirmed['settlement']['metrics']['net_liters']['value']=='10'


def test_disabled_rule_still_blocks_complete_facts_before_generation(station, monkeypatch):
    from petrol_station_app import financial_fact_service
    monkeypatch.setattr(financial_fact_service, 'GENERATED_FINANCIAL_RULE_VERSION', 'orders-v1')
    service = FinancialFactService()
    service.save(station, '2026-09-30', data(), 0, '隔离验证未启用保护')
    ready = service.readiness(station, '2026-09-30')
    assert ready['financial_inputs_complete'] and not ready['can_generate']
    assert {item['code'] for item in ready['missing_items']} == {'financial_rule_not_enabled'}
    response = TestClient(app).post('/api/reports/generate',
        headers={'X-Station': quote(station, safe='')},
        json={'business_date': '2026-09-30', 'mode': 'formal'})
    assert response.status_code == 409
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM report_batches').fetchone()[0] == 0
