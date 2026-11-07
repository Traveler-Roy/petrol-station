"""Customer payment sheet totals; principal/bonus remain separate in finance."""
from .confirmed_report_models import cell, metric, visible_sum, difference


def apply_customer_payment(model, view):
    data=view.get('data') or {}
    table=model['customer_block'];rows=table['rows'];headers=table['headers']
    rows[0][headers.index('应收金额')]=cell(
        (view.get('order_report_reference') or {}).get('fuel_paid_amount'),
        format='money', source='同站点、同业务日，订单状态为已支付的油品订单实付金额合计')
    received=headers.index('实收金额')
    refund_col=headers.index('充值卡退款（扣值）')
    existing_refund=rows[1][refund_col]
    rows[1][refund_col]=cell(data.get('payment_recharge_refund', existing_refund.get('value')),format='money',
        source='本表已从现金等收款分项扣除的退卡金额；充值合计加回本栏，不再扣一次；不自动登记实际退款流水',
        fact_target={'group':'report','field':'payment_recharge_refund'},
        automatic_default='payment_recharge_refund' not in data)
    bonus=metric(view,'recharge_bonus')
    if bonus['value'] is None:
        bonus=visible_sum([cell(**v['recharge_bonus'],format='money') for v in view['settlement']['channel_metrics'].values()],source='已填充值赠金分项小计')
    rows[1][headers.index('充值返利')]=bonus
    # Customer's recharge display includes the gift, not just cash principal.
    rows[1][received]=visible_sum([rows[1][received],bonus],
        source='本表按客户口径：充值本金＋充值返利；赠金不计资金看板实收')
    if 'payment_recharge_refund' in data:
        rows[1][received]=visible_sum([rows[1][received],rows[1][refund_col]],
            source='本表充值收款分项净额＋已扣退卡金额＋充值返利；与客户SUM(D5:O5)一致')
    rows[0][received+1]=cell(difference(rows[0][2]['value'],rows[0][received]['value']),
        format='money',allow_negative=True,source='原表差额＝油品应收－油品实收；可为负数，不等同凭证优惠')
    field='payment_recharge_receivable'
    rows[1][2]={**rows[1][received],'fact_target':{'group':'report','field':field},
        'source':'原格可修订；清空保留空白。'+rows[1][received].get('source','')}
    if field in data:
        rows[1][2]=cell(data[field],format='money',status='confirmed' if data.get('confirmed') else 'reference',
            source='已保存人工应收金额；仅用于班结表，不改实际收款',fact_target={'group':'report','field':field})
    rows[1][received+1]=cell(difference(rows[1][2]['value'],rows[1][received]['value']),
        format='money',allow_negative=True,source='本行应收－本表实收；差额不自动归入优惠')
    # The non-oil receivable is owned by the visible receipt details. Old
    # manually entered receivables remain in history but no longer override it.
    rows[2][2]=visible_sum([rows[2][col] for col,identifier in enumerate(table['channel_ids']) if identifier],
        source='非油品销售各收款分项自动汇总；未使用项可留空')
    rows[2][received+1]=cell(difference(rows[2][2]['value'],rows[2][received]['value']),
        format='money',allow_negative=True,source='非油品收款分项汇总应收－本表实收')
    summed=[cell('合计'),rows[0][1]]
    for col in range(2,len(headers)):
        if headers[col]=='备注':summed.append(cell('本表含充值与返利；资金净流入另按实际本金、收款及退款计算'))
        else:summed.append(visible_sum([row[col] for row in rows],source='本列油品、充值及非油品合计；空白不作为已确认零值'))
    table['total_row']=summed
    model['notes'].append('按用户确认：班结表充值应收/实收默认含本金与赠金，列合计包含三类业务；赠金仍不计资金净流入。充值应收可原格修订，非油品应收按本行收款分项自动汇总；油品应收及合计自动计算。')
    model['notes'].append('班结表油品应收取已支付油品订单实付合计；销售数量仍取交接班净销量，两者来源分别标注。')
