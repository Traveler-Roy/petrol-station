from decimal import Decimal

from petrol_station_app.confirmed_report_models import build_confirmed_payment_model
from petrol_station_app.financial_fact_service import FinancialFactService
from petrol_station_app.report_models import CUSTOMER_PAYMENT_HEADERS
from test_financial_fact_service import station, data


def test_customer_discount_column_preserves_meaning_and_order(station):
    facts = data()
    facts['settlements'][0]['fuel_sales'] = '70'
    facts.update(discount_amount='10', discount_source='已核对优惠凭证')
    view = FinancialFactService().save(station, '2026-09-30', facts, 0, '优惠栏回归')
    model = build_confirmed_payment_model(None, {'confirmed_financial': view})
    block = model['customer_block']
    headers = block['headers']
    assert headers[:15] == CUSTOMER_PAYMENT_HEADERS[:15]
    assert headers[15:20] == CUSTOMER_PAYMENT_HEADERS[15:20]
    assert [row[0]['value'] for row in block['rows']] == ['油品销售', '会员充值', '非油品销售']
    assert block['total_row'][0]['value'] == '合计'
    row = dict(zip(headers, block['rows'][0]))
    assert Decimal(row['应收金额']['value']) == 100
    assert Decimal(row['实收金额']['value']) == 90
    assert Decimal(row['差额(优惠金额）']['value']) == 10
    assert view['settlement']['metrics']['unexplained_difference']['value'] == '0.00'
    assert row['充值卡退款（扣值）']['value'] is None
    assert row['回罐油']['value'] is None
    assert row['回罐油']['format'] == 'money'
    assert '待核对差额' not in headers


def test_missing_discount_is_not_inferred_from_receivable_balance(station):
    facts = data()
    facts['settlements'][0]['fuel_sales'] = '70'
    facts.update(discount_amount=None, discount_source='')
    view = FinancialFactService().save(station, '2026-09-30', facts, 0, '优惠缺凭证')
    block = build_confirmed_payment_model(None, {'confirmed_financial': view})['customer_block']
    discount = block['rows'][0][block['headers'].index('差额(优惠金额）')]
    assert view['data']['discount_amount'] is None
    assert Decimal(discount['value']) == 10


def test_payment_composition_counts_sales_orders_by_stable_channel(station):
    import json
    from petrol_station_app import database
    from petrol_station_app.financial_analytics_service import FinancialAnalyticsService
    facts = data()
    FinancialFactService().save(station, '2026-09-30', facts, 0, '构成回归')
    with database.connect() as connection:
        record = connection.execute('SELECT r.id,r.payload_json FROM order_records r JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND d.business_date=?', (station, '2026-09-30')).fetchone()
        original = json.loads(record['payload_json'])
        original['支付方式'] = 'cash'
        connection.execute('UPDATE order_records SET payload_json=? WHERE id=?', (json.dumps(original), record['id']))
        for order_type, number, extra in [('store', 'store-paid', {}), ('store', 'store-cancelled', {'订单状态':'已取消'}), ('recharge', 'recharge-only', {'订单状态':'已支付'})]:
            payload = {'订单号':number, '支付时间':'2026-09-30 10:00:00', '支付方式':'cash', '实付金额':5, **extra}
            connection.execute('''INSERT INTO order_records(business_day_id,import_batch_id,order_type,order_no,payment_time,payload_json,created_at)
                SELECT business_day_id,import_batch_id,?,?,payment_time,?,created_at FROM order_records WHERE id=?''',
                (order_type,number,json.dumps(payload),record['id']))
        connection.commit()
    # Reconfirm after source replacement; counts use real source orders, not amounts.
    FinancialFactService().save(station, '2026-09-30', facts, 1, '核对来源变更')
    payload = {'data_quality': {'cutoff':'2026-09-30', 'recent_dates':['2026-09-30'], 'previous_dates':[]},
               'current_business_date':'2026-09-30', 'rolling_30_business_dates':['2026-09-30'],
               'fact_breakdowns': {'oil':[{'name':'92#','orders':1}], 'payment':[]}}
    def analyze():
        service = FinancialAnalyticsService()
        inputs = service.read_inputs(station, payload['data_quality']['cutoff'], payload['current_business_date'])
        return service.apply(deepcopy(payload), inputs)

    from copy import deepcopy
    result = analyze()
    oil = result['fact_breakdowns']['oil'][0]
    assert oil['receivable_amount'] == '100.00'
    rows = {row['channel_id']:row for row in result['fact_breakdowns']['payment']}
    assert rows['cash']['orders'] == 2
    assert rows['member']['orders'] == 0
    assert rows['cash']['paid_amount'] == '80.00'
    assert rows['member']['paid_amount'] == '20.00'
    assert '不含充值' in rows['cash']['orders_source']
    # Disabling affects admission of new transactions, never historical counts/amounts.
    before = deepcopy(result['fact_breakdowns']['payment'])
    service = FinancialFactService()
    channel = next(row for row in service.channels(station)['channels'] if row['channel_id'] == 'cash')
    service.save_channel(station, 'cash', {**channel, 'active': False}, channel['revision'], '停用仍保留历史')
    assert service.map_channel(station, 'cash') == 'other'
    after = analyze()['fact_breakdowns']['payment']
    assert after == before
    assert all(row['paid_amount'] is not None for row in after)
    assert sum(row['orders'] for row in after) == 2
    assert not any(row['channel_id'] == 'other' for row in after)
    channel = next(row for row in service.channels(station)['channels'] if row['channel_id'] == 'cash')
    service.save_channel(station, 'cash', {**channel, 'active': True}, channel['revision'], '重新启用回归')
    assert analyze()['fact_breakdowns']['payment'] == before


def test_recharge_refund_column_excludes_fuel_refunds_and_keeps_unknown_missing(station):
    view = FinancialFactService().save(station, '2026-09-30', data(), 0, '退款分类回归')
    view['refunds'] = [
        {'status':'confirmed', 'original_order_type':'fuel', 'amount':'7'},
        {'status':'confirmed', 'original_order_type':'recharge', 'amount':'3'},
    ]
    def amount():
        block = build_confirmed_payment_model(None, {'confirmed_financial':view})['customer_block']
        return block['rows'][1][block['headers'].index('充值卡退款（扣值）')]['value']
    assert Decimal(amount()) == 3
    view['refunds'][1]['original_order_type'] = None
    assert amount() is None
    del view['refunds']
    assert amount() is None
