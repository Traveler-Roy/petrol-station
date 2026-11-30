"""Customer-entered prices and order grouping for the handover report."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import json

from .analytics import normalize_oil_name
from .order_status import is_effective_fuel_payload

RULE = 'daily-oil-fixed-prices-v3'
CHANNEL_PRICE_RULE = 'daily-channel-fixed-prices-v2'
LEGACY_RULE = 'daily-fixed-prices-interval-mean-v1'
CHANNELS = ('cash', 'member', 'bank', 'third_party')
OILS = ('92#', '95#', '0#')
TOLERANCE = Decimal('.01')
PRICE_PRECISION = Decimal('.000000000001')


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
        if prices or listed is not None:
            oils.append(dict(oil=oil, prices=prices, listed_price=listed))
    return {'oils': sorted(oils, key=lambda row: row['oil']), 'rule': RULE}


def prices_for_editor(data):
    if not data or data.get('rule') != CHANNEL_PRICE_RULE:
        return data
    return canonical_prices({'oils': [
        {'oil': row['oil'], 'listed_price': row.get('listed_price'),
         'prices': list({price for values in row['channel_prices'].values() for price in values})}
        for row in data['oils']
    ]})


def price_signature(data):
    if data.get('rule') in (LEGACY_RULE, CHANNEL_PRICE_RULE):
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
    """Match within each oil using unrounded amounts and volumes."""
    from .report_order_sources import order_source_id, source_binding

    config = canonical_prices(config)
    anchors = {row['oil']: tuple(map(Decimal, row['prices'])) for row in config['oils']}
    rows, groups, issues, source_ids = {}, {}, [], set()
    repeated_sources = False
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
            price, kind = None, 'pending'
            if liters and paid is not None:
                oil_anchors = anchors.get(oil, ())
                distances = sorted((abs(paid - anchor * liters), anchor) for anchor in oil_anchors)
                nearest = distances[0] if distances else None
                matched = nearest is not None and nearest[0] <= TOLERANCE * liters
                tied = matched and len(distances) > 1 and nearest[0] == distances[1][0]
                if matched and not tied:
                    price, kind = nearest[1], 'fixed'
                else:
                    # With no anchors for the oil, the report groups by displayed cents.
                    # Keep distinct unmatched prices when the user has configured anchors.
                    precision = PRICE_PRECISION if oil_anchors else TOLERANCE
                    price = (paid / liters).quantize(precision, rounding=ROUND_HALF_UP).normalize()
                    kind = 'actual'
                if tied:
                    issues.append(dict(order_no=order_no, oil=oil,
                        message='与多个固定优惠价等距，暂按成交单价单列，请核对。'))
            else:
                issues.append(dict(order_no=order_no, oil=oil, message='升数或实付金额缺失或无效，单价留空待核对。'))
            if channel is None:
                issues.append(dict(order_no=order_no, oil=oil, message='支付渠道待核对，该笔升数仍计入价档。'))
            key = (oil, price)
            price_label = format(price, 'f') if price is not None else None
            if price is not None and price == price.quantize(TOLERANCE):
                price_label = format(price, '.2f')
            row = rows.setdefault(key, dict(oil=oil, unit_price=price_label, net_liters=Decimal(0),
                report_channels=dict.fromkeys(CHANNELS, Decimal(0)), report_returned_liters=None))
            if row['net_liters'] is not None:
                row['net_liters'] = row['net_liters'] + liters if liters is not None else None
            if channel and row['report_channels'][channel] is not None:
                total = row['report_channels'][channel]
                row['report_channels'][channel] = total + liters if liters is not None else None
            if liters and paid is not None and include_sources:
                identity = order_source_id(order)
                repeated_sources |= identity in source_ids
                source_ids.add(identity)
                row.setdefault('report_order_allocations', []).append(dict(id=identity, liters=str(liters)))
            group = groups.setdefault((oil, channel, kind, price), dict(oil=oil, channel=channel,
                kind=kind, unit_price=price_label, liters=Decimal(0), paid_amount=Decimal(0), order_count=0))
            group['liters'] += liters or 0
            group['paid_amount'] += paid or 0
            group['order_count'] += 1

    binding = source_binding(source_ids) if source_ids and not repeated_sources else None
    result = []
    for (oil, price), row in sorted(rows.items(), key=lambda item: (
            OILS.index(item[0][0]) if item[0][0] in OILS else len(OILS), item[0][1] is None,
            item[0][1] if item[0][1] is not None else 0)):
        row['report_tier_id'] = f"daily-price-{oil.replace('#', '')}-{row['unit_price'] or 'pending'}"
        row['net_liters'] = str(row['net_liters']) if row['net_liters'] is not None else None
        row['report_channels'] = {c: str(v) if v is not None else None for c, v in row['report_channels'].items()}
        if binding and 0 < len(row.get('report_order_allocations', [])) <= 10000:
            row['report_order_binding'] = binding
        else:
            row.pop('report_order_allocations', None)
            row['report_order_source_detached'] = True
        result.append(row)
    allocations = [{**group, 'liters': str(group['liters']), 'paid_amount': str(group['paid_amount'])}
                   for group in groups.values()]
    return {'price_tiers': result, 'issues': issues, 'allocations': allocations,
            'rule': RULE, 'signature': price_signature(config)}
