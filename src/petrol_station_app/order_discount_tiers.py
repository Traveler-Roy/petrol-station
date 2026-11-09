"""Read-only tiers from per-order paid amount / liters, rounded HALF_UP to cents."""
from decimal import Decimal, InvalidOperation, localcontext, ROUND_HALF_UP
from .analytics import normalize_oil_name
from .order_status import is_effective_fuel_payload
from .daily_prices import payment_category, CHANNELS


def order_discount_tiers(orders):
    groups = {}
    def number(value):
        try:
            result = Decimal(str(value))
            return result if result.is_finite() and result >= 0 else None
        except (InvalidOperation, ValueError):
            return None
    with localcontext() as ctx:
        ctx.prec = 50
        for order in orders:
            if not is_effective_fuel_payload(order):
                continue
            oil = normalize_oil_name(order.get('油号'))
            liters = number(order.get('油量(升)'))
            paid = number(order.get('实付金额'))
            price = (paid / liters).quantize(Decimal('.01'), rounding=ROUND_HALF_UP) if paid is not None and liters is not None and liters > 0 else None
            key = (oil, price)
            row = groups.setdefault(key, dict(oil=oil, unit_price=str(price) if price is not None else None,
                net_liters=Decimal(0), report_channels={c:Decimal(0) for c in CHANNELS}))
            row['net_liters'] = row['net_liters'] + liters if row['net_liters'] is not None and liters is not None else None
            channel = payment_category(order.get('支付方式'))
            if channel in row['report_channels']:
                row['report_channels'][channel] = row['report_channels'][channel] + liters if row['report_channels'][channel] is not None and liters is not None else None
        result = []
        for i, (_, row) in enumerate(sorted(groups.items(), key=lambda item: (('92#','95#','0#').index(item[0][0]) if item[0][0] in ('92#','95#','0#') else 9, item[0][1] if item[0][1] is not None else Decimal(-1)))):
            row['net_liters'] = str(row['net_liters']) if row['net_liters'] is not None else None
            row['report_channels'] = {k:str(v) if v is not None else None for k,v in row['report_channels'].items()}
            row['report_tier_id'] = f'order-transaction-{i}'
            result.append(row)
        return result
