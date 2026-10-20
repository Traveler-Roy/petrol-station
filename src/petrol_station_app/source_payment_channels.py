"""Discover explicit receipt names in the day's sources without writing on reads."""
import hashlib
import json

from .order_status import is_effective_fuel_payload, has_original_payment, REFUND_STATUSES
from .sales_channel_bindings import match_channel


def effective_order(kind, order):
    status = str(order.get('订单状态') or '')
    if kind == 'fuel':
        return is_effective_fuel_payload(order)
    if kind == 'store' and (not status or status in ('已取货', '已完成') and has_original_payment(order)):
        return True
    return status == '已支付' or status in REFUND_STATUSES and has_original_payment(order)


def source_channels(repo, day_id, configured):
    channels = list(configured)
    names = set()
    for row in repo.connection.execute(
            'SELECT order_type,payload_json FROM order_records WHERE business_day_id=?', (day_id,)):
        order = json.loads(row['payload_json'])
        if effective_order(row['order_type'], order):
            names.add(str(order.get('支付方式') or '').strip())
    for row in repo.connection.execute(
            'SELECT finance_payload_json FROM shift_report_imports WHERE business_day_id=?', (day_id,)):
        names.update(str(item.get('支付类型') or '').strip()
                     for item in json.loads(row[0]).get('rows', []))
    for name in sorted(names):
        # Totals and unidentified sources are not new receipt channels. Disabled
        # or ambiguous existing mappings must not be silently resurrected.
        if not name or name in ('合计', '总计', '小计', '其他', '其它', '其他／待核对', '未知', '未知渠道', '未填写', '-', '--'):
            continue
        if any(c['label'] == name or not c['channel_id'].startswith('source-') and any(k in name for k in c['keywords']) for c in configured):
            continue
        identifier = 'source-' + hashlib.sha256(name.encode('utf-8')).hexdigest()[:20]
        channels.append(dict(channel_id=identifier, label=name, kind='member' if '会员卡' in name else 'receipt',
                             active=True, display_order=900, keywords=[name], revision=0))
    return channels


def named_channel(name, channels):
    exact = [c for c in channels if c['active'] and c['label'] == name]
    if len(exact) == 1:
        return exact[0]['channel_id']
    if exact:
        return 'other'
    return match_channel({'data': {'支付方式': name}}, channels, 0)['channel_id']
