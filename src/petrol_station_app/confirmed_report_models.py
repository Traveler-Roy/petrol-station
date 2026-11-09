"""Confirmed financial presentation shared by preview and workbook main tables.

Economic totals come exclusively from calculate_settlement. Order facts remain
independent counts and reconciliation references; missing facts never become 0.
"""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib

from .analytics import build_dashboard_summary
from .financial_snapshot_model import financial_snapshot_model
from .report_cell_semantics import numeric_missing
from .report_calculations import auto_price_tier_rows, classified_price_detail_rows, price_detail_freshness


def cell(value=None, *, format='text', source='', status=None, **attributes):
    missing = value is None or numeric_missing(value, format)
    return {'value': value, 'format': format, 'missing': missing, 'pending': missing and status != 'not_applicable',
            'status': 'not_applicable' if status == 'not_applicable' else 'missing' if missing else status or 'confirmed', 'source': source,
            'editable': False, 'key': None, 'dirty': False, **attributes}


def metric(view, key):
    return cell(**view['settlement']['metrics'][key], format='volume' if key == 'net_liters' else 'money')


def numeric(value):
    try:
        result = Decimal(str(value)) if value not in (None, '') else None
        return result if result is not None and result.is_finite() else None
    except InvalidOperation:
        return None


def total(values, places=None):
    values = list(values)
    numbers = [numeric(value) for value in values]
    if not numbers or any(value is None for value in numbers):
        return None
    with localcontext() as context:
        context.prec = 50
        result = sum(numbers, Decimal(0))
        if places is not None:
            result = result.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)
        return format(result, 'f')


def difference(first, second):
    a, b = numeric(first), numeric(second)
    if a is None or b is None:
        return None
    with localcontext() as context:
        context.prec = 50
        return format(a - b, 'f')


def visible_sum(descriptors, *, source):
    """Report-only running subtotal; never replaces settlement readiness/metrics.

    Missing entries remain missing. Incomplete sums carry a visible label in
    both the worksheet and browser, so they cannot look like final totals.
    """
    items = [d for d in descriptors if d.get('status') != 'not_applicable']
    if not items:
        return cell(None, format='money', source=source, status='not_applicable')
    known = [d['value'] for d in items if numeric(d.get('value')) is not None]
    missing = sum(1 if numeric(d.get('value')) is None else d.get('missing_count',0) if d.get('partial') else 0 for d in items)
    result = cell(total(known), format='money', source=source,
                  status='reference' if missing or any(d.get('status') == 'reference' for d in items) else None)
    if missing and known:
        result.update(partial=True, missing_count=missing, display_note=f'已填小计，缺 {missing} 项')
    return result


def tons(volume, density):
    a, b = numeric(volume), numeric(density)
    if a is None or b is None or b <= 0:
        return None
    with localcontext() as context:
        context.prec = 50
        return format((a * b / Decimal(1000)).quantize(Decimal('.0001'), rounding=ROUND_HALF_UP), 'f')


def block(title, headers, rows, total_row=None):
    result = {'title': title, 'headers': headers, 'rows': rows}
    if total_row is not None:
        for descriptor in total_row:
            descriptor['fill'] = 'total'
        result['total_row'] = total_row
        result['complete'] = all(not descriptor['missing'] for descriptor in total_row
                                 if descriptor['format'] != 'text' and descriptor['status'] != 'not_applicable')
    return result


def common(view):
    result = view['settlement']
    return {'financial_snapshot': financial_snapshot_model(view),
            'financial_block': block('确认财务汇总', ['指标', '数值', '单位', '确认状态', '来源'],
                                     financial_snapshot_model(view)['rows']),
            'notes': ['财务主销量为已确认泵码毛走字减回罐；销售结算含会员消费，资金流入排除会员消费和赠金。',
                      '缺失数值保留空白，合计缺项时不完整；旧订单仅作核对参考。']
                     + [item['message'] for item in result['missing_items']] + [item['message'] for item in result['warnings']],
            'meta': {'confirmed_financial': True, 'calculation_version': result['financial_rule_version'],
                     'source_revision': view['source_revision'], 'financial_revision': view['revision']}}


