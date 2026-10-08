"""Pure projections of confirmed financial facts into the three original reports.

No source orders, payment classifications or averages become financial facts here.
Decimal strings remain exact through the preview boundary.
"""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from copy import deepcopy


NUMERIC_FORMATS = {'money', 'volume', 'tons', 'price', 'count'}


def numeric_missing(value, fmt):
    if fmt not in NUMERIC_FORMATS:
        return False
    try:
        return not Decimal(str(value)).is_finite()
    except (InvalidOperation, ValueError):
        return True


def cell(value=None, fmt='text', source='', *, status='confirmed', **extra):
    missing = numeric_missing(value, fmt)
    return {'value': value, 'format': fmt, 'source': source, 'missing': missing,
            'pending': missing, 'status': 'missing' if missing else status,
            'editable': False, 'key': None, 'dirty': False, 'fill': None, **extra}


def total(values, places=2):
    values = list(values)
    if not values or any(value in (None, '') for value in values):
        return None
    with localcontext() as context:
        context.prec = 50
        value = sum((Decimal(str(v)) for v in values), Decimal(0))
        return format(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), 'f')


def difference(left, right, places=2):
    if left in (None, '') or right in (None, ''):
        return None
    return format((Decimal(str(left)) - Decimal(str(right))).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP), 'f')


def block(title, headers, rows, total_row=None):
    return {'title': title, 'headers': headers, 'rows': rows,
            **({'total_row': total_row} if total_row else {})}


def metric(view, key, fmt='money'):
    descriptor = view['settlement']['metrics'][key]
    return cell(descriptor.get('value'), fmt, descriptor.get('source', ''),
                status=descriptor.get('status', 'missing'))


def notes(view):
    settlement = view['settlement']
    return [f"财务规则 {settlement['financial_rule_version']}；来源修订 {view['source_revision']}；确认事实修订 {view['revision']}。",
            '销售结算包含会员消费；资金净流入排除会员消费，包含充值本金，扣除当日实际资金退款。',
            '优惠前应收按确认挂牌价档计算；赠金、优惠和待核对差额分别展示。'] + [item['message'] for item in settlement['missing_items'] + settlement['warnings']]


def finance_block(view):
    from .financial_snapshot_model import METRIC_LABELS
    return block('确认财务汇总', ['指标', '数值', '单位', '确认状态', '来源'], [
        [cell(label), metric(view, key, 'volume' if unit == 'L' else 'money'), cell(unit),
         cell('待录入／不完整' if view['settlement']['metrics'][key]['missing'] else '已确认'),
         cell(view['settlement']['metrics'][key]['source'])]
        for key, label, unit in METRIC_LABELS
    ] + [[cell({'platform':'平台优惠','member':'会员优惠','other':'其他明确优惠','unclassified':'优惠类型待确认'}[row['kind']]+'（已含于明确优惠）'),
          cell(row.get('amount'),'money',row.get('source','')),cell('元'),cell('待录入' if row.get('amount') is None else '已确认金额'),
          cell(row.get('source',''))] for row in view['settlement'].get('discount_breakdown',[])])


def _facts(view):
    return view.get('data') or {}


def _confirmed(view):
    return _facts(view).get('confirmed') is True


def oil_values(view):
    """Use shared oil metrics; older service compatibility only sums raw pumps."""
    existing = view['settlement'].get('oil_metrics')
    if existing is not None:
        return existing
    grouped = {}
    for pump in _facts(view).get('pumps', []):
        grouped.setdefault(pump['oil'], []).append(pump)
    result = {}
    for oil, rows in grouped.items():
        gross = total([row.get('gross_liters') for row in rows], 12) if _confirmed(view) else None
        returned = total([row.get('returned_liters') for row in rows], 12) if _confirmed(view) else None
        net = difference(gross, returned, 12)
        indexes = [i for i, row in enumerate(_facts(view).get('price_tiers', [])) if row['oil'] == oil]
        receivable = total([view['settlement']['tier_receivables'][i] for i in indexes]) if indexes else None
        if any(item.get('oil') == oil for item in view['settlement']['missing_items']):
            receivable = None
        result[oil] = {'gross_liters': gross, 'returned_liters': returned, 'net_liters': net, 'receivable': receivable}
    return result


