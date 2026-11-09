"""Order-backed sales preparation. Never reads customer finished workbooks."""
from copy import deepcopy
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext
import hashlib
import json

from .analytics import normalize_oil_name
from .daily_prices import CHANNELS, allocate_prices
from .order_status import is_effective_fuel_payload

CATEGORY = 'sales_workbench'
OILS = ('92#', '95#', '0#')


def number(value, *, signed=False, optional=False):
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


def text(n):
    return format(n, 'f') if n is not None else None


def price(n):
    return format(n.quantize(Decimal('.01'), rounding=ROUND_HALF_UP), '.2f') if n is not None else None


def source_orders(repo, day_id):
    from .daily_prices import payment_category
    rows, ignored = [], 0
    filenames = {r['id']: r['filename'] for r in repo.connection.execute('SELECT DISTINCT b.id,b.filename FROM order_import_batches b JOIN order_records r ON r.import_batch_id=b.id WHERE r.business_day_id=?',(day_id,))}
    for record in repo.connection.execute('SELECT id,import_batch_id,payload_json FROM order_records WHERE business_day_id=? AND order_type=\'fuel\' ORDER BY id', (day_id,)):
        raw = json.loads(record['payload_json'])
        if not is_effective_fuel_payload(raw):
            ignored += 1
            continue
        identity = hashlib.sha256(f"{record['import_batch_id']}:{record['id']}:{record['payload_json']}".encode()).hexdigest()
        def read(key):
            try:
                return number(raw.get(key), optional=True)
            except ValueError:
                return None
        liters, paid = read('油量(升)'), read('实付金额')
        with localcontext() as ctx:
            ctx.prec = 50
            actual = paid / liters if paid is not None and liters and liters > 0 else None
        rows.append(dict(id=identity, record_id=record['id'], batch_id=record['import_batch_id'],
            filename=filenames.get(record['import_batch_id'], ''), order_no=str(raw.get('订单号') or ''), time=str(raw.get('支付时间') or ''),
            oil=normalize_oil_name(raw.get('油号')), method=str(raw.get('支付方式') or ''),
            channel=payment_category(raw.get('支付方式')), liters=text(liters), paid=text(paid),
            discount_price=text(read('本次优惠价(元/升)')), actual_price=text(actual), raw=raw))
    return rows, ignored


def empty_document(bindings):
    return dict(source_bindings=bindings, groups=[], excluded={}, rule='sales-workbench-v1')