def comparison_block(view):
    oils = view['settlement']['oil_metrics']
    rows = []
    for item in view['settlement'].get('order_comparison', []):
        pump = oils.get(item['oil'], {})
        row = [cell(item['oil'])]
        row += [cell(value, format='volume', source='确认泵码／原订单独立核对') for value in (
            pump.get('gross_liters'), pump.get('returned_liters'), item['pump_net_liters'], item['order_liters'],
            difference(pump.get('gross_liters'), item['order_liters']), item['difference_liters'])]
        row.append(cell('超过1L，需核对' if item['risk'] else '差异保留' if item['risk'] is False else '资料缺失'))
        rows.append(row)
    return block('销量口径对照', ['油品', '泵码毛走字/L', '回罐/L', '泵码净销量/L', '订单销量/L',
                              '差异(毛－订单)/L', '差异(净－订单)/L', '核对状态'], rows)


def tier_block(view):
    data = view.get('data') or {}
    confirmed = data.get('confirmed') is True and view.get('source_binding_status') != 'changed'
    rows = []
    for index, tier in enumerate(data.get('price_tiers', [])):
        oil = view['settlement']['oil_metrics'].get(tier['oil'], {})
        rows.append([cell(tier['oil']), cell(tier.get('unit_price') if confirmed else None, format='price', source=data.get('source', '')),
                     cell(tier.get('net_liters') if confirmed else None, format='volume', source=data.get('source', '')),
                     cell(view['settlement']['tier_receivables'][index] if oil.get('fuel_receivable') is not None else None,
                          format='money', source='逐挂牌价档净量×单价，逐档舍入到分')])
    return block('确认挂牌价档', ['品种', '挂牌价/元每升', '价档净销量/L', '应收金额/元'], rows,
                 [cell('合计'), cell(''), metric(view, 'net_liters'), metric(view, 'fuel_receivable')])


def manual_price_block(shift_input):
    """Only saved manual rows are facts. Reference rows are in a separate block."""
    rows = []
    density = shift_input.get('financial_density', shift_input.get('density')) or {}
    for index, source in enumerate(shift_input.get('price_detail_rows') or []):
        oil = str(source.get('oil') or '')
        today = source.get('today_volume')
        previous = source.get('previous_volume')
        values = [oil, source.get('unit_price'), today, tons(today, density.get(oil)), previous,
                  difference(today, previous), source.get('traffic_count'), None]
        keys = ['oil', 'unit_price', 'today_volume', None, 'previous_volume', None, 'traffic_count', None]
        formats = ['text', 'price', 'volume', 'tons', 'volume', 'volume', 'count', 'tons']
        rows.append([cell(value if fmt == 'text' else format(numeric(value), 'f') if numeric(value) is not None else None,
                          format=fmt, source='已保存人工快报', key=f'price.{index}.{key}' if key else None,
                          editable=bool(key), dirty=bool(key))
                     for value, key, fmt in zip(values, keys, formats)])
    total_row = None
    if rows:
        # Traffic counts are per oil and appear once; do not count each tier again.
        traffic = {}
        for row in rows:
            traffic.setdefault(row[0]['value'], []).append(row[6]['value'])
        counts = [max(numeric(value) for value in values) if all(numeric(v) is not None for v in values) else None
                  for values in traffic.values()]
        total_row = [cell('合计'), cell('')] + [cell(total(row[index]['value'] for row in rows), format=fmt)
                                              for index, fmt in ((2, 'volume'), (3, 'tons'), (4, 'volume'), (5, 'volume'))]
        total_row += [cell(total(counts), format='count'), cell(None, format='tons', source='人工快报未提供累计事实')]
    return block('人工快报明细（仅已保存值）', ['项目', '单价', '今日销量/L', '吨数/T', '前日销量/L',
                                          '较前日增减', '车流量', '累计吨数/T'], rows, total_row)


