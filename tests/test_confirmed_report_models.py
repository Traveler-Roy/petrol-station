"""Confirmed facts must replace order references in each original report sheet."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook
import pytest

from petrol_station_app.parser import load_order_workbook
from petrol_station_app.report_models import build_payment_model, build_sales_model, build_handover_model
from petrol_station_app.reports import generate_reports
from petrol_station_app.settlement_calculator import calculate_settlement
from petrol_station_app.shift import default_shift_input


FIXTURES = Path(__file__).parent / 'fixtures'


def report_input():
    channels = [
        {'channel_id':'cash','label':'现金','kind':'receipt','display_order':0,'active':True,'keywords':['现金']},
        {'channel_id':'member','label':'会员卡','kind':'member','display_order':1,'active':True,'keywords':['会员']},
        {'channel_id':'new','label':'新增银行渠道','kind':'receipt','display_order':2,'active':True,'keywords':['银行']},
        {'channel_id':'inactive','label':'历史银行','kind':'receipt','display_order':3,'active':False,'keywords':['历史']},
    ]
    data = {'confirmed':True,'source':'人工确认班结',
            'pumps':[{'oil':'92#','gross_liters':'103.1234','returned_liters':'3.1234'}],
            'price_tiers':[{'oil':'92#','unit_price':'7.01','net_liters':'50.0004'},
                           {'oil':'92#','unit_price':'7.02','net_liters':'49.9996'}],
            'settlements':[{'channel_id':key,'fuel_sales':fuel,'non_oil_sales':store,'recharge_principal':recharge,'recharge_bonus':bonus}
                           for key,fuel,store,recharge,bonus in [('cash','400','20','100','10'),('member','200','10','0','0'),('new','0','0','0','0'),('inactive','80','0','0','0')]],
            'discount_amount':'21.50','discount_source':'明确来源优惠字段'}
    refunds=[{'event_key':'refund1','status':'confirmed','amount':'5','refunded_at':'2026-06-25 12:00:00','channel_id':'cash'}]
    view={'station_name':'测试站','business_date':'2026-06-25','data':data,'revision':1,'source_revision':7,
          'channels':channels,'refunds':refunds}
    view['settlement']=calculate_settlement(data,refunds,{c['channel_id']:c for c in channels},order_count=1)
    value=default_shift_input()
    value.update({'business_date':'2026-06-25','station_name':'测试站','confirmed_financial':view,
                  'confirmed_sales_history':{'previous_by_oil':{'92#':'80'},'cumulative_tons_by_oil':{'92#':'0.1350'}}})
    return value


def workbook():
    return load_order_workbook(FIXTURES/'order_details.xlsx')


def test_original_payment_columns_keep_order_and_insert_new_channels_before_received():
    model=build_payment_model(workbook(),report_input())
    block=model['customer_block']
    assert block['headers'][:15] == ['类别','销售数量','应收金额','现金','本站会员卡消费','富友收款','易宝收款','充值返利','电汇','充值卡退款（扣值）','北国','滴滴','团油','抖音','交行']
    assert block['headers'][15:18] == ['新增银行渠道','历史银行','实收金额']
    assert block['rows'][0][1]['value']=='100.0000'
    assert block['rows'][0][2]['value']=='701.50'
    actual=block['headers'].index('实收金额')
    assert block['rows'][0][actual]['value']=='680.00'
    assert block['rows'][1][actual]['value']=='100.00' # gift not cash income
    assert block['total_row'][actual]['value']=='710.00' # sale includes member, excludes recharge
    assert block['total_row'][3]['value']=='420.00' # cash sale only
    cards={card['label']:card['value'] for card in model['summary_cards']}
    assert cards['销售结算']=='710.00'
    assert cards['资金净流入']=='595.00' # 400+20+80+100-5
    assert cards['当日实际退款']=='5.00'
    assert model['order_reference_block']['rows'][0][4]['value'] != Decimal('701.50')
    assert all(not c['editable'] for r in model['order_reference_block']['rows'] for c in r)


def test_sales_main_uses_confirmed_pump_and_confirmed_history_not_order_history():
    model=build_sales_model(workbook(),report_input())
    row=next(r for r in model['summary_block']['rows'] if r[0]['value']=='92#')
    assert Decimal(row[1]['value'])==100
    assert row[2]['value']=='0.0750'
    assert row[3]['value']=='80'
    assert row[4]['value']=='20.00'
    assert row[6]['value']=='0.1350'
    assert model['price_block']['rows']==[]
    assert model['price_reference_block']['rows']
    assert model['financial_block']['rows']


def test_handover_main_confirmation_not_just_appended_snapshot():
    model=build_handover_model(workbook(),report_input())
    assert Decimal(model['pump_block']['rows'][0][3]['value'])==100
    assert model['pump_block']['rows'][0][4]['value']=='701.50'
    assert [r[3]['value'] for r in model['tier_block']['rows']]==['350.50','351.00']


def test_missing_fact_does_not_fallback_and_incomplete_totals_stay_missing():
    value=report_input()
    view=value['confirmed_financial']
    view['data']['settlements'][0]['fuel_sales']=None
    view['settlement']=calculate_settlement(view['data'],view['refunds'],{c['channel_id']:c for c in view['channels']},order_count=1)
    payment=build_payment_model(workbook(),value)
    actual=payment['customer_block']['headers'].index('实收金额')
    assert payment['customer_block']['rows'][0][actual]['value'] is None
    assert payment['customer_block']['total_row'][actual]['missing']
    assert payment['customer_block']['total_row'][3]['value'] is None
    value['confirmed_financial']['data']=None
    view['settlement']=calculate_settlement(None,[],{c['channel_id']:c for c in view['channels']},order_count=1)
    for builder in (build_payment_model,build_sales_model,build_handover_model):
        model=builder(workbook(),value)
        assert model['summary_cards'][0]['value'] is None


def test_excel_main_sheets_financial_zero_missing_repeat_headers_and_signature(tmp_path):
    value=report_input()
    reports=generate_reports(workbook(),value,tmp_path)
    payment=load_workbook(reports['payment_detail'],data_only=True)
    main=payment['客户收款对照']
    headers={main.cell(4,col).value:col for col in range(1,main.max_column+1)}
    assert main.cell(5,headers['销售数量']).value==100
    assert main.cell(5,headers['应收金额']).value==701.5
    assert main.cell(5,headers['新增银行渠道']).value==0
    assert main.cell(5,headers['充值卡退款（扣值）']).value is None
    sales=load_workbook(reports['sales_daily'],data_only=True)
    main_sales=sales['销售快报']
    row=next(row for row in main_sales.iter_rows() if row[0].value=='92#')
    assert row[1].value==100
    assert sales['快报明细']['C5'].value is None
    assert '订单参考（非正式指标）' in sales.sheetnames
    handover=load_workbook(reports['shift_handover'],data_only=True)
    primary=handover['油交接班表']
    assert primary['D5'].value==100
    assert primary['E5'].value==701.5
    for report in (payment,sales,handover):
        for sheet in report.worksheets:
            assert sheet.page_setup.orientation=='landscape'
            assert str(sheet.page_setup.paperSize)=='9'
            assert sheet.print_area
            assert sheet.print_title_rows
        signature=next(cell for row in report.worksheets[0] for cell in row if cell.value=='签字确认（打印后手写）')
        assert report.worksheets[0].row_dimensions[signature.row+2].height>=32
        if signature.row > 22:
            assert report.worksheets[0].row_breaks.count


def test_missing_previous_day_never_uses_order_history_or_zero():
    value=report_input();value.pop('confirmed_sales_history')
    value['sales_history']={'previous_by_oil':{'92#':999},'previous_cumulative_tons_by_oil':{'92#':222}}
    row=next(r for r in build_sales_model(workbook(),value)['summary_block']['rows'] if r[0]['value']=='92#')
    assert row[3]['value'] is None
    assert row[4]['value'] is None
    assert row[6]['value'] is None


def test_real_service_view_missing_oil_blocks_aggregates_and_original_exports(tmp_path, monkeypatch):
    from datetime import date
    from uuid import uuid4
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    from petrol_station_app.financial_fact_service import FinancialFactService
    from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
    from petrol_station_app.report_service import assemble_report_input
    from station_client import provision_station

    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path/'application'))
    monkeypatch.setattr(BusinessDatePolicy,'__init__',lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,6,25))))
    name='报表集成-'+uuid4().hex
    provision_station(name)
    source=workbook()
    OrderImportWorkflowService().record('fixture.xlsx',uuid4().hex,tmp_path/'fixture.xlsx',{'2026-06-25':source},name)
    service=FinancialFactService()
    inherited_cash=next(c for c in service.channels(name)['channels'] if c['label']=='现金')
    facts=deepcopy(report_input()['confirmed_financial']['data'])
    facts['settlements']=[{'channel_id':inherited_cash['channel_id'],'fuel_sales':'680','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'}]
    service.save(name,'2026-06-25',facts,0,'确认测试资料')
    shared=assemble_report_input('2026-06-25',name,'preview',source,None,None,{},[])
    view=shared['confirmed_financial']
    assert any(item['code']=='pump_for_order_oil_missing' for item in view['settlement']['missing_items'])
    assert view['settlement']['metrics']['net_liters']['missing']
    payment=build_payment_model(source,shared)
    assert payment['customer_block']['total_row'][1]['value'] is None
    comparison=build_sales_model(source,shared)['comparison_block']['rows']
    assert any(r[0]['value']=='95#' and r[3]['value'] is None for r in comparison)
    files=generate_reports(source,shared,tmp_path/'reports')
    original=load_workbook(files['payment_detail'],data_only=True)['客户收款对照']
    assert original['B8'].value is None
    assert original['C8'].value is None


def test_same_display_label_keeps_distinct_stable_channel_columns():
    value=report_input()
    view=value['confirmed_financial']
    view['channels'].append({'channel_id':'second_cash','label':'现金','kind':'receipt','display_order':4,'active':True,'keywords':['cash2']})
    view['data']['settlements'].append({'channel_id':'second_cash','fuel_sales':'1','non_oil_sales':'0','recharge_principal':'0','recharge_bonus':'0'})
    view['settlement']=calculate_settlement(view['data'],view['refunds'],{c['channel_id']:c for c in view['channels']},order_count=1)
    block=build_payment_model(workbook(),value)['customer_block']
    assert '现金 [second_cash]' in block['headers']
    cell=block['rows'][0][block['headers'].index('现金 [second_cash]')]
    assert cell['channel_id']=='second_cash'
    assert Decimal(cell['value'])==1


def test_dynamic_channel_never_duplicates_reserved_non_channel_headers():
    value=report_input()
    view=value['confirmed_financial']
    view['channels'].append({'channel_id':'bonus-source','label':'充值返利','kind':'receipt','display_order':5,'active':True,'keywords':[]})
    model=build_payment_model(workbook(),value)
    headers=model['customer_block']['headers']
    assert len(headers)==len(set(headers))
    assert headers.count('充值返利')==1
    assert '充值返利 [bonus-source]' in headers


def test_document_confirmation_is_independent_of_projection_format():
    value=report_input()
    for builder in (build_payment_model,build_sales_model,build_handover_model):
        assert builder(workbook(),value)['meta']['document_confirmed']
    view=value['confirmed_financial']
    view['data']['confirmed']=False
    view['settlement']=calculate_settlement(view['data'],view['refunds'],{c['channel_id']:c for c in view['channels']},order_count=1)
    for builder in (build_payment_model,build_sales_model,build_handover_model):
        meta=builder(workbook(),value)['meta']
        assert meta['financial_confirmed']  # identifies the shared projection format
        assert meta['document_confirmed'] is False
        assert meta['reference_only']


def test_rule_labels_follow_actual_main_models_even_when_global_rule_is_enabled(tmp_path, monkeypatch):
    from petrol_station_app import financial_rules
    from petrol_station_app.financial_snapshot_model import financial_snapshot_model

    # Enabling the application rule must not relabel legacy direct helper output.
    monkeypatch.setattr(financial_rules, 'GENERATED_FINANCIAL_RULE_VERSION', financial_rules.TARGET_FINANCIAL_RULE_VERSION)
    confirmed = report_input()
    confirmed['financial_snapshot'] = financial_snapshot_model(confirmed['confirmed_financial'])
    legacy = default_shift_input()
    legacy['financial_snapshot'] = confirmed['financial_snapshot']
    for inputs, label, version in [(legacy, '旧口径（订单）；仅供参考', financial_rules.LEGACY_FINANCIAL_RULE_VERSION),
                                    (confirmed, '确认泵码财务', financial_rules.TARGET_FINANCIAL_RULE_VERSION)]:
        results = generate_reports(workbook(), inputs, tmp_path/version)
        for path in results.values():
            exported = load_workbook(path)
            assert exported.properties.subject == f'财务规则版本：{version}；{label}'
            assert all(sheet.oddFooter.left.text == f'财务规则：{version} · {label}' for sheet in exported)
            assert '确认财务复算' in exported.sheetnames
            # Appending the v2 snapshot preserved the ORIGINAL sheet's label.
        for builder in (build_payment_model, build_sales_model, build_handover_model):
            meta=builder(workbook(), inputs)['meta']
            assert meta['financial_rule_version']==version
            assert meta['reference_only']==(version==financial_rules.LEGACY_FINANCIAL_RULE_VERSION)


def test_incomplete_confirmed_rule_export_is_explicitly_reference_preview(tmp_path):
    value=report_input()
    view=value['confirmed_financial']
    view['data']=None
    view['settlement']=calculate_settlement(None,[],{c['channel_id']:c for c in view['channels']},order_count=1)
    for path in generate_reports(workbook(),value,tmp_path).values():
        exported=load_workbook(path)
        assert 'pump-settlement-v2' in exported.properties.subject
        assert '参考预览／数据不完整' in exported.properties.subject
        assert '参考预览（确认数据不完整）' in exported.worksheets[0]['A2'].value
        assert all('参考预览／数据不完整' in sheet.oddFooter.left.text for sheet in exported)


def test_customer_channel_and_received_totals_use_raw_settlement_not_displayed_categories(tmp_path):
    value = report_input()
    view = value['confirmed_financial']
    view['data']['settlements'] = [{'channel_id':'cash','fuel_sales':'0.005','non_oil_sales':'0.005',
                                  'recharge_principal':'100','recharge_bonus':'20'}]
    view['settlement'] = calculate_settlement(view['data'],view['refunds'],{c['channel_id']:c for c in view['channels']},order_count=1)
    customer = build_payment_model(workbook(),value)['customer_block']
    cash, received = customer['headers'].index('现金'), customer['headers'].index('实收金额')
    assert customer['rows'][0][cash]['value'] == '0.01'
    assert customer['rows'][2][cash]['value'] == '0.01'
    assert customer['total_row'][cash]['value'] == '0.01'
    assert customer['total_row'][received]['value'] == '0.01'
    assert customer['total_row'][cash]['source'] == view['settlement']['channel_metrics']['cash']['sales_settlement']['source']
    exported = load_workbook(generate_reports(workbook(),value,tmp_path)['payment_detail'],data_only=True)['客户收款对照']
    assert exported.cell(8,cash+1).value == 0.01
    assert exported.cell(8,received+1).value == 0.01


def test_sales_current_and_cumulative_tons_sum_raw_before_display_rounding(tmp_path):
    value = report_input()
    view = value['confirmed_financial']
    view['data']['pumps'] = [{'oil':oil,'gross_liters':'1','returned_liters':'0'} for oil in ('92#','95#')]
    view['data']['price_tiers'] = [{'oil':oil,'unit_price':'7','net_liters':'1'} for oil in ('92#','95#')]
    view['settlement'] = calculate_settlement(view['data'],view['refunds'],{c['channel_id']:c for c in view['channels']},order_count=1)
    value['density'] = {'92#':0.75,'95#':0.75}
    value['confirmed_sales_history'] = {'previous_by_oil':{'92#':'1','95#':'1'},
                                      'cumulative_tons_by_oil':{'92#':'0.00075','95#':'0.00075'}}
    source = workbook()
    source.fuel = source.fuel.iloc[:2].copy()
    source.fuel['油号'] = ['92#','95#']
    summary = build_sales_model(source,value)['summary_block']
    assert len(summary['rows']) == 2
    assert [row[2]['value'] for row in summary['rows']] == ['0.0008','0.0008']
    assert summary['total_row'][2]['value'] == '0.0015'
    assert [row[6]['value'] for row in summary['rows']] == ['0.0008','0.0008']
    assert summary['total_row'][6]['value'] == '0.0015'
    assert value['confirmed_sales_history']['cumulative_tons_by_oil']['92#'] == '0.00075'
    exported = load_workbook(generate_reports(source,value,tmp_path)['sales_daily'],data_only=True)['销售快报']
    assert exported['C5'].value == 0.0008
    assert exported['C7'].value == 0.0015
    assert exported['G7'].value == 0.0015

    value['density'].pop('95#')
    value['confirmed_sales_history']['cumulative_tons_by_oil']['95#'] = None
    summary = build_sales_model(source,value)['summary_block']
    assert summary['total_row'][2]['value'] is None
    assert summary['total_row'][6]['value'] is None
@pytest.mark.parametrize('value', [None, '', '现场实测（可选）', '按品种汇总', '待导入历史', 'NaN', 'Infinity'])
def test_numeric_cell_placeholders_are_missing_and_excel_blank(value):
    from petrol_station_app.confirmed_report_models import cell
    from petrol_station_app.report_models import _cell
    from petrol_station_app.excel_renderer import numeric_value
    for descriptor in (cell(value,'volume'),_cell(value,format='volume')):
        assert descriptor['missing'] is True
        assert descriptor['pending'] is True
        assert descriptor['status'] == 'missing'
        assert numeric_value(descriptor) is None
    assert numeric_value(cell('0','volume')) == 0