def calculate(document, orders, *, complete=False, handover=False):
    """Validate memberships before deriving any totals. No client totals trusted."""
    if not isinstance(document, dict) or not isinstance(document.get('groups'), list) or len(document['groups']) > 1000:
        raise ValueError('整理文档格式错误或超过1000个分组。')
    index = {o['id']: o for o in orders}
    excluded = document.get('excluded', {})
    if not isinstance(excluded, dict) or any(k not in index or not isinstance(v, str) or not v.strip() or len(v) > 500 for k,v in excluded.items()):
        raise ValueError('排除的订单已变化，或未填写排除原因。')
    seen, group_ids, rows, clean = set(excluded), set(), [], []
    with localcontext() as context:
        context.prec = 50
        for group in document['groups']:
            if not isinstance(group, dict):
                raise ValueError('分组格式错误。')
            gid, oil = str(group.get('id', '')), group.get('oil')
            if not gid or len(gid)>60 or gid in group_ids or oil not in OILS:
                raise ValueError('分组标识重复或油品无效。')
            group_ids.add(gid)
            ids = group.get('order_ids', [])
            if not isinstance(ids, list) or any(not isinstance(k,str) for k in ids) or len(ids)!=len(set(ids)):
                raise ValueError('分组含重复订单。')
            if any(k not in index or k in seen for k in ids):
                raise ValueError('订单已变化、重复归档，或同时被排除。')
            seen.update(ids)
            selected = [index[k] for k in ids]
            if any(o['oil']!=oil for o in selected):
                raise ValueError('不同油品不能合并。')
            if any(o['liters'] is None or Decimal(o['liters'])<=0 for o in selected):
                raise ValueError('分组有无效升数，请核对来源或明确排除。')
            unit = number(group.get('unit_price'), optional=True)
            if unit is not None and (unit >= 1000 or unit != unit.quantize(Decimal('.01'))):
                raise ValueError('价位须小于1000，最多两位小数。')
            if complete and unit is None:
                raise ValueError('请为每个档填写采用价位。')
            adjustment = number(group.get('adjustment', '0'), signed=True)
            note = str(group.get('note') or '').strip()
            if len(note)>500 or ((adjustment or not selected) and not note):
                raise ValueError('人工调整或补录请填写简短依据，最多500字。')
            volume = sum((Decimal(o['liters']) for o in selected), Decimal(0))
            final = volume + adjustment
            if final < 0:
                raise ValueError('调整后升数不能小于0。')
            if not selected and not adjustment:
                raise ValueError('空分组请删除；人工补录须填写升数。')
            paid = sum((Decimal(o['paid']) for o in selected), Decimal(0)) if selected and all(o['paid'] is not None for o in selected) else None
            actual = [Decimal(o['actual_price']) for o in selected if o['actual_price'] is not None]
            channels = {c:sum((Decimal(o['liters']) for o in selected if o['channel']==c), Decimal(0)) for c in CHANNELS}
            override = group.get('channels')
            if override is not None:
                if not isinstance(override, dict) or set(override)!=set(CHANNELS):
                    raise ValueError('请完整填写四个渠道升数。')
                channels = {c:number(override[c]) for c in CHANNELS}
                if sum(channels.values()) != final:
                    raise ValueError('渠道分量合计须等于最终升数。')
            if handover and sum(channels.values()) != final:
                raise ValueError('调整量或未知渠道尚未分配，请填写四个渠道升数再写入交接班。')
            item=dict(id=gid,oil=oil,unit_price=text(unit),order_ids=ids,adjustment=text(adjustment),note=note)
            if override is not None:item['channels']={c:text(v) for c,v in channels.items()}
            clean.append(item)
            rows.append(dict(**item,count=len(selected),order_liters=text(volume),net_liters=text(final),paid=text(paid),
                arithmetic_price=price(sum(actual)/len(actual)) if len(actual)==len(selected) and actual else None,
                weighted_price=price(paid/volume) if paid is not None and volume else None,
                report_channels={c:text(v) for c,v in channels.items()}))
        unassigned = [o['id'] for o in orders if o['id'] not in seen]
        if complete and (unassigned or not rows):
            raise ValueError('请处理所有未分组订单，并至少保留一个有效档。')
        def total(records):
            return text(sum((Decimal(o['liters']) for o in records),Decimal(0))) if all(o['liters'] is not None for o in records) else None
        summary=dict(order_count=len(orders),order_liters=total(orders),unassigned_count=len(unassigned),
            unassigned_liters=total([index[k] for k in unassigned]),excluded_count=len(excluded),
            excluded_liters=total([index[k] for k in excluded]),
            grouped_liters=text(sum((Decimal(r['order_liters']) for r in rows),Decimal(0))),
            adjustment_liters=text(sum((Decimal(r['adjustment']) for r in rows),Decimal(0))),
            final_liters=text(sum((Decimal(r['net_liters']) for r in rows),Decimal(0))))
    return dict(document=dict(source_bindings=document.get('source_bindings'),groups=clean,excluded=excluded,rule='sales-workbench-v1'),rows=rows,summary=summary,unassigned=unassigned)


def trial_document(orders, bindings, config):
    # Replace order numbers only inside the trial copy: allocator identities must
    # remain unique even when source files contain duplicate business numbers.
    result = allocate_prices([{**o['raw'],'订单号':o['id']} for o in orders], config)
    if result['issues']:
        raise ValueError(f"{len(result['issues'])}笔订单无法试分组："+result['issues'][0]['message'])
    groups={}
    for a in result['allocations']:
        key=(a['oil'],a['unit_price'])
        groups.setdefault(key,[]).extend(a['order_nos'])
    doc=empty_document(bindings)
    doc['groups']=[dict(id=f'trial-{i}',oil=oil,unit_price=p,order_ids=ids,adjustment='0',note='优惠价试分组') for i,((oil,p),ids) in enumerate(groups.items())]
    return calculate(doc,orders)