def build_confirmed_sales_model(workbook, shift_input):
    view = shift_input['confirmed_financial']
    result = common(view)
    reference = build_dashboard_summary(workbook)
    counts = {item['name']: item['orders'] for item in reference.oil_breakdown}
    data=view.get('data') or {}
    for oil,field in (('92#','traffic_92'),('95#','traffic_95'),('0#','traffic_0')):
        if field in data:counts[oil]=data[field]
    history = shift_input.get('confirmed_sales_history') or {}
    density = shift_input.get('financial_density', shift_input.get('density')) or {}
    rows = []
    known_oils=set(view['settlement']['oil_metrics']) | set(counts)
    customer_volumes = None
    if data.get('sales_reference'):
        from .report_fact_scope import customer_sales_volumes
        customer_volumes = customer_sales_volumes(data)
        known_oils = set(customer_volumes)
    for oil in sorted(known_oils,key=lambda oil: (['92#','95#','0#'].index(oil) if oil in ['92#','95#','0#'] else 3,oil)):
        facts=view['settlement']['oil_metrics'].get(oil,{})
        volume = facts.get('net_liters')
        if customer_volumes is not None:
            volume = customer_volumes.get(oil)
        previous = history.get('previous_by_oil', {}).get(oil)
        from .report_fact_scope import sales_rows
        previous_rows=[r for r in sales_rows(data,shift_input.get('price_detail_rows')) if r['oil']==oil]
        if any('report_previous_volume' in r for r in previous_rows):
            previous=total(r.get('report_previous_volume') for r in previous_rows)
        field={'92#':'cumulative_before_92','95#':'cumulative_before_95','0#':'cumulative_before_0'}.get(oil)
        before=data.get(field) if field in data else history.get('cumulative_before_tons_by_oil',{}).get(oil)
        with localcontext() as context:
            context.prec=50
            current_tons=numeric(volume)*numeric(density.get(oil))/Decimal(1000) if numeric(volume) is not None and numeric(density.get(oil)) is not None else None
            cumulative=total([before,current_tons])
        status = 'reference' if view.get('preview_reference') else 'confirmed'
        volume_source = '本表已采用客户快报明细合计；不修改泵码或交接班价档' if customer_volumes is not None else facts.get('volume_source') or ('未确认表内试算' if view.get('preview_reference') else '确认泵码毛走字－确认回罐')
        rows.append([cell(oil), cell(volume, format='volume', status=status, source=volume_source),
                     cell(tons(volume, density.get(oil)), format='tons', status=status, source='确认净量×当日有效密度'),
                     cell(previous, format='volume', source='前一自然业务日；优先已保存报表，无新版保存记录时取有效原始资料参考，不代替财务确认'),
                     cell(difference(volume, previous), format='volume', allow_negative=True),
                     cell(counts.get(oil), format='count', source='原消费订单计数，不分摊泵码'),
                     cell(cumulative, format='tons', source='截至前日累计吨数＋今日销量×当日密度÷1000；缺少累计基数时留空'), cell('已确认泵码净量')])
    total_row = [cell('合计'), metric(view, 'net_liters')]
    if customer_volumes is not None:
        total_row[1] = cell(total(customer_volumes.values()), format='volume', source='本表客户快报明细合计')
    total_row += [cell(total(row[index]['value'] for row in rows), format=fmt)
                  for index, fmt in ((2, 'tons'), (3, 'volume'), (4, 'volume'))]
    total_row += [cell(total(row[5]['value'] for row in rows), format='count', source='各油品车流量合计'),
                  cell(total(row[6]['value'] for row in rows), format='tons'), cell('缺项时合计不完整')]
    def reference_block(title, references):
        return block(title, ['油品', '资料单价/元每升', '资料销量/L', '原消费订单数', '来源'],
            [[cell(row.get('oil'), status='reference'), cell(row.get('unit_price'), format='price', status='reference', source=title),
              cell(row.get('today_volume'), format='volume', status='reference', source=title),
              cell(row.get('traffic_count'), format='count', status='reference', source=title), cell(title, status='reference')]
             for row in references])
    result.update({'summary_cards': [dict(metric(view, key), label=label) for key, label in (
        ('net_liters', '泵码净销量'), ('sales_settlement', '销售结算'), ('net_cash_inflow', '资金净流入'), ('recharge_principal', '充值本金'))],
        'summary_block': block('确认泵码销售明细', ['品名', '泵码净销量/L', '确认吨数/T', '前日净销量/L',
                              '较前日增减/L', '有效订单数', '累计吨数/T', '口径说明'], rows, total_row),
        'comparison_block': comparison_block(view), 'price_block': manual_price_block(shift_input),
        'price_reference_block': tier_block(view),
        'order_price_reference_block': reference_block('订单价档参考（非财务指标）', auto_price_tier_rows(workbook, shift_input, density)),
        'classified_price_reference_block': reference_block('分类资料价档参考（非财务指标）', classified_price_detail_rows(workbook, shift_input, density)),
        'volume_caliber': {'primary_label': '确认泵码净销量', 'primary_value': metric(view, 'net_liters')['value'],
                          'meter_available': bool(rows), 'status': '已确认' if not metric(view, 'net_liters')['missing'] else '待确认',
                          'meter_gross': total(facts.get('gross_liters') for facts in view['settlement']['oil_metrics'].values()),
                          'returned': total(facts.get('returned_liters') for facts in view['settlement']['oil_metrics'].values()),
                          'meter_net': metric(view, 'net_liters')['value'],
                          'net_delta': total(item['difference_liters'] for item in view['settlement'].get('order_comparison', [])),
                          'note': '订单量独立用于差异核对，差异超过1L提醒，不覆盖确认泵码净量。'},
        'warnings': result['notes']})
    result['meta']['order_reference_by_oil'] = {item['name']: {'volume': item['volume'], 'traffic': item['orders']}
                                               for item in reference.oil_breakdown}
    result['meta']['density_by_oil'] = density
    freshness = price_detail_freshness(workbook, shift_input)
    result['meta'].update({key: value for key, value in freshness.items() if key != 'warnings'})
    result['warnings'].extend(freshness['warnings'])
    return result


