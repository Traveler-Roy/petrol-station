"""Customer-entered prices and order grouping for the handover report."""
from collections import Counter
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import json

from .analytics import normalize_oil_name
from .order_status import is_effective_fuel_payload

RULE = 'daily-channel-remainder-v4'
PREVIOUS_RULE = 'daily-oil-fixed-prices-v3'
CHANNEL_PRICE_RULE = 'daily-channel-fixed-prices-v2'
LEGACY_RULE = 'daily-fixed-prices-interval-mean-v1'
CHANNELS = ('cash', 'member', 'bank', 'third_party')
OILS = ('92#', '95#', '0#')
TOLERANCE = Decimal('.01')


def price_text(value):
    try:
        number = Decimal(str(value))
        if not number.is_finite() or not 0 < number < 1000 or number != number.quantize(TOLERANCE):
            raise InvalidOperation
        return format(number, '.2f')
    except (InvalidOperation, ValueError):
        raise ValueError('价格须大于0、小于1000，最多两位小数。') from None


def canonical_price_list(values):
    if not isinstance(values, list) or len(values) > 400:
        raise ValueError('每个油品最多填写400个固定优惠价。')
    prices = [price_text(value) for value in values]
    if len(set(prices)) != len(prices):
        raise ValueError('同一油品的固定优惠价不能重复。')
    return sorted(prices, key=Decimal)


def canonical_prices(data):
    if not isinstance(data, dict) or not isinstance(data.get('oils'), list):
        raise ValueError('请按油品填写今日固定优惠价。')
    oils, seen = [], set()
    for row in data['oils']:
        if not isinstance(row, dict):
            raise ValueError('油品价格格式不正确。')
        oil = normalize_oil_name(row.get('oil'))
        if oil not in OILS or oil in seen:
            raise ValueError('油品必须为92#、95#或0#，且不能重复。')
        seen.add(oil)
        if 'channel_prices' in row:
            raise ValueError('请重新打开固定优惠价页面，按油品填写后提交。')
        prices = canonical_price_list(row.get('prices', []))
        listed = row.get('listed_price')
        listed = price_text(listed) if listed not in (None, '') else None
        settings = dict(oil=oil, prices=prices, listed_price=listed)
        split = row.get('split_price')
        if split not in (None, ''):
            if not prices:
                raise ValueError(f'{oil} 请先填写固定优惠价，或清空余单分界价。')
            settings['split_price'] = price_text(split)
        if prices or listed is not None:
            oils.append(settings)
    average = data.get('average', 'weighted')
    if average not in ('weighted', 'simple'):
        raise ValueError('请选择有效的余单均价算法。')
    return {'oils': sorted(oils, key=lambda row: row['oil']), 'rule': RULE, 'average': average}


def prices_for_editor(data):
    if not data or data.get('rule') != CHANNEL_PRICE_RULE:
        return data
    return canonical_prices({'oils': [
        {'oil': row['oil'], 'listed_price': row.get('listed_price'),
         'prices': list({price for values in row['channel_prices'].values() for price in values})}
        for row in data['oils']
    ]})


def price_signature(data):
    if data.get('rule') in (LEGACY_RULE, CHANNEL_PRICE_RULE, PREVIOUS_RULE):
        # Old canonical supplements already contain the legacy hash input.
        # Keep their saved facts and return confirmations on the same revision.
        value = data
    else:
        value = canonical_prices(data)
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def payment_category(method):
    text = str(method or '').strip()
    if '现金' in text:
        return 'cash'
    if '储值' in text or '加油卡' in text or 'IC卡' in text.upper():
        return 'member'
    if '微信' in text or '支付宝' in text:
        return 'bank'
    if any(word in text for word in ('滴滴', '团油', '抖音', '交行', '北国')):
        return 'third_party'
    if '银行卡' in text or '银联' in text:
        return 'bank'
    return None


def order_decimal(value):
    try:
        number = Decimal(str(value))
        return number if number.is_finite() and number >= 0 else None
    except InvalidOperation:
        return None