def price_tier_block(view):
    confirmed = _confirmed(view)
    rows = []
    for index, tier in enumerate(_facts(view).get('price_tiers', [])):
        amount = view['settlement']['tier_receivables'][index]
        rows.append([cell(tier['oil']), cell(tier.get('unit_price') if confirmed else None, 'price', '确认挂牌价档'),
                     cell(tier.get('net_liters') if confirmed else None, 'volume', '确认价档分配'),
                     cell(amount, 'money', '价档净量×挂牌价；逐档四舍五入到分')])
    if not rows:
        rows = [[cell('待录入'), cell(None, 'price'), cell(None, 'volume'), cell(None, 'money')]]
    return block('确认挂牌价档与优惠前应收', ['油品', '挂牌价/元', '净销量/L', '应收金额/元'], rows,
                 [cell('合计'), cell(''), metric(view, 'net_liters', 'volume'), metric(view, 'fuel_receivable')])


# Preserve the original customer columns and stable historical identities.
# Channel labels/keywords select display slots only, never transaction identity.
CANONICAL_CHANNELS = [
    ('现金', {'现金'}), ('本站会员卡消费', {'会员卡', '会员', '储值', '本站会员卡消费', '会员卡消费'}),
    ('富友收款', {'富友', '富友收款'}), ('易宝收款', {'易宝', '易宝收款'}),
    ('电汇', {'电汇', '对公'}), ('北国', {'北国'}), ('滴滴', {'滴滴'}),
    ('团油', {'团油'}), ('抖音', {'抖音'}), ('交行', {'交行'})]


def channels_for_customer(view):
    slots = {label: None for label, _ in CANONICAL_CHANNELS}
    extras = []
    seen = {row['channel_id'] for row in _facts(view).get('settlements', [])} | {row.get('channel_id') for row in view.get('refunds', [])}
    channels = sorted(view.get('channels') or [], key=lambda c: (c['display_order'], c['channel_id']))
    for channel in channels:
        if not channel['active'] and channel['channel_id'] not in seen:
            continue
        candidate = next((label for label, aliases in CANONICAL_CHANNELS
                          if channel['label'] in aliases), None)
        if candidate and slots[candidate] is None:
            slots[candidate] = channel
        else:
            extras.append(channel)
    used_labels = {label for label, _ in CANONICAL_CHANNELS} | {
        '类别', '销售数量', '应收金额', '充值返利', '充值卡退款（扣值）',
        '实收金额', '差额', '回罐金额', '回罐数量', '说明', '备注',
    }
    for index, channel in enumerate(extras):
        label = channel['label']
        display = label if label not in used_labels else f"{label} [{channel['channel_id']}]"
        while display in used_labels:
            display += f" [{channel['channel_id']}]"
        extras[index] = {**channel, 'display_label': display}
        used_labels.add(display)
    return slots, extras


def channel_value(view, channel, field):
    if not _confirmed(view) or not _facts(view).get('settlements'):
        return None
    if channel is None:
        return '0.00'
    if channel.get('kind') == 'other':
        return None
    shared = view['settlement'].get('channel_metrics', {}).get(channel['channel_id'], {}).get(field)
    if shared is not None:
        return shared.get('value')
    if field == 'actual_refunds':
        events = [r for r in view.get('refunds', []) if r.get('channel_id') == channel['channel_id']]
        if any(r.get('status') != 'confirmed' or r.get('amount') is None or not r.get('refunded_at') for r in events):
            return None
        return total([r['amount'] for r in events]) if events else '0.00'
    rows = [r for r in _facts(view)['settlements'] if r['channel_id'] == channel['channel_id']]
    if not rows:
        return '0.00'
    if len(rows) != 1:
        return None
    if field == 'sales_settlement':
        return total([rows[0].get(key) for key in ('fuel_sales', 'non_oil_sales')])
    return rows[0].get(field)