def build_confirmed_payment_model(workbook, shift_input):
    view = shift_input['confirmed_financial']
    result = common(view)
    metrics = view['settlement']['metrics']
    channels = [channel for channel in view['channels'] if channel['active']
                or channel['channel_id'] in view['settlement']['channel_metrics']]
    values = view['settlement']['channel_metrics']
    from .report_models import CUSTOMER_PAYMENT_HEADERS
    headers = list(CUSTOMER_PAYMENT_HEADERS[:15])
    fixed_labels = {'现金': '现金', '本站会员卡消费': '本站会员卡消费', '富友收款': '富友收款', '易宝收款': '易宝收款',
                    '电汇': '电汇', '北国': '北国', '滴滴': '滴滴', '团油': '团油', '抖音': '抖音', '交行': '交行'}
    fixed_ids = {label: 'legacy-' + hashlib.sha256(label.encode('utf-8')).hexdigest()[:20] for label in fixed_labels}
    # 'other' is the system's unresolved-order placeholder, not a receipt channel.
    # Retain its facts and warnings in the model; omit it from the customer main table.
    used_ids = {row['channel_id'] for row in (view.get('data') or {}).get('settlements', [])}
    used_ids.update(row['channel_id'] for row in (view.get('reference_data') or {}).get('settlements', []))
    extra = [channel for channel in channels if channel['channel_id'] != 'other' and channel['label'].strip() != '免单'
             and channel['channel_id'] not in fixed_ids.values() and channel['channel_id'] in used_ids]
    headers += [channel['label'] + ('（渠道）' if channel['label'] in headers else '') for channel in extra] + list(CUSTOMER_PAYMENT_HEADERS[15:])
    def channel_amount(identifier, field):
        descriptor = values.get(identifier, {}).get(field)
        return cell(**descriptor, format='money') if descriptor else cell(None, format='money', source='未登记该渠道分项', status='not_applicable')
    def label_amount(label, field):
        return channel_amount(fixed_ids[label], field)
    categories = [('油品销售', 'fuel_sales', 'fuel_settlement'), ('会员充值', 'recharge_principal', 'recharge_principal'),
                  ('非油品销售', 'non_oil_sales', 'non_oil_settlement')]
    refunds = view.get('refunds')
    recharge_refund = (total([event['amount'] for event in refunds if event['original_order_type'] == 'recharge'] or ['0'])
                       if refunds is not None and all(event.get('status') == 'confirmed' and event.get('original_order_type') for event in refunds) else None)
    rows, split_rows, summary_rows = [], [], []
    for index, (label, field, metric_key) in enumerate(categories):
        amount = metric(view, metric_key)
        if amount['value'] is None:
            amount = visible_sum([channel_amount(c['channel_id'], field) for c in channels],
                                 source='本行已填渠道金额相加；缺项不按零计算，完整性仍按出报校验')
        row = [cell(label), metric(view, 'net_liters') if index == 0 else cell(None, format='volume', status='not_applicable'),
               metric(view, 'fuel_receivable') if index == 0 else cell(None, format='money', status='not_applicable')]
        for heading in headers[3:15]:
            if heading == '充值返利':
                row.append(metric(view, 'recharge_bonus') if index == 1 else cell(None, format='money', status='not_applicable'))
            elif heading == '充值卡退款（扣值）':
                row.append(cell(recharge_refund, format='money', source='实际退款事件关联的原充值订单；全部实际退款见确认财务汇总') if index == 1 else cell(None, format='money', status='not_applicable'))
            else:
                row.append(label_amount(fixed_labels[heading], field))
        row += [channel_amount(channel['channel_id'], field) for channel in extra]
        row += [amount, metric(view, 'discount') if index == 0 else cell(None, format='money', status='not_applicable'),
                cell(None, format='money', source='原栏为回罐金额，未确认金额不以回罐升数替代；回罐量见销售／交接班表', status='not_applicable'),
                cell((shift_input.get('return_oil_supplement') or {}).get('cash_actual') if (shift_input.get('return_oil_supplement') or {}).get('cash_actual') is not None else shift_input.get('cash_actual'), format='money', source='已保存人工交班现金',key='shift_cash',editable=True) if index == 0 else cell(None, format='money', status='not_applicable'),
                cell('含会员卡消费，不等同资金流入' if index == 0 else '赠金独立，不计本金和资金流入' if index == 1 else '按实际退款业务日扣资金，原消费保留' if index == 3 else '已确认非油品结算')]
        rows.append(row)
        split_rows.append([cell(label)] + [channel_amount(channel['channel_id'], field) for channel in channels])
        summary_rows.append([cell(label), amount, cell(row[-1]['value'])])
    # The total is sales settlement only. Principal, bonus and actual refunds
    # stay in their own rows and the separate net cash metric.
    sales_total = [cell('销售合计（不含充值）'), metric(view, 'net_liters'), metric(view, 'fuel_receivable')]
    for heading in headers[3:15]:
        if heading == '充值返利' or heading == '充值卡退款（扣值）':
            sales_total.append(cell(None, format='money', status='not_applicable'))
        else:
            pair = [label_amount(fixed_labels[heading], field) for field in ('fuel_sales', 'non_oil_sales')]
            sales_total.append(visible_sum(pair, source='本列油品＋非油品销售，不含充值；缺项不按零计算'))
    for channel in extra:
        pair = [channel_amount(channel['channel_id'], field) for field in ('fuel_sales', 'non_oil_sales')]
        sales_total.append(visible_sum(pair, source='本列油品＋非油品销售，不含充值；缺项不按零计算'))
    sales_amount = metric(view, 'sales_settlement')
    if sales_amount['value'] is None:
        sales_amount = visible_sum([channel_amount(c['channel_id'], field) for c in channels
                                    for field in ('fuel_sales', 'non_oil_sales')],
                                   source='已填油品＋非油品销售，不含充值；缺项不按零计算')
    sales_total += [sales_amount, metric(view, 'discount'),
                    cell(None, format='volume', status='not_applicable'), cell(None, format='money', status='not_applicable'),
                    cell('销售合计含会员消费；本金、赠金和退款不计入此行，资金净流入独立列示')]
    result.update({'summary_cards': [dict(metric(view, key), label=label) for key, label in (
        ('sales_settlement', '销售结算'), ('net_cash_inflow', '资金净流入'), ('recharge_principal', '充值本金'), ('actual_refunds', '实际退款'))],
        'customer_block': block('客户收款对照（确认事实）', headers, rows, sales_total),
        'summary_block': block('确认结算分类', ['类别', '金额/元', '口径说明'], summary_rows),
        'split_block': block('确认渠道拆分', ['类别'] + [channel['label'] for channel in channels], split_rows),
        'store_block': block('非油品核对', ['项目', '销售结算/元', '来源'],
                             [[cell('非油品销售'), metric(view, 'non_oil_settlement'), cell(metrics['non_oil_settlement']['source'])]]),
        'pending_block': block('待确认资料', ['项目', '来源', '影响'],
                               [[cell(item['message']), cell('确认事实检查'), cell('不能正式出报')]
                                for item in view['settlement']['missing_items']])})
    # New channels append after the customer's fixed A:T columns. Stable IDs
    # bind every amount, including two channels with the same display label.
    if extra:
        order = list(range(15)) + list(range(15+len(extra),20+len(extra))) + list(range(15,15+len(extra)))
        customer = result['customer_block']
        customer['headers'] = [customer['headers'][i] for i in order]
        customer['rows'] = [[row[i] for i in order] for row in customer['rows']]
        customer['total_row'] = [customer['total_row'][i] for i in order]
    result['notes'].append('油品优惠仅列明确凭证金额；待核对差额单列，不能自动归入优惠。')
    result['meta']['channel_ids'] = [channel['channel_id'] for channel in channels]
    result['split_block']['channel_ids'] = [None] + result['meta']['channel_ids']
    result['customer_block']['channel_ids'] = [None] * 3 + [fixed_ids.get(label) if fixed_ids.get(label) in {c['channel_id'] for c in channels} else None for label in headers[3:15]] + [c['channel_id'] for c in extra] + [None] * 5
    if extra: result['customer_block']['channel_ids'] = [result['customer_block']['channel_ids'][i] for i in order]
    from .report_payment_presentation import apply_customer_payment
    apply_customer_payment(result,view)
    return result