def allocate_prices(orders, config, *, include_sources=True):
    """Assign fixed orders first, then price each remaining channel group."""
    from .report_order_sources import order_source_id, source_binding

    saved_config = config
    legacy = isinstance(config, dict) and config.get('rule') == PREVIOUS_RULE
    config = canonical_prices(config)
    splits = {row['oil']: Decimal(row['split_price']) for row in config['oils'] if row.get('split_price')}
    anchors = {row['oil']: tuple(map(Decimal, row['prices'])) for row in config['oils']}
    rows, groups, issues, source_ids = {}, {}, [], Counter()
    ambiguous_tiers = set()
    entries, averages = [], {}
    with localcontext() as context:
        context.prec = 50
        for index, order in enumerate(orders):
            if not is_effective_fuel_payload(order):
                continue
            oil = normalize_oil_name(order.get('油号'))
            channel = payment_category(order.get('支付方式'))
            liters = order_decimal(order.get('油量(升)'))
            paid = order_decimal(order.get('实付金额'))
            order_no = str(order.get('订单号') or index + 1)
            price, kind, pool = None, 'pending', None
            if liters and paid is not None:
                actual = paid / liters
                fixed = anchors.get(oil, ())
                base = order_decimal(order.get('本次优惠价(元/升)'))
                coupon = order_decimal(order.get('优惠券优惠'))
                reference = actual if legacy else base if coupon == 0 else None
                candidates = sorted((abs(reference - value), value) for value in fixed
                                    if reference is not None and abs(reference - value) <= TOLERANCE)
                tied = len(candidates) > 1 and candidates[0][0] == candidates[1][0]
                if candidates and not tied:
                    price, kind = candidates[0][1], 'fixed'
                elif fixed and not legacy and channel:
                    boundary = splits.get(oil)
                    band = None if boundary is None or base is None else base >= boundary
                    pool = (oil, channel, band)
                    totals = averages.setdefault(pool, [Decimal(0), Decimal(0)])
                    if config['average'] == 'simple':
                        totals[0] += actual
                        totals[1] += 1
                    else:
                        totals[0] += paid
                        totals[1] += liters
                    kind = 'average'
                else:
                    price, kind = actual.quantize(TOLERANCE, rounding=ROUND_HALF_UP), 'actual'
                if tied or (fixed and not legacy and (coupon is None or base is None)):
                    issues.append(dict(order_no=order_no, oil=oil,
                        message='固定优惠价等距或匹配字段缺失，按余单处理，请核对。'))
            else:
                issues.append(dict(order_no=order_no, oil=oil, message='升数或实付金额缺失或无效，单价留空待核对。'))
            if channel is None:
                issues.append(dict(order_no=order_no, oil=oil, message='支付渠道待核对，该笔升数仍计入价档。'))
            entries.append((order, oil, channel, liters, paid, order_no, price, kind, pool))
        mean_prices = {pool: (total / divisor).quantize(TOLERANCE, rounding=ROUND_HALF_UP)
                       for pool, (total, divisor) in averages.items()}
        for order, oil, channel, liters, paid, order_no, price, kind, pool in entries:
            if pool is not None:
                price = mean_prices[pool]
            key = (oil, price)
            price_label = format(price, '.2f') if price is not None else None
            row = rows.setdefault(key, dict(oil=oil, unit_price=price_label, net_liters=Decimal(0),
                report_channels=dict.fromkeys(CHANNELS, Decimal(0)), report_returned_liters=None))
            if row['net_liters'] is not None:
                row['net_liters'] = row['net_liters'] + liters if liters is not None else None
            if channel and row['report_channels'][channel] is not None:
                total = row['report_channels'][channel]
                row['report_channels'][channel] = total + liters if liters is not None else None
            if liters and paid is not None:
                identity = order_source_id(order)
                if identity in source_ids:
                    ambiguous_tiers.add(key)
                    issues.append(dict(order_no=order_no, oil=oil, message='订单内容重复，此价档无法按来源订单分配。'))
                source_ids[identity] += 1
                if include_sources:
                    row.setdefault('report_order_allocations', []).append(dict(id=identity, liters=str(liters)))
            group = groups.setdefault((oil, channel, kind, price), dict(oil=oil, channel=channel,
                kind=kind, unit_price=price_label, liters=Decimal(0), paid_amount=Decimal(0), order_count=0, missing_liters=0, missing_paid=0))
            group['liters'] += liters or 0
            group['paid_amount'] += paid or 0
            group['order_count'] += 1
            group['missing_liters'] += liters is None
            group['missing_paid'] += paid is None

    binding = source_binding(source_ids.elements()) if include_sources else None
    result = []
    for (oil, price), row in sorted(rows.items(), key=lambda item: (
            OILS.index(item[0][0]) if item[0][0] in OILS else len(OILS), item[0][1] is None,
            item[0][1] if item[0][1] is not None else 0)):
        row['report_tier_id'] = f"daily-price-{oil.replace('#', '')}-{row['unit_price'] or 'pending'}"
        row['net_liters'] = str(row['net_liters']) if row['net_liters'] is not None else None
        row['report_channels'] = {c: str(v) if v is not None else None for c, v in row['report_channels'].items()}
        if binding and (oil, price) not in ambiguous_tiers and 0 < len(row.get('report_order_allocations', [])) <= 10000:
            row['report_order_binding'] = binding
        else:
            row.pop('report_order_allocations', None)
            row['report_order_source_detached'] = True
        result.append(row)
    allocations = [{**group, 'known_liters': str(group['liters']),
                    'liters': None if group['missing_liters'] else str(group['liters']),
                    'paid_amount': None if group['missing_paid'] else str(group['paid_amount'])}
                   for group in groups.values()]
    return {'price_tiers': result, 'issues': issues, 'allocations': allocations,
            'rule': PREVIOUS_RULE if legacy else RULE,
            'signature': price_signature(saved_config if legacy else config)}
