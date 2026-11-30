"""Minimal immutable order evidence for report-local allocations; no customer PII."""
import hashlib
import json
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
from .analytics import normalize_oil_name
from .order_status import is_effective_fuel_payload
from .daily_prices import payment_category


def order_source_id(order):
    # Includes original identity/content without exposing phone/card/name.
    return hashlib.sha256(json.dumps(order, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def source_binding(identifiers):
    return hashlib.sha256('|'.join(sorted(identifiers)).encode()).hexdigest()


def report_order_sources(orders):
    rows = []
    with localcontext() as ctx:
        ctx.prec = 50
        for order in orders:
            if not is_effective_fuel_payload(order):
                continue
            try:
                liters, paid = Decimal(str(order.get('油量(升)'))), Decimal(str(order.get('实付金额')))
                if not liters.is_finite() or not paid.is_finite() or liters <= 0 or paid < 0:
                    continue
            except InvalidOperation:
                continue
            identity = order_source_id(order)
            discounts = {}
            for key in ('优惠券优惠', '抖音券优惠', '满减优惠', '充值消费立减', '会员等级优惠', '线下优惠'):
                try:
                    value = Decimal(str(order.get(key) or 0))
                    if value.is_finite() and value > 0:
                        discounts[key] = str(value)
                except InvalidOperation:
                    pass
            rows.append(dict(id=identity, oil=normalize_oil_name(order.get('油号')), liters=str(liters), paid=str(paid),
                unit_price=str((paid/liters).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)),
                payment_method=str(order.get('支付方式') or ''), channel=payment_category(order.get('支付方式')),
                time=str(order.get('支付时间') or ''), discounts=discounts))
    # Duplicate identities cannot be allocated safely.
    if len({r['id'] for r in rows}) != len(rows):
        from .settlement_calculator import FinancialValidationError
        raise FinancialValidationError('原始订单存在重复标识，请先核对导入来源。')
    binding = source_binding(r['id'] for r in rows)
    return dict(rows=rows, binding=binding)


def canonical_order_allocations(row):
    from .settlement_calculator import FinancialValidationError, decimal_text
    import re
    result = {}
    if row.get('report_order_source_detached') is True and 'report_order_allocations' not in row:
        result['report_order_source_detached'] = True
    if 'report_order_allocations' in row:
        entries = row['report_order_allocations']
        if not isinstance(entries, list) or not 1 <= len(entries) <= 10000:
            raise FinancialValidationError('订单来源分配须为1至10000条。')
        seen, clean = set(), []
        for entry in entries:
            if not isinstance(entry, dict) or not re.fullmatch('[a-f0-9]{64}', str(entry.get('id', ''))) or entry['id'] in seen:
                raise FinancialValidationError('订单来源标识无效或重复。')
            seen.add(entry['id'])
            clean.append(dict(id=entry['id'], liters=decimal_text(entry.get('liters'), '订单采用升数')))
        binding = row.get('report_order_binding', '')
        if not re.fullmatch('[a-f0-9]{64}', str(binding)):
            raise FinancialValidationError('订单来源版本无效。')
        result.update(report_order_allocations=clean, report_order_binding=binding)
    if 'report_merge_adjustment' in row:
        edit = row['report_merge_adjustment']
        if not isinstance(edit, dict) or len(str(edit.get('note', ''))) > 500:
            raise FinancialValidationError('人工调整说明格式无效。')
        result['report_merge_adjustment'] = dict(taken=decimal_text(edit.get('taken'), '移入升数'),
            adopted=decimal_text(edit.get('adopted'), '采用升数'), note=str(edit.get('note', '')))
    return result


def _row_identity(row):
    return row.get('report_tier_id') or row.get('report_row_id')


def detach_relabelled_sources(data, before):
    # Older editors send provenance unchanged when changing oil. New allocations
    # (including those restored by undo) still pass through normal validation.
    for group, rows in data.items():
        old = {_row_identity(r): r for r in before.get(group, []) if _row_identity(r)}
        for row in rows:
            prior = old.get(_row_identity(row))
            if not prior or row['oil'] == prior['oil']:
                continue
            allocations = row.get('report_order_allocations')
            copied_orders = (allocations and allocations == prior.get('report_order_allocations')
                             and row.get('report_order_binding') == prior.get('report_order_binding'))
            implicit_source = (not allocations and not prior.get('report_order_source_detached')
                               and row.get('report_merge_sources') == prior.get('report_merge_sources'))
            if copied_orders or implicit_source:
                for field in ('report_order_allocations', 'report_order_binding', 'report_merge_sources'):
                    row.pop(field, None)
                row['report_order_source_detached'] = True


def validate_changed_allocations(data, before, sources):
    from .settlement_calculator import FinancialValidationError
    # Order allocations document the source. The independently editable report
    # quantity may differ from their sum after manual reconciliation.
    valid = {r['id']: r for r in sources['rows']}
    for group in ('sales_price_rows', 'price_tiers'):
        old = {_row_identity(r): r for r in (before or {}).get(group, []) if _row_identity(r)}
        for row in data.get(group, []):
            allocations = row.get('report_order_allocations')
            if allocations is None:
                continue
            prior = old.get(_row_identity(row), {})
            same_binding = (allocations == prior.get('report_order_allocations')
                            and row.get('report_order_binding') == prior.get('report_order_binding'))
            if same_binding and prior.get('oil') == row.get('oil'):
                continue
            if row.get('report_order_binding') != sources['binding'] or any(e['id'] not in valid for e in allocations):
                raise FinancialValidationError('订单来源已变化或不属于当前站点业务日，请重新打开来源窗口核对；草稿保留。')
            if any(valid[e['id']]['oil'] != row.get('oil') for e in allocations):
                raise FinancialValidationError('订单来源油品与当前价档不一致，请重新核对。')