def confirmed_payment(model, view):
    legacy = deepcopy(model)
    slots, extras = channels_for_customer(view)
    base_headers = ['类别', '销售数量', '应收金额', '现金', '本站会员卡消费', '富友收款', '易宝收款',
                    '充值返利', '电汇', '充值卡退款（扣值）', '北国', '滴滴', '团油', '抖音', '交行']
    headers = base_headers + [c.get('display_label',c['label']) for c in extras] + ['实收金额', '差额（优惠及待核对）', '回罐油', '交班表现金', '备注']
    details = [('油品销售', 'fuel_sales', 'fuel_settlement'), ('会员充值', 'recharge_principal', 'recharge_principal'),
               ('非油品销售', 'non_oil_sales', None)]
    rows = []
    for label, field, paid_key in details:
        paid = metric(view, paid_key) if paid_key else metric(view, 'non_oil_settlement') if 'non_oil_settlement' in view['settlement']['metrics'] else cell(
            difference(view['settlement']['metrics']['sales_settlement']['value'], view['settlement']['metrics']['fuel_settlement']['value']),
            'money', '确认非油品结算')
        if field == 'fuel_sales':
            volume, receivable = metric(view, 'net_liters', 'volume'), metric(view, 'fuel_receivable')
            # The customer original difference includes ALL reductions; explicit discounts and unknown balance remain distinct in financial_block.
            delta = cell(difference(receivable['value'], paid['value']), 'money', '优惠前应收－油品结算；优惠与待核对差额另列', allow_negative=True)
        else:
            volume, receivable, delta = cell('', 'text'), cell('', 'text'), cell('', 'text')
        row = [cell(label), volume, receivable]
        for header in base_headers[3:]:
            if header == '充值返利':
                row.append(metric(view, 'recharge_bonus') if label == '会员充值' else cell('0.00', 'money', '赠金另列，不计结算及资金收入'))
            elif header == '充值卡退款（扣值）':
                row.append(cell(None, 'money', '会员余额扣值与实际资金退款不同；来源未提供，不计销售合计'))
            else:
                channel = slots[header]
                row.append(cell(channel_value(view, channel, field), 'money', '确认渠道明细',
                                channel_id=channel['channel_id'] if channel else None))
        row += [cell(channel_value(view, c, field), 'money', '确认渠道明细', channel_id=c['channel_id']) for c in extras]
        row += [paid, delta, cell(None, 'money', '回罐升数按确认泵码；回罐金额未提供'),
                legacy['summary_block']['rows'][0][9] if label == '油品销售' else cell(''),
                cell('销售结算含会员消费；实际退款、赠金和资金净流入另列' if label == '油品销售' else
                     '仅充值本金，不含赠金，不混入销售结算' if label == '会员充值' else '确认渠道非油品结算')]
        rows.append(row)
    total_row = [cell('合计'), metric(view, 'net_liters', 'volume'), metric(view, 'fuel_receivable')]
    channel_columns = {**slots, **{c.get('display_label', c['label']): c for c in extras}}
    for col in range(3, len(headers) - 5):
        if headers[col] in channel_columns:
            channel = channel_columns[headers[col]]
            descriptor = view['settlement'].get('channel_metrics', {}).get(channel['channel_id'], {}).get('sales_settlement') if channel else None
            total_row.append(cell(channel_value(view, channel, 'sales_settlement'), 'money',
                                  descriptor['source'] if descriptor else '确认渠道油品及非油品原值汇总后四舍五入到分',
                                  channel_id=channel['channel_id'] if channel else None, fill='total'))
        else:
            values = [rows[i][col]['value'] for i in (0, 2)]
            total_row.append(cell(total(values), 'money', '确认分项合计', fill='total'))
    # Recharge principal is separate from sales settlement; no combined income total.
    total_row += [metric(view, 'sales_settlement'), rows[0][-4], rows[0][-3], rows[0][-2], cell('本行渠道及实收为销售合计，不含充值本金；赠金与退款另列')]
    total_row[len(headers)-5]['source'] = '销售结算合计（不含充值本金）；充值另列'
    for item in total_row:
        item['fill'] = 'total'
    customer = block('客户原表对照（确认财务）', headers, rows, total_row)
    customer['bindings'] = []  # Confirmed facts are edited in the financial editor, not legacy payment-review.
    channel_list = [slots[label] for label, _ in CANONICAL_CHANNELS if slots[label] is not None] + extras
    split_headers = ['类别'] + [c.get('display_label',c['label']) for c in channel_list] + ['合计/元']
    split_rows = [[cell(label)] + [cell(channel_value(view,c,field), 'money','确认渠道明细',channel_id=c['channel_id']) for c in channel_list] + [rows[i][-5]]
                  for i,(label,field,_) in enumerate(details)]
    split_rows += [[cell(label)] + [cell(channel_value(view,c,field), 'money','确认渠道明细',channel_id=c['channel_id']) for c in channel_list] + [metric(view,key)]
                   for label,field,key in [('充值赠金（不计资金收入）','recharge_bonus','recharge_bonus'),('当日实际资金退款','actual_refunds','actual_refunds')]]
    model.update({'customer_block':customer, 'split_block':block('确认支付渠道销售与充值本金',split_headers,split_rows),
                  'summary_block':finance_block(view), 'financial_block':finance_block(view),
                  'order_reference_block':legacy['summary_block'], 'order_split_reference_block':legacy['split_block'],
                  'summary_cards':[{'label':label,'value':view['settlement']['metrics'][key]['value'],'format':'money'}
                                   for label,key in [('销售结算','sales_settlement'),('资金净流入','net_cash_inflow'),('充值本金','recharge_principal'),('当日实际退款','actual_refunds')]],
                  'notes':notes(view) + legacy['notes'],
                  'meta':{**legacy['meta'], 'financial_rule_version':view['settlement']['financial_rule_version'],
                          'financial_confirmed':True, 'document_confirmed':bool((view.get('data') or {}).get('confirmed')), 'reference_only':not view['settlement']['can_generate'], 'financial_complete':view['settlement']['can_generate']}})
    model['order_reference_block']['title'] = '订单收款参考（不替代确认财务）'
    model['order_split_reference_block']['title'] = '订单支付渠道参考（不替代确认财务）'
    for reference in (model['order_reference_block'], model['order_split_reference_block']):
        for row in reference['rows'] + ([reference['total_row']] if reference.get('total_row') else []):
            for item in row:
                item['editable'], item['key'], item['status'] = False, None, 'reference'
    return model


