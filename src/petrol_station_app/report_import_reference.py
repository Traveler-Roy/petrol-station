"""Read-only suggestions from imported sources, never confirmed financial facts."""
import json
from copy import deepcopy
from decimal import Decimal, InvalidOperation, localcontext
from .analytics import normalize_oil_name
from .report_source_repository import ReportSourceRepository
from .sales_channel_bindings import order_binding_key, SalesChannelBindings
from .settlement_calculator import calculate_settlement, money
from .source_payment_channels import effective_order, named_channel


def number(value):
    try:
        n = Decimal(str(value))
        return n if n.is_finite() and n >= 0 else None
    except (InvalidOperation, ValueError):
        return None


def imported_reference(repo, day_id, channels, *, allocation=None):
    """Only explicit amounts are suggested; absent categories/returns stay absent."""
    data = dict(source='已导入订单明细／综合班报（自动带入，待核对）', confirmed=False,
                pumps=[], price_tiers=[], settlements=[], discount_amount=None, discount_source='')
    sources = ReportSourceRepository(repo.connection)
    records = [{**dict(r), 'data':json.loads(r['payload_json'])} for r in sources.orders(day_id)]
    saved = repo.facts(day_id)['data']
    day = sources.day(day_id)
    bindings = SalesChannelBindings(repo).resolve(day['station_name'], day['business_date'], saved, records)['bindings'] if day and saved else {}
    volumes, receivables, tiers, receipts, invalid = {}, {}, {}, {}, set()
    receipt_ids = set()
    bonus_values = []
    fuel_paid_values = []
    has_fuel_source = any(record['order_type'] == 'fuel' for record in records)
    store_due = []
    with localcontext() as ctx:
        ctx.prec = 50
        for record in records:
            kind, order = record['order_type'], record['data']
            if not effective_order(kind, order):
                continue
            if kind == 'fuel':
                # Independent of price tiers, manual receipts and channel
                # mapping: this is the customer's order-based receivable.
                fuel_paid_values.append(number(order.get('实付金额')))
                oil = normalize_oil_name(order.get('油号'))
                quantity, due, price = number(order.get('油量(升)')), number(order.get('应付金额')), number(order.get('挂牌价(元/升)'))
                if quantity is not None: volumes[oil] = volumes.get(oil, Decimal(0)) + quantity
                else: invalid.add(('volume', oil))
                if due is not None: receivables[oil] = receivables.get(oil, Decimal(0)) + due
                else: invalid.add(('due', oil))
                if price is not None and quantity is not None:
                    tiers[(oil, price)] = tiers.get((oil, price), Decimal(0)) + quantity
            if kind == 'store': store_due.append(number(order.get('应付金额')))
            if kind == 'recharge':
                bonus_values.append(number(order.get('优惠金额')))
            channel_order = order
            if kind in ('fuel', 'recharge') and '现金' in str(order.get('支付方式') or '') and '双屏' in str(order.get('订单来源') or ''):
                channel_order = {**order, '支付方式':'富友'}
                if '现金／富友按订单来源参考拆分' not in data['source']:
                    data['source'] += '；现金／富友按订单来源参考拆分，须核对实际收款凭证'
            identifier = named_channel(str(channel_order.get('支付方式') or '').strip(), channels)
            bound = bindings.get(order_binding_key(record))
            # Keep the existing cash/double-screen reference split; historical
            # sales bindings describe the raw method, not that report split.
            if bound and bound['status'] != 'unconfirmed' and channel_order is order:
                identifier = bound['channel_id']
            if identifier == 'other':
                continue  # Ambiguous labels never pick one of several stable IDs.
            receipt_ids.add(identifier)
            field = {'fuel':'fuel_sales','store':'non_oil_sales','recharge':'recharge_principal'}.get(kind)
            if field:
                value = number(order.get('实付金额'))
                key = (identifier, field)
                if value is None: invalid.add(key)
                else: receipts[key] = receipts.get(key, Decimal(0)) + value
        if bonus_values and all(v is not None for v in bonus_values):
            data['recharge_bonus_total'] = str(sum(bonus_values, Decimal(0)))
        shift = sources.shift(day_id)
        if shift:
            grouped = {}
            for row in json.loads(shift['gun_payload_json']).get('guns', []):
                oil = normalize_oil_name(row.get('oil')); price = number(row.get('price'))
                start, end = number(row.get('start_volume')), number(row.get('end_volume'))
                gross = end-start if start is not None and end is not None and end >= start else None
                key = (oil, price)
                grouped[key] = None if gross is None or (key in grouped and grouped[key] is None) else grouped.get(key, Decimal(0)) + gross
            for i, ((oil, price), gross) in enumerate(grouped.items()):
                identifier = 'imported-shift-'+str(i)
                data['pumps'].append(dict(oil=oil, report_row_id=identifier, gross_liters=str(gross) if gross is not None else None, returned_liters=None))
                data['price_tiers'].append(dict(oil=oil, report_row_id=identifier, unit_price=str(price) if price is not None else None, net_liters=None))
            # A named finance row may supply a field absent from orders, never
            # substitute receivable/total for an explicit received field.
            fields = {'fuel_sales':'加油实收','non_oil_sales':'购物金额','recharge_principal':'充值实收','recharge_bonus':'充值赠送'}
            finance = json.loads(shift['finance_payload_json']).get('rows', [])
            for row in finance:
                name = str(row.get('支付类型') or '')
                identifier = named_channel(name, channels)
                if identifier == 'other': continue
                receipt_ids.add(identifier)
                for field, source in fields.items():
                    key=(identifier, field); value=number(row.get(source))
                    if key not in receipts and key not in invalid and value is not None: receipts[key]=value
        else:
            for (oil, price), quantity in tiers.items():
                data['price_tiers'].append(dict(oil=oil, unit_price=str(price), net_liters=str(quantity)))
            for oil in volumes:
                data['pumps'].append(dict(oil=oil, gross_liters=None, returned_liters=None))
        supplements = sources.supplements(day_id)
        classified = supplements.get('classified_sales') or {}
        if classified.get('confirmed', classified.get('status') == 'confirmed') and classified.get('rows'):
            data['pumps'], data['price_tiers'] = [], []
            data['source'] += '；已保存分类明细（分类单价是否为挂牌价须核对）'
            for i, row in enumerate(classified['rows']):
                identifier='imported-classified-'+str(i);oil=normalize_oil_name(row.get('oil'))
                def text(key):
                    value=number(row.get(key));return str(value) if value is not None else None
                data['pumps'].append(dict(oil=oil,report_row_id=identifier,gross_liters=text('walk_volume'),returned_liters=text('returned')))
                data['price_tiers'].append(dict(oil=oil,report_row_id=identifier,unit_price=text('unit_price'),net_liters=text('net_volume'),
                    report_channels={key:text(old) for key,old in [('cash','cash'),('member','ic_card'),('bank','bank_card'),('third_party','third_party')]}))
        else:
            returns={normalize_oil_name(row.get('oil')):number(row.get('liters')) for row in (supplements.get('return_oil') or {}).get('rows',[])}
            for row in data['pumps']:
                if sum(p['oil']==row['oil'] for p in data['pumps'])==1 and returns.get(row['oil']) is not None:
                    row['returned_liters']=str(returns[row['oil']])
        # Explicit saved corrections take precedence over imported suggestions.
        corrections=[]
        review=supplements.get('payment_review') or {}
        for key,label,field in [('fuel_cash','现金','fuel_sales'),('fuel_fuyou','富友收款','fuel_sales'),('recharge_cash','现金','recharge_principal'),('recharge_fuyou','富友收款','recharge_principal')]:
            if number(review.get(key)) is not None:corrections.append((label,field,number(review[key])))
        for label,value in (supplements.get('non_oil') or {}).get('amounts',{}).items():
            if number(value) is not None:corrections.append((label,'non_oil_sales',number(value)))
        for label,field,value in corrections:
            matches=[c for c in channels if c['active'] and (c['label']==label or label in c['keywords'])]
            if len(matches)==1:
                key=(matches[0]['channel_id'],field);receipts[key]=value;invalid.discard(key)
        for identifier in sorted(receipt_ids | {key[0] for key in receipts}):
            data['settlements'].append(dict(channel_id=identifier, **{field:str(receipts[(identifier,field)]) if (identifier,field) in receipts and (identifier,field) not in invalid else None
                for field in ('fuel_sales','non_oil_sales','recharge_principal','recharge_bonus')}))
    linked={p.get('report_row_id'):p for p in data['pumps'] if p.get('report_row_id')}
    for tier in data['price_tiers']:
        pump=linked.get(tier.get('report_row_id'))
        if pump:
            gross,returned=number(pump.get('gross_liters')),number(pump.get('returned_liters'))
            with localcontext() as context:
                context.prec=50
                tier['net_liters']=str(gross-returned) if gross is not None and returned is not None and gross>=returned else None
    fixed_discount_tiers = {}
    if has_fuel_source:
        from .daily_prices import PREVIOUS_RULE, RULE, allocate_prices
        automatic_reference = not (classified.get('confirmed', classified.get('status') == 'confirmed') and classified.get('rows'))
        prices = supplements.get('daily_prices') or {}
        config = prices if prices.get('rule') in (PREVIOUS_RULE, RULE) else {'oils': []}
        if automatic_reference or config['oils']:
            orders = [record['data'] for record in records if record['order_type'] == 'fuel']
            if allocation is None:
                allocation = allocate_prices(orders, config)
            if automatic_reference:
                data['price_tiers'] = allocation['price_tiers']
            matched = {(group['oil'], group['unit_price']) for group in allocation['allocations'] if group['kind'] == 'fixed'}
            fixed_discount_tiers = {tier['report_tier_id']: (tier['oil'], tier['unit_price'])
                                    for tier in allocation['price_tiers'] if (tier['oil'], tier['unit_price']) in matched}
    with localcontext() as context:
        context.prec = 50
        fuel_paid_amount = money(sum(fuel_paid_values, Decimal(0))) if has_fuel_source and all(v is not None for v in fuel_paid_values) else None
    return data, {'fuel_paid_amount':fuel_paid_amount, 'paid_fuel_order_count':len(fuel_paid_values),
                  'fixed_discount_tiers': fixed_discount_tiers,
                  'non_oil_receivable':str(sum(store_due,Decimal(0))) if store_due and all(v is not None for v in store_due) else None, 'volumes':{oil:str(value) for oil,value in volumes.items() if ('volume',oil) not in invalid},
                  'receivable':str(sum(receivables.values(),Decimal(0))) if receivables and not any(k[0]=='due' for k in invalid) else None}


