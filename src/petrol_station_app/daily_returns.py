"""Original-price return allocation; physical meters remain independent."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation
import json

from .analytics import normalize_oil_name
from .daily_prices import CHANNELS
from .report_source_repository import ReportSourceRepository
from .order_status import is_effective_fuel_payload

OILS = ('92#', '95#', '0#')


def return_number(value, *, signed=False, optional=False):
    if optional and value in (None, ''):
        return None
    try:
        if isinstance(value, bool):
            raise ValueError()
        n = Decimal(str(value))
        if not n.is_finite() or abs(n) > Decimal('1000000000000') or (not signed and n < 0) or n != n.quantize(Decimal('.000000000001')):
            raise ValueError()
        return n
    except (InvalidOperation, ValueError, TypeError):
        raise ValueError('请输入有效数字，最多12位小数；数量不能为负。') from None


def supplement(repo, day_id, category):
    return ReportSourceRepository(repo.connection).supplement(day_id, category)


def shift_reference(repo, day_id):
    row = ReportSourceRepository(repo.connection).shift(day_id)
    result = {oil: {'prices': set(), 'gross_liters': None} for oil in OILS}
    if row:
        for gun in json.loads(row[0]).get('guns', []):
            oil = normalize_oil_name(gun.get('oil'))
            if oil not in result: continue
            item = result[oil]
            try:
                price = Decimal(str(gun.get('price')))
                if price.is_finite() and price > 0: item['prices'].add(price)
            except InvalidOperation: pass
        for oil_row in json.loads(row[1]).get('oils', []):
            oil = normalize_oil_name(oil_row.get('oil'))
            if oil not in result: continue
            try:
                price = Decimal(str(oil_row.get('machine_price')))
                if price.is_finite() and price > 0: result[oil]['prices'].add(price)
            except InvalidOperation: pass
        for oil in OILS:
            guns = [g for g in json.loads(row[0]).get('guns', []) if normalize_oil_name(g.get('oil')) == oil]
            try:
                volumes = [Decimal(str(g['end_volume'])) - Decimal(str(g['start_volume'])) for g in guns]
                if volumes and all(v.is_finite() and v >= 0 for v in volumes): result[oil]['gross_liters'] = str(sum(volumes))
            except (KeyError, InvalidOperation, TypeError): pass
    for item in result.values():
        item['prices'] = [format(p, '.2f') for p in sorted(item['prices'])]
        item['listed_price'] = item['prices'][0] if len(item['prices']) == 1 else None
    return result


def canonical_returns(value, required):
    if not isinstance(value, dict) or not isinstance(value.get('rows'), list):
        raise ValueError('请按油品填写并确认回罐升数。')
    rows, seen = [], set()
    for row in value['rows']:
        if not isinstance(row, dict): raise ValueError('回罐记录格式不正确。')
        oil = normalize_oil_name(row.get('oil'))
        if oil not in OILS or oil in seen: raise ValueError('回罐油品无效或重复。')
        seen.add(oil)
        try:
            liters = Decimal(str(row.get('liters')))
            if not liters.is_finite() or liters < 0 or liters > Decimal('1000000000') or liters != liters.quantize(Decimal('.001')): raise InvalidOperation
        except (InvalidOperation, ValueError):
            raise ValueError(f'{oil}回罐升数须为非负数，最多三位小数；无回罐请明确填写0。') from None
        rows.append({'oil': oil, 'liters': str(liters)})
    if set(required) != seen: raise ValueError('请逐一确认当天各油品回罐；油品或价格变化后请重新读取。')
    return {'rows': rows, 'rule': 'returns-at-original-price-v1'}


def apply_returns(tiers, config, value, *, preserve_order=False):
    """Idempotent: assign totals, never add to previously assigned returns."""
    result = deepcopy(tiers)
    prices = {r['oil']: r.get('listed_price') for r in config['oils']}
    for row in result:
        row['report_returned_liters'] = '0' if row['oil'] in {r['oil'] for r in value['rows']} else None
    for returned in value['rows']:
        oil, liters = returned['oil'], Decimal(returned['liters'])
        if not liters: continue
        original = prices.get(oil)
        if not original: raise ValueError(f'{oil}有回罐，请先在回罐核对中确认原价。')
        matches = [r for r in result if r['oil'] == oil and r.get('unit_price') is not None and Decimal(r['unit_price']) == Decimal(original)]
        if len(matches) > 1: raise ValueError(f'{oil}存在多个原价行，请先合并重复价档后再确认回罐。')
        if matches:
            target = matches[0]
        else:
            target = dict(oil=oil, unit_price=original, net_liters='0',
                report_channels={c: '0' for c in CHANNELS},
                report_tier_id='daily-price-' + oil.replace('#', '') + '-' + original)
            result.append(target)
        target['report_returned_liters'] = str(liters)
    return result if preserve_order else sorted(result, key=lambda r: (OILS.index(r['oil']) if r['oil'] in OILS else 9, Decimal(r.get('unit_price') or '0')))


def original_price_config(repo, day_id, overrides=None, *, config=None):
    """Original return price is independent of discount-group preparation."""
    config = deepcopy(config if config is not None else supplement(repo, day_id, 'daily_prices') or {'oils': []})
    prices = {r['oil']: r for r in config['oils']}
    manual = overrides if overrides is not None else (supplement(repo, day_id, 'daily_returns') or {}).get('original_prices', {})
    for oil, item in shift_reference(repo, day_id).items():
        if oil not in prices and oil not in manual and not item['listed_price']:
            continue
        row = prices.setdefault(oil, dict(oil=oil, prices=[], listed_price=None))
        row['listed_price'] = manual.get(oil) or row.get('listed_price') or item['listed_price']
    return {'oils': list(prices.values())}


def return_review_basis(rows, config, source_bindings):
    prices = {row['oil']: row.get('listed_price') for row in config['oils']}
    return {
        'order_and_shift': {key: value for key, value in source_bindings.items() if key != 'daily_prices_sha256'},
        'original_prices': {row['oil']: format(Decimal(prices[row['oil']]), '.2f')
                            for row in rows if Decimal(row['liters']) > 0 and prices.get(row['oil'])},
    }


def return_view(repo, day_id):
    config = original_price_config(repo, day_id)
    saved = supplement(repo, day_id, 'daily_returns')
    reference = shift_reference(repo, day_id)
    facts = repo.facts(day_id)['data'] or {}
    orders = repo.fuel_orders(day_id)
    oils = {r['oil'] for r in config['oils'] if r.get('listed_price')}
    oils |= {normalize_oil_name(o.get('油号')) for o in orders if is_effective_fuel_payload(o)}
    oils |= {oil for oil, item in reference.items() if item['gross_liters'] is not None and Decimal(item['gross_liters']) > 0}
    oils |= {r['oil'] for r in (saved or {}).get('rows', [])}
    listed = {r['oil']: r.get('listed_price') for r in config['oils']}
    prior = {r['oil']: r['liters'] for r in (saved or {}).get('rows', [])}
    rows = []
    for oil in OILS:
        if oil not in oils: continue
        quantities = [o.get('油量(升)') for o in orders if is_effective_fuel_payload(o) and normalize_oil_name(o.get('油号')) == oil]
        try:
            volumes = [Decimal(str(q)) for q in quantities]
            net = sum(volumes, Decimal(0)) if all(v.is_finite() and v > 0 for v in volumes) else None
        except InvalidOperation: net = None
        # Existing entries are suggestions until explicitly confirmed here.
        candidates = [r.get('report_returned_liters') for r in facts.get('price_tiers', []) if r['oil'] == oil]
        if not candidates or any(v is None for v in candidates):
            from .report_pump_scope import active_pumps
            candidates = [r.get('returned_liters') for r in active_pumps(facts) if r['oil'] == oil]
        suggested = (facts.get('return_review_suggestions') or {}).get(oil)
        if suggested is None:
            suggested = str(sum(Decimal(v) for v in candidates)) if candidates and all(v is not None for v in candidates) else None
        gross = reference[oil]['gross_liters']
        rows.append(dict(oil=oil, listed_price=listed.get(oil), gross_liters=gross, order_liters=str(net) if net is not None else None,
            difference=str(Decimal(gross)-net) if gross is not None and net is not None else None,
            liters=prior.get(oil, suggested), source='已保存回罐' if oil in prior else '已有人工记录合计，请核对是否完整' if suggested is not None else '原表未提供，待填写'))
    current = False
    if saved and set(prior) == oils:
        bindings = repo.source_bindings(day_id)
        if 'review_basis' in saved:
            current = saved['review_basis'] == return_review_basis(saved['rows'], config, bindings)
        else:
            current = saved.get('source_bindings') == bindings
    return dict(rows=rows, confirmed=current, has_saved=bool(saved))