def confirmed_sales(model, view, shift_input):
    legacy = deepcopy(model)
    oils = oil_values(view)
    density = shift_input.get('density') or {}
    history = shift_input.get('confirmed_sales_history') or {}
    rows, comparisons, raw_tons, raw_cumulative_tons = [], [], [], []
    order_rows = {row[0]['value']:row for row in legacy['summary_block']['rows']}
    order_oils = {row[0]['value']:row for row in legacy['summary_block']['rows']}
    shared_comparisons = {row['oil']:row for row in view['settlement'].get('order_comparison', [])}
    for oil in sorted(set(oils) | set(order_oils)):
        values = oils.get(oil) or {}
        net = values.get('net_liters') if _confirmed(view) else None
        with localcontext() as context:
            context.prec = 50
            tons = Decimal(str(net))*Decimal(str(density[oil]))/1000 if net is not None and density.get(oil) is not None else None
        previous = (history.get('previous_by_oil') or {}).get(oil)
        cumulative = (history.get('cumulative_tons_by_oil') or {}).get(oil)
        raw_tons.append(tons)
        raw_cumulative_tons.append(cumulative)
        rows.append([cell(oil),cell(net,'volume','确认泵码毛走字－回罐'),cell(total([tons],4),'tons','确认净量×密度'),
                     cell(previous,'volume','前日确认泵码净量'),cell(difference(net,previous),'volume','本日－前日确认净量',allow_negative=True),
                     cell(order_rows[oil][5]['value'] if oil in order_rows else None,'count','订单明细（仅订单数）',status='reference'),
                     cell(total([cumulative],4),'tons','历史确认净量×各业务日密度'),cell('确认泵码净销量；缺日不补零')])
        order = shared_comparisons[oil]['order_liters'] if oil in shared_comparisons else order_rows[oil][1]['value'] if oil in order_rows else '0'
        gross, returned = values.get('gross_liters'), values.get('returned_liters')
        delta = shared_comparisons[oil]['difference_liters'] if oil in shared_comparisons else difference(net, order)
        status = '待录入确认泵码' if delta is None else '风险：净销量差异超过1L' if abs(Decimal(delta)) > 1 else '差额保留；在1L以内'
        comparisons.append([cell(oil),cell(gross,'volume','确认泵码毛走字'),cell(returned,'volume','确认回罐'),cell(net,'volume','确认泵码净量'),
                            cell(order,'volume','订单参考',status='reference'),cell(difference(gross,order),'volume',allow_negative=True),cell(delta,'volume',allow_negative=True),cell(status)])
    total_row = [cell('合计'),metric(view,'net_liters','volume'),cell(total(raw_tons,4),'tons','各油品确认净量×密度原值汇总后四舍五入到四位'),
                 cell(total([r[3]['value'] for r in rows]),'volume'),cell(total([r[4]['value'] for r in rows]),'volume',allow_negative=True),
                 cell(total([r[5]['value'] for r in rows],0),'count',status='reference'),cell(total(raw_cumulative_tons,4),'tons','各油品历史确认吨数原值汇总后四舍五入到四位'),cell('确认财务；缺项合计不完整')]
    for item in total_row:
        item['fill']='total'
    net = view['settlement']['metrics']['net_liters']['value']
    order_total = legacy['volume_caliber']['primary_value']
    if 'order_comparison' in view['settlement']:
        order_total=total([item['order_liters'] for item in view['settlement']['order_comparison']],12)
    delta = difference(net,order_total,12)
    model.update({'summary_block':block('确认泵码口径销售明细',['品名','泵码净销量/L','确认销量吨数/T','前日确认销量/L','较前日增减/L','订单数','确认累计吨数/T','口径说明'],rows,total_row),
                  'comparison_block':block('销量口径对照',legacy['comparison_block']['headers'],comparisons),
                  'financial_block':finance_block(view),'tier_block':price_tier_block(view),'order_reference_block':legacy['summary_block'],
                  'summary_cards':[{'label':'泵码净销量','value':net,'format':'volume'},
                                   {'label':'优惠前油品应收','value':view['settlement']['metrics']['fuel_receivable']['value'],'format':'money'},
                                   {'label':'销售结算','value':view['settlement']['metrics']['sales_settlement']['value'],'format':'money'},
                                   {'label':'资金净流入','value':view['settlement']['metrics']['net_cash_inflow']['value'],'format':'money'}],
                  'volume_caliber':{'primary_label':'确认泵码净销量','primary_value':net,'meter_available':net is not None,
                                    'meter_gross':total([r[1]['value'] for r in comparisons]),'returned':total([r[2]['value'] for r in comparisons]),
                                    'meter_net':net,'net_delta':delta,'status':'待录入' if delta is None else '风险' if abs(Decimal(delta))>1 else '差额保留',
                                    'note':'订单销量单列参考；差异超过1L提示风险，1L以内仍保留差额。'},
                  'notes':notes(view)+legacy['notes'],
                  'meta':{**legacy['meta'],'volume_source':'确认泵码净销量','financial_confirmed':True,'document_confirmed':bool((view.get('data') or {}).get('confirmed')),'reference_only':not view['settlement']['can_generate'],'financial_rule_version':view['settlement']['financial_rule_version']}})
    model['order_reference_block']['title']='订单销量与历史参考（不替代确认泵码）'
    return model