def apply_confirmed_handover_model(legacy_model, shift_input):
    view = shift_input['confirmed_financial']
    model = {**legacy_model, **common(view)}
    # Keep the customer's channel/price facts distinct from confirmed settlement.
    model['customer_classified_block'] = legacy_model['classified_block']
    rows = [[cell(oil)] + [cell(facts.get(field), format='volume', source='已确认泵码与回罐')
                          for field in ('gross_liters', 'returned_liters', 'net_liters')]
            + [cell(facts.get('fuel_receivable'), format='money', source='逐确认挂牌价档应收')]
            for oil, facts in view['settlement']['oil_metrics'].items()]
    model['classified_block'] = block('确认交接班结算', ['品种', '泵码毛走字/L', '回罐/L', '泵码净销量/L', '应收金额/元'], rows,
                                     [cell('合计'), cell(total(row[1]['value'] for row in rows), format='volume'),
                                      cell(total(row[2]['value'] for row in rows), format='volume'), metric(view, 'net_liters'), metric(view, 'fuel_receivable')])
    model['tier_block'] = tier_block(view)
    model['channel_block'] = build_confirmed_payment_model(None, shift_input)['split_block']
    model['classified_caliber'] = None
    model['summary_cards'] = [dict(metric(view, key), label=label) for key, label in (
        ('net_liters', '确认泵码净销量'), ('fuel_receivable', '油品应收'), ('sales_settlement', '销售结算'), ('net_cash_inflow', '资金净流入'))]
    model['warnings'] = model['notes'] + legacy_model.get('warnings', [])
    # Physical gun/tank readings are independent references and never override totals.
    model['gun_block']['title'] = '油枪原始／人工读数（核对参考）'
    model['tank_block']['title'] = '现场实体油罐库存（核对参考）'
    return model
