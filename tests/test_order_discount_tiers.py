from petrol_station_app.daily_prices import allocate_prices


def order_discount_tiers(orders):
    return allocate_prices(orders, {'oils': []})['price_tiers']

def order(price, liters, paid='1', status='已支付'):
    return {'油号':'92#车用汽油','本次优惠价(元/升)':price,'挂牌价(元/升)':'9','油量(升)':liters,'实付金额':paid,'订单状态':status,'支付方式':'现金支付'}

def test_transaction_price_not_discount_field():
    rows=order_discount_tiers([order('8.39','22.53','178.96'),order('8.19','22.53','174.45'),order('9','22.53','178.96'),order('9','999',status='已退款')])
    assert [(r['unit_price'],r['net_liters']) for r in rows]==[('7.74','22.53'),('7.94','45.06')]
    assert rows[1]['report_channels']['cash']=='45.06'

def test_round_each_order_half_up_before_grouping():
    rows=order_discount_tiers([order('9','2','12.37'),order('9','2','12.38'),order('9','1','6.184')])
    assert [(r['unit_price'],r['net_liters']) for r in rows]==[('6.18','1'),('6.19','4')]

def test_no_fallback_for_missing_paid_or_missing_zero_volume():
    rows=order_discount_tiers([order('9','10',None),order('9','0','60'),order('9',None,'60')])
    assert len(rows)==1 and rows[0]['unit_price'] is None and rows[0]['net_liters'] is None

def test_zero_paid_is_valid_zero_price():
    rows=order_discount_tiers([order(None,'10','0')])
    assert rows[0]['unit_price']=='0.00' and rows[0]['net_liters']=='10'
