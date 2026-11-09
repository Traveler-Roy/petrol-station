from petrol_station_app.order_discount_tiers import order_discount_tiers

def order(price, liters, paid='1', status='已支付'):
    return {'油号':'92#车用汽油','本次优惠价(元/升)':price,'挂牌价(元/升)':'9','油量(升)':liters,'实付金额':paid,'订单状态':status,'支付方式':'现金支付'}

def test_explicit_discount_not_paid_ratio():
    rows=order_discount_tiers([order('6.19','10'),order('6.19','20','150'),order('6.39','5'),order('6.19','999',status='已退款')])
    assert [(r['unit_price'],r['net_liters']) for r in rows]==[('6.19','30'),('6.39','5')]
    assert rows[0]['report_channels']['cash']=='30'

def test_missing_price_not_inferred():
    rows=order_discount_tiers([order(None,'10','60')])
    assert rows[0]['unit_price'] is None
    assert rows[0]['net_liters']=='10'