def preview_financial_view(view):
    """Display draft arithmetic without relaxing server generation readiness."""
    view = deepcopy(view)
    data = view.get('data')
    if data is None: data = view.get('reference_data')
    if not data: return view
    ids = {r['channel_id'] for r in data.get('settlements', [])}
    added = [r for r in (view.get('reference_data') or {}).get('settlements', []) if r['channel_id'] not in ids]
    if added:
        data = {**data, 'settlements': data.get('settlements', []) + added, 'confirmed': False}
    view['data'] = data
    if data.get('confirmed') and view.get('source_binding_status') != 'changed': return view
    calculated = calculate_settlement({**data, 'confirmed':True}, view.get('refunds',[]),
        {c['channel_id']:c for c in view['channels']}, order_count=1)
    actual = view['settlement']
    for key in ('metrics','oil_metrics','tier_receivables','channel_metrics'):
        actual[key] = calculated[key]
    for item in actual['metrics'].values():
        item['status']='reference' if item['value'] is not None else 'missing'
        item['source']='未确认表内资料试算；'+item['source']
    for channel in actual['channel_metrics'].values():
        for item in channel.values():
            item['status']='reference' if item['value'] is not None else 'missing'
    view['preview_reference'] = True
    # Order quantity/receivable are visible references only, never pump facts.
    reference=view.get('order_report_reference') or {}
    for oil, quantity in reference.get('volumes',{}).items():
        item=actual['oil_metrics'].setdefault(oil,{})
        if item.get('net_liters') is None: item.update(net_liters=quantity, volume_source='订单销量参考；泵码净量待核对')
    for key, value, source in (
        ('net_liters', str(sum((Decimal(v['net_liters']) for v in actual['oil_metrics'].values()),Decimal(0))) if actual['oil_metrics'] and all(v.get('net_liters') is not None for v in actual['oil_metrics'].values()) else None,'订单销量参考；非已确认泵码净量'),
        ('fuel_receivable',reference.get('receivable'),'订单应付金额参考；非已确认挂牌价应收')):
        if actual['metrics'][key]['value'] is None and value is not None:
            actual['metrics'][key].update(value=value,missing=False,status='reference',source=source)
    return view
