"""Report-owned edits over shared daily facts; references never imply ownership."""
from copy import deepcopy
import json

SALES_FIELDS = {'sales_price_rows', 'traffic_92', 'traffic_95', 'traffic_0',
                'cumulative_before_92', 'cumulative_before_95', 'cumulative_before_0', 'sales_reference', 'sales_workbench_origin', 'sales_follow_handover'}
PAYMENT_FIELDS = {'settlements', 'payment_note', 'payment_fuel_note', 'payment_recharge_note',
                  'payment_non_oil_note', 'payment_recharge_receivable', 'payment_non_oil_receivable',
                  'recharge_bonus_total', 'payment_recharge_refund', 'return_oil_amount', 'discount_amount', 'discount_source',
                  'discount_evidence', '_refunds'}
HANDOVER_FIELDS = {'pumps', 'price_tiers', 'handover_workbench_origin'}
REPORT_FIELDS = {'sales': SALES_FIELDS, 'payment': PAYMENT_FIELDS, 'handover': HANDOVER_FIELDS}


def follows_handover(data, legacy=None):
    return data.get('sales_follow_handover') is True or ('sales_price_rows' not in data and not legacy)


def system_sales_seed(payload):
    """Older return reviews stored the untouched order projection as sales rows."""
    initial = payload.get('system_initial') or {}
    rows = (payload.get('after') or {}).get('sales_price_rows')
    return bool(rows and payload.get('system_update') is True and payload.get('before') is None
                and rows == payload.get('sales_initial')
                and rows == initial.get('sales_price_rows')
                and rows == sales_rows({'price_tiers': initial.get('price_tiers') or []}))


def report_sales_basis(repo, station, day, facts):
    data = facts['data'] or {}
    rows = data.get('sales_price_rows')
    if not rows or any(key in data for key in ('sales_follow_handover', 'sales_reference', 'sales_workbench_origin')):
        return facts
    from .daily_returns import supplement
    if (supplement(repo, repo.day(station, day), 'price_detail') or {}).get('rows'):
        return facts
    revisions = repo.financial_history(station, day)
    if not revisions or revisions[-1]['revision'] != facts['revision']:
        return facts
    first = json.loads(revisions[0]['payload_json'])
    if not system_sales_seed(first) or first['sales_initial'] != rows:
        return facts
    for previous, current in zip(revisions, revisions[1:]):
        change = json.loads(current['payload_json'])
        if (current['revision'] != previous['revision'] + 1
                or change.get('report_scope') not in ('handover', 'payment')
                or (change.get('after') or {}).get('sales_price_rows') != rows):
            return facts
    inherited = dict(data, sales_follow_handover=True)
    del inherited['sales_price_rows']
    return {**facts, 'data': inherited}


def sales_rows(data, legacy=None):
    """Return owned rows or a detached reference, preserving explicit empty lists."""
    if data.get('sales_follow_handover') is True:
        legacy = None
    elif 'sales_price_rows' in data:
        return deepcopy(data['sales_price_rows'])
    result = []
    sources = legacy if legacy else data.get('price_tiers', [])
    for index, row in enumerate(sources):
        item = {'oil': row['oil'], 'unit_price': row.get('unit_price'),
                'net_liters': row.get('today_volume') if legacy else row.get('net_liters'),
                'report_tier_id': row.get('report_tier_id') or row.get('report_row_id') or f'sales-row-{index}'}
        for old, new in (('previous_volume' if legacy else 'report_previous_volume', 'report_previous_volume'),):
            if old in row:
                item[new] = row[old]
        for field in ('report_order_allocations','report_order_binding','report_order_source_detached','report_merge_sources','report_merge_adjustment'):
            if field in row and not legacy:
                item[field] = deepcopy(row[field])
        result.append(item)
    for row in result:
        for field in ('unit_price', 'net_liters', 'report_previous_volume'):
            if row.get(field) is not None:
                row[field] = str(row[field])
    return result


def customer_sales_volumes(data):
    """Explicitly adopted sales rows govern this report, never meter facts."""
    from .confirmed_report_models import total
    rows = sales_rows(data)
    return {oil: total(r.get('net_liters') for r in rows if r['oil'] == oil)
            for oil in dict.fromkeys(r['oil'] for r in rows)}


def canonical_sales_rows(rows):
    from .settlement_calculator import decimal_text, FinancialValidationError
    if not isinstance(rows, list) or len(rows) > 1000:
        raise FinancialValidationError('销售快报明细最多1000行。')
    result, identifiers = [], set()
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or row.get('oil') not in ('92#', '95#', '0#'):
            raise FinancialValidationError('销售快报油品须为92#、95#或0#。')
        identity = str(row.get('report_tier_id') or f'sales-row-{index}')
        if len(identity) > 80 or identity in identifiers:
            raise FinancialValidationError('销售快报行标识重复或过长，请重新读取。')
        identifiers.add(identity)
        item = dict(oil=row['oil'], report_tier_id=identity)
        for field in ('unit_price', 'net_liters', 'report_previous_volume'):
            if field != 'report_previous_volume' or field in row:
                item[field] = decimal_text(row.get(field), '销售快报'+field, optional=True)
        from .report_merge_sources import canonical_merge_sources
        item.update(canonical_merge_sources(row))
        result.append(item)
    return result


def merge_report_facts(before, incoming, scope, *, reset_missing_fields=False):
    from .settlement_calculator import FinancialValidationError
    if scope not in REPORT_FIELDS:
        raise FinancialValidationError('报表保存范围无效，请重新打开报表。')
    result = deepcopy(before or {'source': incoming.get('source') or '报表手工补录', 'confirmed': False,
                                 'pumps': [], 'price_tiers': [], 'settlements': []})
    for key in REPORT_FIELDS[scope]:
        if key in incoming:
            result[key] = deepcopy(incoming[key])
        elif reset_missing_fields:
            result.pop(key, None)
    # The report sends its complete snapshot. Undoing the first manual refund
    # entry restores absence (automatic reference), distinct from an explicit
    # blank or zero. Do not resurrect the saved override after that undo.
    if scope == 'payment' and 'payment_recharge_refund' not in incoming:
        result.pop('payment_recharge_refund', None)
    if scope == 'sales':
        # A report scope is its complete editor snapshot. Undoing an adopted
        # reference must restore absent counters/anchors as well as the rows.
        for key in SALES_FIELDS - {'sales_price_rows'}:
            if key not in incoming:
                result.pop(key, None)
    if scope == 'handover' and 'handover_workbench_origin' not in incoming:
        result.pop('handover_workbench_origin', None)
    if scope == 'sales' and incoming.get('sales_follow_handover') is True:
        result.pop('sales_price_rows', None)
        result.pop('sales_reference', None)
        result.pop('sales_workbench_origin', None)
    return result


def canonical_report_facts(data, scope):
    """Validate owned fields and retain other reports' stored values verbatim."""
    from .settlement_calculator import canonical_facts
    from .report_pump_scope import with_pump_roles
    if scope is None:
        return with_pump_roles(canonical_facts(data))
    fields = REPORT_FIELDS[scope]
    subset = {key: value for key, value in data.items() if key in fields or key in ('source', 'confirmed')}
    clean = canonical_facts(subset)
    if scope == 'handover':
        clean = with_pump_roles(clean)
    result = {key: value for key, value in data.items() if key not in fields}
    result.update({key: value for key, value in clean.items() if key in fields})
    return result
