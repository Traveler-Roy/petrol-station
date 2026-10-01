"""Confirmed facts must replace order references in each original report sheet."""
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

from openpyxl import load_workbook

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
