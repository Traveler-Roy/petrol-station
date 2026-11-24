"""Recover the value before a saved report edit for printable preview markers.

The audit trail is the durable record.  An automatic price/return regeneration
becomes the new system baseline only for fields that it actually changes.
"""
from __future__ import annotations

import json
from decimal import Decimal, InvalidOperation

from .database import begin_read, connect
from .financial_fact_repository import FinancialFactRepository


AUTOMATIC_REASONS = (
    '按今日优惠价重新生成订单价档',
    '按油品核对回罐',
)


def _equal(left, right):
    if left in (None, '') and right in (None, ''):
        return True
    try:
        return Decimal(str(left)) == Decimal(str(right))
    except (InvalidOperation, ValueError, TypeError):
        return str(left) == str(right)


def _identity(data, target):
    group = target['group']
    if group in ('report', 'discount'):
        return None
    rows = (data or {}).get(group) or []
    index = target.get('index')
    row = rows[index] if isinstance(index, int) and 0 <= index < len(rows) else None
    if group == 'settlements':
        return ('channel_id', target.get('channel_id') or (row or {}).get('channel_id'))
    if row:
        for key in ('report_row_id', 'report_tier_id', 'event_key'):
            if row.get(key):
                return (key, row[key])
    return ('index', index)


def _value(data, group, field, identity):
    if not isinstance(data, dict):
        return None
    if group in ('report', 'discount'):
        row = data
    else:
        rows = data.get(group) or []
        if identity and identity[0] == 'index':
            index = identity[1]
            row = rows[index] if isinstance(index, int) and 0 <= index < len(rows) else None
        else:
            row = next((item for item in rows if item.get(identity[0]) == identity[1]), None) if identity else None
    if not row:
        return None
    if field.startswith('report_channels.'):
        return (row.get('report_channels') or {}).get(field.split('.', 1)[1])
    return row.get(field)


def _legacy_origin(field, shift_input):
    if field.startswith('signature.'):
        return (shift_input.get('system_signatures') or {}).get(field.split('.', 1)[1])
    if field == 'shift_cash':
        return None  # Cash is never inferred from the imported sales total.
    parts = field.split('.')
    if len(parts) != 3:
        return None
    group, index, name = parts
    if group == 'gun':
        row = next((item for item in shift_input.get('system_gun_rows') or [] if str(item.get('gun_no')) == index), {})
    elif group == 'tank' and index.isdigit():
        rows = shift_input.get('system_tank_rows') or []
        current=shift_input.get('tank_rows') or []
        tank=current[int(index)].get('tank_no') if int(index)<len(current) else None
        matches=[item for item in rows if tank is not None and str(item.get('tank_no'))==str(tank)]
        row=matches[0] if len(matches)==1 else rows[int(index)] if tank is None and int(index)<len(rows) else {}
    else:
        return None
    return row.get(name)


def annotate_saved_edit_origins(sheets, station, business_date, shift_input, *, revisions=None):
    """Add an origin to editable cells; never mutate report values or Excel."""
    data = (shift_input.get('confirmed_financial') or {}).get('data') or {}
    locations = {}
    for report_sheets in sheets.values():
        for sheet in report_sheets:
            for row in sheet['rows']+[{'cells':[{'descriptor':d} for d in sheet.get('calculation_inputs',{}).values()]}]:
                for cell in row['cells']:
                    descriptor = cell.get('descriptor') or {}
                    target = descriptor.get('fact_target')
                    if not target:
                        continue
                    if target['group'] == 'legacy':
                        descriptor['edit_origin'] = _legacy_origin(target['field'], shift_input)
                        continue
                    group, field = target['group'], target['field']
                    identity = _identity(data, target)
                    key = (group, field, identity)
                    locations.setdefault(key, []).append(descriptor)
    if not locations:
        shift_input['system_report_facts']=shift_input.get('saved_report_facts',data)
        return sheets
    if revisions is None:
        with connect() as connection:
            begin_read(connection)
            revisions = FinancialFactRepository(connection).financial_history(station, business_date)
    origins = {}
    from .report_origin_document import recover_system_document
    if 'system_report_facts' not in shift_input:
        shift_input['system_report_facts']=recover_system_document(shift_input.get('saved_report_facts',data),revisions)
    for revision in revisions:
        payload = json.loads(revision['payload_json'])
        before, after = payload.get('before'), payload.get('after')
        automatic = payload.get('system_update') is True if 'system_update' in payload else str(revision['reason'] or '').startswith(AUTOMATIC_REASONS)
        if not isinstance(before, dict):
            before = payload.get('system_initial') if not automatic else None
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue  # Older first saves have no recoverable source baseline.
        if 'sales_price_rows' not in before and 'sales_price_rows' in after and payload.get('sales_initial') is not None:
            before = {**before, 'sales_price_rows': payload['sales_initial']}
        for key in locations:
            group, field, identity = key
            old = _value(before, group, field, identity)
            if group in ('report','discount') and field not in before and field in shift_input.get('system_report_defaults', {}):
                old = shift_input['system_report_defaults'][field]
            new = _value(after, group, field, identity)
            if _equal(old, new):
                continue
            if automatic:
                origins.pop(key, None)
            else:
                origins.setdefault(key, old)
    for key, descriptors in locations.items():
        if key in origins or 'saved_report_facts' in shift_input:
            group, field, identity = key
            origin = origins[key] if key in origins else _value(shift_input['saved_report_facts'], group, field, identity)
            if key not in origins and group in ('report','discount') and field not in shift_input['saved_report_facts'] and field in shift_input.get('system_report_defaults', {}):
                origin = shift_input['system_report_defaults'][field]
            for descriptor in descriptors:
                descriptor['edit_origin'] = origin
    return sheets
