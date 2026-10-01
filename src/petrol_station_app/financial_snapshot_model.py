"""One confirmed-fact snapshot shared by the three exported workbooks."""
from __future__ import annotations


METRIC_LABELS = (
    ('net_liters', '泵码净销量', 'L'),
    ('fuel_receivable', '油品应收金额', '元'),
    ('fuel_settlement', '油品销售结算', '元'),
    ('sales_settlement', '销售结算（油品＋非油品）', '元'),
    ('member_consumption', '会员卡消费（已计入结算）', '元'),
    ('recharge_principal', '充值本金', '元'),
    ('recharge_bonus', '充值赠金（不计资金流入）', '元'),
    ('actual_refunds', '当日实际资金退款', '元'),
    ('net_cash_inflow', '资金净流入', '元'),
    ('discount', '明确来源优惠', '元'),
    ('gross_difference', '应收与油品结算差额', '元'),
    ('unexplained_difference', '待核对差额', '元'),
)


def financial_snapshot_model(view):
    result = view['settlement']
    return {
        'title':'确认财务复算', 'business_date':view['business_date'], 'station_name':view['station_name'],
        'headers':['指标', '数值', '单位', '确认状态', '来源'],
        'source_revision':view['source_revision'], 'financial_revision':view['revision'],
        'calculation_version':result['financial_rule_version'],
        'rows':[
            [{'value':label, 'format':'text'}, {**result['metrics'][key], 'format':'volume' if unit=='L' else 'money'},
             {'value':unit, 'format':'text'}, {'value':'缺失／待确认' if result['metrics'][key]['missing'] else '已确认', 'format':'text'},
             {'value':result['metrics'][key]['source'], 'format':'text'}]
            for key,label,unit in METRIC_LABELS
        ],
        'notes':['本页展示与三表主表共用的确认事实复算；订单参考资料不替代正式财务指标。']
                 + [r['message'] for r in result['missing_items']] + [r['message'] for r in result['warnings']],
    }
