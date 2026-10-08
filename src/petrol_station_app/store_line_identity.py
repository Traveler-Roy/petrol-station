"""Preserve source store item rows while retaining their original order number."""
from __future__ import annotations

from hashlib import sha256
import json


def identity_text(value):
    if value is None:
        return ''
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def explicit_store_line_identity(payload):
    return next(((field, identity_text(payload.get(field)))
        for field in ('商品行号', '订单明细号', '明细编号')
        if identity_text(payload.get(field))), None)


def order_record_key(order_type, payload):
    """Fuel/recharge remain one record per order; store records identify items.

    Mutable quantities, prices, amounts and statuses never define identity. If
    two lines lack distinct source item identities, conflict review is required
    rather than inventing row offsets which change when exports are reordered.
    """
    if order_type != 'store':
        return str(payload.get('订单号', '')).strip()
    order = identity_text(payload.get('订单号'))
    if not order:
        return order
    explicit = explicit_store_line_identity(payload)
    if explicit:
        item = ['line', *explicit]
    elif identity_text(payload.get('商品条码')):
        item = ['barcode', identity_text(payload['商品条码']), identity_text(payload.get('商品规格'))]
    else:
        item = ['name', identity_text(payload.get('商品名称')), identity_text(payload.get('商品规格'))]
    signature = json.dumps([order, item], ensure_ascii=False, separators=(',', ':'))
    return 'store-line-' + sha256(signature.encode('utf-8')).hexdigest()


def distinct_order_count(frame):
    """Count source orders, preserving compatibility with anonymous test rows."""
    if '订单号' not in frame:
        return len(frame)
    identifiers = [identity_text(value) for value in frame['订单号']]
    return len({value for value in identifiers if value}) + identifiers.count('')


def source_order_identity(row):
    """Public order grouping is independent of the internal store item key."""
    number = identity_text(row['payload'].get('订单号'))
    return (row['business_date'], row['order_type'],
            ('source',number) if number else ('record',row['id']))
