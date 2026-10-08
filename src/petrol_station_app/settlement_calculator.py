"""Confirmed pump settlement. Decimal strings cross every persistence/API boundary."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

from .financial_rules import TARGET_FINANCIAL_RULE_VERSION


class FinancialValidationError(ValueError):
    pass


def decimal_text(value, field, *, optional=False):
    if optional and value in (None, ''):
        return None
    if not isinstance(value, str) or not value.strip():
        raise FinancialValidationError(f'{field}必须使用十进制文本，缺失不得填0。')
    try:
        number = Decimal(value.strip())
    except InvalidOperation as exc:
        raise FinancialValidationError(f'{field}不是有效十进制数。') from exc
    if not number.is_finite() or number < 0 or number.adjusted() > 12 or number.as_tuple().exponent < -12:
        raise FinancialValidationError(f'{field}必须是非负有限数，最多12位小数。')
    return format(number, 'f')


def money(number):
    return format(number.quantize(Decimal('.01'), rounding=ROUND_HALF_UP), 'f')


def canonical_facts(data):
    if not isinstance(data, dict):
        raise FinancialValidationError('财务事实必须是对象。')
    result = {'confirmed': data.get('confirmed') is True, 'source': str(data.get('source') or '').strip()}
    if not result['source']:
        raise FinancialValidationError('确认财务事实必须填写来源。')
    for group, fields in (
        ('pumps', ('gross_liters', 'returned_liters')),
        ('price_tiers', ('unit_price', 'net_liters')),
        ('settlements', ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus')),
    ):
        rows = data.get(group, [])
        if not isinstance(rows, list) or len(rows) > 1000:
            raise FinancialValidationError(f'{group}必须是明细列表，最多1000行。')
        result[group] = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise FinancialValidationError(f'{group}第{index+1}行格式不正确。')
            identity_field = 'channel_id' if group == 'settlements' else 'oil'
            identity = str(row.get(identity_field) or '').strip()
            if not identity:
                raise FinancialValidationError(f'{group}第{index+1}行缺少{identity_field}。')
            item = {identity_field: identity}
            for field in fields:
                item[field] = decimal_text(row.get(field), f'{group}第{index+1}行{field}', optional=True)
            result[group].append(item)
    result['discount_amount'] = decimal_text(data.get('discount_amount'), '明确优惠金额', optional=True)
    result['recharge_bonus_total'] = decimal_text(data.get('recharge_bonus_total'), '来源充值赠金合计', optional=True)
    result['recharge_bonus_source'] = str(data.get('recharge_bonus_source') or '').strip()
    if result['recharge_bonus_total'] is not None and not result['recharge_bonus_source']:
        raise FinancialValidationError('充值赠金合计必须填写独立来源，不能推定资金渠道。')
    bonuses = [row.get('recharge_bonus') for row in result['settlements']]
    if result['recharge_bonus_total'] is not None and bonuses:
        supplied = sum((Decimal(value) for value in bonuses if value is not None), Decimal(0))
        aggregate = Decimal(result['recharge_bonus_total'])
        if supplied > aggregate or (all(value is not None for value in bonuses) and supplied != aggregate):
            raise FinancialValidationError('充值赠金来源合计与渠道赠金明细不一致；不能重复相加。')
    result['discount_source'] = str(data.get('discount_source') or '').strip()
    if result['discount_amount'] is not None and not result['discount_source']:
        raise FinancialValidationError('优惠金额必须有明确来源；不能将待核对余额归入优惠。')
    items = data.get('discount_items') or []
    if not isinstance(items,list) or len(items)>1000:
        raise FinancialValidationError('优惠项目必须是明细列表，最多1000行。')
    result['discount_items'] = []
    seen, levels = set(), {}
    for row in items:
        if not isinstance(row,dict):
            raise FinancialValidationError('优惠项目格式不正确。')
        key, source = str(row.get('source_key') or '').strip(), str(row.get('source') or '').strip()
        kind = row.get('kind','unclassified')
        coverage = str(row.get('coverage_key') or key).strip()
        level = row.get('level','detail')
        if not key or not source or kind not in ('platform','member','other','unclassified') or level not in ('detail','summary'):
            raise FinancialValidationError('优惠项目需凭证编号、来源和有效分类。')
        if key in seen or (coverage in levels and (level=='summary' or levels[coverage]=='summary')):
            raise FinancialValidationError('重复优惠凭证或重叠汇总与明细不能重复计入。')
        seen.add(key); levels[coverage]=level
        result['discount_items'].append({'source_key':key,'source':source,'kind':kind,'coverage_key':coverage,
            'level':level,'amount':decimal_text(row.get('amount'),'优惠项目金额')})
    if result['discount_items']:
        amount = sum((Decimal(money(Decimal(row['amount']))) for row in result['discount_items']),Decimal(0))
        if result['discount_amount'] is not None and Decimal(result['discount_amount']) != amount:
            raise FinancialValidationError('优惠汇总与明确项目合计不一致，请核对；不能同时叠加汇总和明细。')
        result['discount_amount'] = money(amount)
        result['discount_source'] = '；'.join(sorted({row['source'] for row in result['discount_items']}))
    return result


def calculate_settlement(facts, refunds, channels, *, order_count):
    """Missing inputs propagate as None. Each price tier rounds before summing."""
    with localcontext() as context:
        context.prec = 50
        return _calculate(facts, refunds, channels, order_count)


def _calculate(facts, refunds, channels, order_count):
    missing = []
    warnings = []
    def absent(code, message, **scope):
        missing.append({'code': code, 'message': message, **scope})
    if not order_count:
        absent('orders_missing', '缺少订单资料。')
    confirmed = bool(facts and facts.get('confirmed'))
    if not confirmed:
        absent('financial_facts_unconfirmed', '缺少已确认财务事实。')
    data = facts or {}
    pumps = data.get('pumps') or []
    prices = data.get('price_tiers') or []
    settlements = data.get('settlements') or []
    volume_by_oil = {}
    gross_by_oil = {}
    return_by_oil = {}
    for row in pumps:
        oil = row['oil']
        for field, grouped in (('gross_liters', gross_by_oil), ('returned_liters', return_by_oil)):
            if row.get(field) is None:
                grouped[oil] = None
            elif oil not in grouped or grouped[oil] is not None:
                grouped[oil] = grouped.get(oil, Decimal(0)) + Decimal(row[field])
        if row.get('gross_liters') is None or row.get('returned_liters') is None:
            absent('pump_or_return_missing', '缺少有效确认泵码或回罐量。', oil=oil)
            volume_by_oil[oil] = None
            continue
        net = Decimal(row['gross_liters']) - Decimal(row['returned_liters'])
        if net < 0:
            absent('returned_exceeds_gross', '回罐量超过泵码毛走字。', oil=oil)
            volume_by_oil[oil] = None
        elif oil not in volume_by_oil or volume_by_oil[oil] is not None:
            volume_by_oil[oil] = volume_by_oil.get(oil, Decimal(0)) + net
    if not pumps:
        absent('pumps_missing', '缺少有效确认泵码。')
    price_volumes = {}
    tier_amounts = []
    receivable_by_oil = {}
    invalid_price_oils = set()
    bad_prices = not prices
    if not prices:
        absent('listed_prices_missing', '缺少挂牌价档与净量分配。')
    for index, row in enumerate(prices):
        if row.get('unit_price') is None or row.get('net_liters') is None:
            absent('price_allocation_missing', '缺少挂牌价或价档数量分配。', row=index, oil=row['oil'])
            bad_prices = True
            invalid_price_oils.add(row['oil'])
            tier_amounts.append(None)
            continue
        quantity = Decimal(row['net_liters'])
        price_volumes[row['oil']] = price_volumes.get(row['oil'], Decimal(0)) + quantity
        tier_amounts.append(money(quantity * Decimal(row['unit_price'])))
        receivable_by_oil[row['oil']] = receivable_by_oil.get(row['oil'], Decimal(0)) + Decimal(tier_amounts[-1])
    for oil in sorted(set(price_volumes) | set(volume_by_oil)):
        if volume_by_oil.get(oil) is None or price_volumes.get(oil) != volume_by_oil.get(oil):
            absent('price_volume_mismatch', '价档总量与泵码净量不一致。', oil=oil,
                   pump_net_liters=str(volume_by_oil[oil]) if volume_by_oil.get(oil) is not None else None,
                   allocated_liters=str(price_volumes[oil]) if oil in price_volumes else None)
            bad_prices = True
            invalid_price_oils.add(oil)
    volume = sum(volume_by_oil.values(), Decimal(0)) if pumps and all(v is not None for v in volume_by_oil.values()) else None
    receivable = sum((Decimal(v) for v in tier_amounts), Decimal(0)) if not bad_prices else None
    totals = {key: Decimal(0) for key in ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus', 'member_consumption', 'cash_sales')}
    complete_payments = bool(settlements)
    complete_bonuses = bool(settlements)
    if not settlements:
        absent('received_missing', '缺少已确认实收渠道明细。')
    seen = set()
    for row in settlements:
        channel = channels.get(row['channel_id'])
        if row['channel_id'] in seen:
            absent('duplicate_settlement_channel', '同一渠道明细重复，不能重复汇总。', channel_id=row['channel_id'])
            complete_payments = False
        seen.add(row['channel_id'])
        if not channel or channel['kind'] == 'other':
            absent('channel_unresolved', '未知渠道需核对。', channel_id=row['channel_id'])
            complete_payments = False
        if row.get('recharge_bonus') is None:
            complete_bonuses = False
        else:
            totals['recharge_bonus'] += Decimal(row['recharge_bonus'])
        if any(row.get(field) is None for field in ('fuel_sales', 'non_oil_sales', 'recharge_principal')):
            absent('received_component_missing', '实收必要分项缺失，合计不完整。', channel_id=row['channel_id'])
            complete_payments = False
            continue
        for field in ('fuel_sales', 'non_oil_sales', 'recharge_principal'):
            totals[field] += Decimal(row[field])
        consumed = Decimal(row['fuel_sales']) + Decimal(row['non_oil_sales'])
        if channel and channel['kind'] == 'member':
            totals['member_consumption'] += consumed
            if Decimal(row['recharge_principal']) != 0:
                absent('member_recharge_channel', '充值本金必须记录实际资金渠道。', channel_id=row['channel_id'])
                complete_payments = False
        else:
            totals['cash_sales'] += consumed
    refund_total = Decimal(0)
    bonus_total = Decimal(data['recharge_bonus_total']) if data.get('recharge_bonus_total') is not None else totals['recharge_bonus'] if complete_bonuses else None
    bonus_source = data.get('recharge_bonus_source') or '确认渠道充值赠金明细'
    if bonus_total is None:
        warnings.append({'code':'recharge_bonus_pending', 'message':'充值赠金缺少完整明细或有来源合计，保持待录入，不计资金收入。'})
    complete_refunds = True
    for event in refunds:
        if event.get('status') != 'confirmed' or event.get('amount') is None or not event.get('refunded_at') or not channels.get(event.get('channel_id')) or channels[event['channel_id']]['kind'] != 'receipt':
            absent('refund_unconfirmed', '退款事件缺日期、金额、资金渠道或可靠身份，需人工确认。', event_key=event['event_key'])
            complete_refunds = False
        else:
            refund_total += Decimal(event['amount'])
    if data.get('discount_amount') is None:
        warnings.append({'code': 'discount_pending', 'message': '优惠缺少明确来源，保留待确认。'})
    elif not data.get('discount_items') or any(row['kind']=='unclassified' for row in data['discount_items']):
        warnings.append({'code':'discount_type_pending','message':'有来源优惠金额已单列，优惠类型待确认。'})
    paid = totals['fuel_sales'] if complete_payments else None
    discount = Decimal(data['discount_amount']) if data.get('discount_amount') is not None else None
    difference = receivable - paid - discount if receivable is not None and paid is not None and discount is not None else None
    if difference is not None and difference != 0:
        warnings.append({'code': 'unexplained_balance', 'message': '余额保留待核对差额。', 'amount': money(difference)})
    def cell(value, source, fmt=money):
        return {'value': fmt(value) if confirmed and value is not None else None, 'missing': not confirmed or value is None,
                'status': 'confirmed' if confirmed and value is not None else 'missing', 'source': source}
    channel_metrics = {}
    for identifier in sorted(set(seen) | {event.get('channel_id') for event in refunds if event.get('channel_id')}):
        rows = [row for row in settlements if row['channel_id'] == identifier]
        events = [event for event in refunds if event.get('channel_id') == identifier]
        known = identifier in channels and channels[identifier]['kind'] != 'other'
        event_complete = all(event.get('status') == 'confirmed' and event.get('amount') is not None
                             and event.get('refunded_at') and known and channels[identifier]['kind'] == 'receipt'
                             for event in events)
        values = {field: cell(Decimal(rows[0][field]) if known and len(rows) == 1 and rows[0].get(field) is not None else None,
                              '确认渠道结算明细')
                  for field in ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus')}
        values['sales_settlement'] = cell(
            Decimal(rows[0]['fuel_sales']) + Decimal(rows[0]['non_oil_sales'])
            if known and len(rows) == 1 and all(rows[0].get(field) is not None for field in ('fuel_sales', 'non_oil_sales')) else None,
            '确认渠道油品及非油品原值汇总后四舍五入到分')
        values['actual_refunds'] = cell(sum((Decimal(event['amount']) for event in events), Decimal(0))
                                        if event_complete else None, '当日实际退款流水')
        channel_metrics[identifier] = values
    return {
        'financial_rule_version': TARGET_FINANCIAL_RULE_VERSION,
        'can_generate': not missing, 'missing_items': missing, 'warnings': warnings,
        'metrics': {
            'net_liters': cell(volume, '确认泵码毛走字－确认回罐', lambda v: format(v, 'f')),
            'fuel_receivable': cell(receivable, '逐挂牌价档净量×单价，逐档四舍五入到分后汇总'),
            'fuel_settlement': cell(paid, '确认销售结算（含会员消费）'),
            'non_oil_settlement': cell(totals['non_oil_sales'] if complete_payments else None, '确认非油品销售结算'),
            'sales_settlement': cell(totals['fuel_sales'] + totals['non_oil_sales'] if complete_payments else None, '确认油品及非油品销售结算'),
            'member_consumption': cell(totals['member_consumption'] if complete_payments else None, '会员卡消费'),
            'recharge_principal': cell(totals['recharge_principal'] if complete_payments else None, '充值本金'),
            'recharge_bonus': cell(bonus_total, bonus_source),
            'actual_refunds': cell(refund_total if complete_refunds else None, '当日实际资金退款事件'),
            'net_cash_inflow': cell(totals['cash_sales'] + totals['recharge_principal'] - refund_total if complete_payments and complete_refunds else None, '资金渠道销售＋充值本金－当日实际退款'),
            'discount': cell(discount, data.get('discount_source', '')),
            'gross_difference': cell(receivable-paid if receivable is not None and paid is not None else None,
                                     '优惠前应收－油品销售结算；尚需按明确优惠及待核对原因拆分'),
            'unexplained_difference': cell(difference, '应收－油品结算－明确优惠；待核对'),
        },
        'tier_receivables': tier_amounts if confirmed else [None for _ in tier_amounts],
        'discount_breakdown': [{**row,'amount':money(Decimal(row['amount'])) if confirmed else None}
            for row in data.get('discount_items', [])] or ([{'kind':'unclassified','source':data.get('discount_source',''),
                'amount':money(discount) if confirmed else None}] if discount is not None else []),
        'channel_metrics': channel_metrics,
        'oil_metrics': {oil: {
            'net_liters': format(volume_by_oil[oil], 'f') if confirmed and volume_by_oil.get(oil) is not None else None,
            'gross_liters': format(gross_by_oil[oil], 'f') if confirmed and gross_by_oil.get(oil) is not None else None,
            'returned_liters': format(return_by_oil[oil], 'f') if confirmed and return_by_oil.get(oil) is not None else None,
            'fuel_receivable': money(receivable_by_oil[oil]) if confirmed and oil not in invalid_price_oils and oil in receivable_by_oil else None,
        } for oil in sorted(volume_by_oil)},
    }