def confirmed_handover(model, view):
    model['financial_block']=finance_block(view)
    model['tier_block']=price_tier_block(view)
    oils=oil_values(view)
    model['pump_block']=block('确认泵码净销量',['油品','毛走字/L','回罐/L','净销量/L','优惠前应收/元'],[
        [cell(oil),cell(values.get('gross_liters') if _confirmed(view) else None,'volume','确认泵码'),
         cell(values.get('returned_liters') if _confirmed(view) else None,'volume','确认回罐'),
         cell(values.get('net_liters') if _confirmed(view) else None,'volume','确认泵码净量'),
         cell(values.get('fuel_receivable', values.get('receivable')) if _confirmed(view) else None,'money','确认逐挂牌价档应收')]
        for oil,values in sorted(oils.items())],
        [cell('合计'),cell(total([v.get('gross_liters') for v in oils.values()]) if _confirmed(view) else None,'volume'),
         cell(total([v.get('returned_liters') for v in oils.values()]) if _confirmed(view) else None,'volume'),metric(view,'net_liters','volume'),metric(view,'fuel_receivable')])
    model['summary_cards']=[{'label':label,'value':view['settlement']['metrics'][key]['value'],'format':fmt}
                            for label,key,fmt in [('泵码净销量','net_liters','volume'),('优惠前应收','fuel_receivable','money'),('销售结算','sales_settlement','money'),('资金净流入','net_cash_inflow','money')]]
    model['notes']=notes(view)+model['notes']
    model['meta'].update({'financial_confirmed':True,'document_confirmed':bool((view.get('data') or {}).get('confirmed')),'reference_only':not view['settlement']['can_generate'],'financial_rule_version':view['settlement']['financial_rule_version']})
    return model
