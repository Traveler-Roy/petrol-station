"""Daily customer-entered anchors and deterministic order price allocation."""
from bisect import bisect_right
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import json

from .analytics import normalize_oil_name
from .order_status import is_effective_fuel_payload

RULE = 'daily-fixed-prices-interval-mean-v1'
CHANNELS = ('cash', 'member', 'bank', 'third_party')


def canonical_prices(data):
    if not isinstance(data, dict) or not isinstance(data.get('oils'), list):
        raise ValueError('请按油品填写今日优惠价。')
    oils, seen = [], set()
    for row in data['oils']:
        if not isinstance(row, dict):
            raise ValueError('油品价格格式不正确。')
        oil = normalize_oil_name(row.get('oil'))
        if oil not in ('92#', '95#', '0#') or oil in seen:
            raise ValueError('油品必须为92#、95#或0#，且不能重复。')
        seen.add(oil)
        prices = row.get('prices', [])
        if not isinstance(prices, list) or len(prices) > 100:
            raise ValueError('每个油品最多填写100个优惠价。')

        def price(value):
            try:
                number = Decimal(str(value))
                if not number.is_finite() or not 0 < number < 1000 or number != number.quantize(Decimal('.01')):
                    raise InvalidOperation
                return format(number, '.2f')
            except (InvalidOperation, ValueError):
                raise ValueError('价格须大于0、小于1000，最多两位小数。') from None

        prices = [price(value) for value in prices]
        if len(set(prices)) != len(prices):
            raise ValueError(f'{oil}优惠价重复，请删除重复项。')
        listed = row.get('listed_price')
        listed = price(listed) if listed not in (None, '') else None
        if not prices and listed is None:
            raise ValueError(f'{oil}请至少填写一个优惠价或国标价。')
        oils.append(dict(oil=oil, prices=sorted(prices, key=Decimal), listed_price=listed))
    return {'oils': sorted(oils, key=lambda row: row['oil']), 'rule': RULE}


def price_signature(data):
    return hashlib.sha256(json.dumps(canonical_prices(data), sort_keys=True, ensure_ascii=False).encode()).hexdigest()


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
    return None


def allocate_prices(orders, config):
    """Inclusive exact 2-cent matching; unmatched means are unweighted per order.

    Never round a ratio before matching. Never join distinct oils, payment
    categories or anchor intervals when calculating a mean.
    """
    config = canonical_prices(config)
    anchors = {row['oil']: sorted({Decimal(p) for p in row['prices']} |
                ({Decimal(row['listed_price'])} if row['listed_price'] else set())) for row in config['oils']}
    groups, issues, allocations = {}, [], []
    with localcontext() as context:
        context.prec = 50
        for index, order in enumerate(orders):
            if not is_effective_fuel_payload(order):
                continue
            oil = normalize_oil_name(order.get('油号'))
            identity = str(order.get('订单号') or index + 1)
            def issue(message):
                issues.append({'order_no': identity, 'oil': oil, 'message': message})
            try:
                liters = Decimal(str(order.get('油量(升)')))
                paid = Decimal(str(order.get('实付金额')))
                if not liters.is_finite() or not paid.is_finite() or liters <= 0 or paid < 0:
                    raise InvalidOperation
            except (InvalidOperation, ValueError):
                issue('已支付订单升数须大于0，实付金额须为非负数，请核对原始订单。')
                continue
            if not anchors.get(oil):
                issue('尚未填写该油品今日价格。')
                continue
            category = payment_category(order.get('支付方式'))
            if category is None:
                issue('支付方式无法归入现金、IC卡、银行卡或第三方，请核对原始订单。')
                continue
            actual = paid / liters
            # Cross multiplication makes exact boundaries independent of division precision.
            distances = [(abs(paid - p * liters), p) for p in anchors[oil]]
            nearest = min(d for d, p in distances)
            matches = [p for d, p in distances if d == nearest and d <= Decimal('.02') * liters]
            if len(matches) > 1:
                issue('实际单价与两个固定价距离相同，请核对今日价格；未自动选择。')
                continue
            key = (oil, category, 'fixed', matches[0]) if matches else (
                oil, category, 'interval', bisect_right(anchors[oil], actual))
            groups.setdefault(key, []).append((identity, liters, paid, actual))
        rows = {}
        for (oil, category, kind, value), group in groups.items():
            price = value if kind == 'fixed' else (sum(r[3] for r in group) / len(group)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
            key = (oil, price)
            row = rows.setdefault(key, dict(oil=oil, unit_price=format(price, '.2f'),
                net_liters=Decimal(0), report_channels={c: Decimal(0) for c in CHANNELS}))
            volume = sum(r[1] for r in group)
            row['net_liters'] += volume
            row['report_channels'][category] += volume
            allocations.append(dict(oil=oil, channel=category, kind=kind, interval=value if kind=='interval' else None,
                unit_price=format(price, '.2f'), liters=str(volume), paid_amount=str(sum(r[2] for r in group)),
                order_count=len(group), order_nos=[r[0] for r in group]))
        result = []
        for key in sorted(rows, key=lambda key: ({'92#':0, '95#':1, '0#':2}.get(key[0], 3), key[1])):
            row = rows[key]
            result.append({**row, 'net_liters': str(row['net_liters']),
                'report_tier_id': 'daily-price-' + key[0].replace('#', '') + '-' + row['unit_price'],
                'report_returned_liters': None,
                'report_channels': {c: str(v) for c, v in row['report_channels'].items()}})
    return {'price_tiers': result, 'issues': issues, 'allocations': allocations,
            'rule': RULE, 'signature': price_signature(config)}
