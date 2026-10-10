"""In-table refund drafts reuse event identities, validation and transactions."""
from copy import deepcopy
import json
from .settlement_calculator import FinancialValidationError


def prepare_rows(service, repo, station, day, drafts):
    if not isinstance(drafts, list) or len(drafts) > 1000:
        raise FinancialValidationError('退款明细最多1000行。')
    result = []
    seen = set()
    for row in drafts:
        if not isinstance(row, dict):
            raise FinancialValidationError('退款明细格式不正确。')
        key = row.get('event_key') or None
        if key and key in seen:
            raise FinancialValidationError('同一退款不能重复录入。')
        seen.add(key)
        before = repo.refund(station, key) if key else None
        if key and (not before or before['business_date'] != day):
            raise FinancialValidationError('退款不属于当前站点或业务日。')
        service._revision(before or {'revision':0}, row.get('revision', 0))
        value = deepcopy(row)
        order_no = str(row.get('original_order_no') or '').strip()
        original = repo.order(station, before['original_order_record_id']) if before and before['original_order_record_id'] else None
        if original and str(json.loads(original['payload_json']).get('订单号') or '') == order_no:
            if original['order_type'] != 'recharge':
                raise FinancialValidationError('充值卡退款必须关联原充值订单。')
            value['original_order_record_id'] = original['id']
        elif order_no:
            matches = list(repo.connection.execute('''SELECT r.id FROM order_records r JOIN business_days d ON d.id=r.business_day_id
                WHERE d.station_name=? AND r.order_type='recharge' AND json_extract(r.payload_json,'$.订单号')=?''', (station, order_no)))
            if len(matches) != 1:
                raise FinancialValidationError('原充值订单号未找到或有重复，请核对退款明细中的原订单号。')
            value['original_order_record_id'] = matches[0]['id']
        else:
            value['original_order_record_id'] = None
        value['source'] = str(value.get('source') or '').strip() or '报表退款补录'
        value['original_fact_source'] = str(value.get('original_fact_source') or '').strip() or (value['source'] if order_no else '')
        value['manually_confirmed'] = value.get('manually_confirmed') in (True, 'true')
        clean = service.prepare_refund(station, day, value)
        channel = next((c for c in repo.channels(station) if c['channel_id'] == clean['channel_id']), None)
        if clean['channel_id'] and (not channel or channel['kind'] != 'receipt'):
            raise FinancialValidationError('退款明细请选择实际资金渠道。')
        result.append(dict(value=value, clean=clean, before=before, event_key=key, revision=row.get('revision',0)))
    return result


def preview_rows(existing, prepared):
    rows = {r['event_key']: deepcopy(r) for r in existing}
    for i, item in enumerate(prepared):
        row = {**item['clean'], 'event_key':item['event_key'] or f'draft-{i}',
               'revision':item['revision'], 'original_order_type':'recharge' if item['clean']['original_order_record_id'] else None,
               'original_order_no':item['value'].get('original_order_no','')}
        rows[row['event_key']] = row
    return list(rows.values())
