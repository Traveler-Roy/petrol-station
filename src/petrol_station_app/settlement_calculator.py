"""Confirmed pump settlement. Decimal strings cross every persistence/API boundary."""
from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_UP, localcontext

from .financial_rules import TARGET_FINANCIAL_RULE_VERSION
from .discount_evidence import DISCOUNT_KINDS, reconcile_discounts


class FinancialValidationError(ValueError):
    pass


MAX_REPORT_DETAIL_ROWS = 1000


def price_tier_limit_error(count):
    if count > MAX_REPORT_DETAIL_ROWS:
        return f'本次生成 {count} 个价档，超过 {MAX_REPORT_DETAIL_ROWS} 行上限。请检查或补充固定优惠价后重新试算。'
    return None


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
        if group == 'price_tiers' and isinstance(rows, list) and (error := price_tier_limit_error(len(rows))):
            raise FinancialValidationError(error)
        if not isinstance(rows, list) or len(rows) > MAX_REPORT_DETAIL_ROWS:
            raise FinancialValidationError(f'{group}必须是明细列表，最多{MAX_REPORT_DETAIL_ROWS}行。')
        result[group] = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise FinancialValidationError(f'{group}第{index+1}行格式不正确。')
            identity_field = 'channel_id' if group == 'settlements' else 'oil'
            identity = str(row.get(identity_field) or '').strip()
            if not identity:
                raise FinancialValidationError(f'{group}第{index+1}行缺少{identity_field}。')
            item = {identity_field: identity}
            if group != 'settlements' and row.get('report_row_id'):
                identifier = str(row['report_row_id'])
                if len(identifier) > 80:
                    raise FinancialValidationError('交接班行标识过长。')
                item['report_row_id'] = identifier
            if group=='pumps' and 'report_reference_only' in row:
                if type(row['report_reference_only']) is not bool:
                    raise FinancialValidationError('泵码参考用途须为布尔值。')
                if row['report_reference_only']:item['report_reference_only']=True
            for field in fields:
                item[field] = decimal_text(row.get(field), f'{group}第{index+1}行{field}', optional=True)
            alignment = 'report_aligned_net_liters' if group == 'price_tiers' else 'report_aligned_gross_liters' if group == 'pumps' else None
            if alignment and alignment in row:
                item[alignment] = decimal_text(row[alignment], '价档对齐记录', optional=True)
            if group == 'price_tiers' and isinstance(row.get('report_channels'), dict):
                item['report_channels'] = {key: decimal_text(row['report_channels'].get(key), '交接班分类升数', optional=True) for key in ('cash','member','bank','third_party')}
            if group == 'price_tiers' and 'report_channel_prices' in row:
                prices = row['report_channel_prices']
                if not isinstance(prices, dict) or prices.keys() - {'cash', 'member', 'bank', 'third_party'}:
                    raise FinancialValidationError('价档渠道单价格式不正确。')
                overrides = {}
                for channel, raw in prices.items():
                    price = decimal_text(raw, '价档渠道单价', optional=True)
                    if price is not None:
                        overrides[channel] = price
                if overrides:
                    item['report_channel_prices'] = overrides
            if group == 'price_tiers' and 'report_previous_volume' in row:
                item['report_previous_volume'] = decimal_text(row.get('report_previous_volume'), '快报前日销量', optional=True)
            if group == 'price_tiers' and 'report_returned_liters' in row:
                item['report_returned_liters'] = decimal_text(row.get('report_returned_liters'), '价档回罐升数', optional=True)
            if group == 'price_tiers' and row.get('report_tier_id'):
                item['report_tier_id'] = str(row['report_tier_id'])[:80]
            if group == 'price_tiers':
                from .report_merge_sources import canonical_merge_sources
                item.update(canonical_merge_sources(row))
            result[group].append(item)
    from .report_row_links import normalize_links
    normalize_links(result, FinancialValidationError)
    if data.get('sales_follow_handover') is True:
        result['sales_follow_handover'] = True
    elif 'sales_price_rows' in data:
        from .report_fact_scope import canonical_sales_rows
        result['sales_price_rows'] = canonical_sales_rows(data['sales_price_rows'])
    for key in ('sales_workbench_origin', 'handover_workbench_origin'):
        if key in data and not (key == 'sales_workbench_origin' and result.get('sales_follow_handover')):
            import re
            from .file_utils import strict_business_date
            origin = data[key]
            if not isinstance(origin, dict) or not re.fullmatch(r'[0-9a-f]{64}', str(origin.get('source_hash', ''))) or type(origin.get('revision')) is not int or origin['revision'] < 1:
                raise FinancialValidationError('销售整理来源标识无效。')
            station = str(origin.get('station_name', ''))
            if not station or len(station)>255:
                raise FinancialValidationError('销售整理站点无效。')
            result[key] = dict(source_hash=origin['source_hash'], revision=origin['revision'],
                               business_date=strict_business_date(origin.get('business_date')), station_name=station)
    if 'sales_reference' in data and not result.get('sales_follow_handover'):
        ref = data['sales_reference']
        if not isinstance(ref, dict) or ref.get('kind') != 'customer_quick' or not isinstance(ref.get('filename'), str) or len(ref['filename']) > 255:
            raise FinancialValidationError('客户快报来源格式不正确。')
        from .file_utils import strict_business_date
        import re
        if not re.fullmatch(r'[0-9a-f]{64}', str(ref.get('sha256', ''))):
            raise FinancialValidationError('客户快报来源摘要不正确。')
        result['sales_reference'] = dict(kind='customer_quick', filename=ref['filename'],
            sha256=ref['sha256'], business_date=strict_business_date(ref.get('business_date')))
    for group, marker, field in (('price_tiers','report_aligned_net_liters','net_liters'),('pumps','report_aligned_gross_liters','gross_liters')):
        for row in result[group]:
            if row.get(marker) is None or row.get(field) is None or Decimal(row[marker]) != Decimal(row[field]):
                row.pop(marker, None)
    for field in ('payment_note','payment_fuel_note','payment_recharge_note','payment_non_oil_note'):
        if field in data:
            result[field]=str(data[field] or '').strip()
            if len(result[field])>4000:raise FinancialValidationError('收款表备注最多4000字。')
    if 'return_oil_amount' in data:
        result['return_oil_amount']=decimal_text(data.get('return_oil_amount'),'凭证回罐金额',optional=True)
    for return_field in ('return_oil_totals', 'return_review_suggestions'):
        if return_field not in data: continue
        values = data[return_field]
        if not isinstance(values, dict) or any(o not in ('92#', '95#', '0#') for o in values):
            raise FinancialValidationError('按油品回罐记录格式不正确。')
        result[return_field] = {o: decimal_text(v, '已确认回罐升数', optional=False) for o,v in values.items()}
    result['discount_amount'] = decimal_text(data.get('discount_amount'), '明确优惠金额', optional=True)
    if 'recharge_bonus_total' in data:
        result['recharge_bonus_total'] = decimal_text(data.get('recharge_bonus_total'), '当日充值返利', optional=True)
    if 'payment_recharge_refund' in data:
        result['payment_recharge_refund'] = decimal_text(data.get('payment_recharge_refund'), '本表已扣退卡金额', optional=True)
    for field in ('traffic_92', 'traffic_95', 'traffic_0'):
        if field in data:
            result[field] = decimal_text(data.get(field), '快报车流量', optional=True)
            if result[field] is not None and Decimal(result[field]) != Decimal(result[field]).to_integral_value():
                raise FinancialValidationError('快报车流量必须是非负整数。')
    for field in ('cumulative_before_92','cumulative_before_95','cumulative_before_0','payment_recharge_receivable','payment_non_oil_receivable'):
        if field in data:
            result[field]=decimal_text(data.get(field), '报表基础金额或截至前日累计吨数', optional=True)
    result['discount_source'] = str(data.get('discount_source') or '').strip()
    if result['confirmed'] and result['discount_amount'] is not None and not result['discount_source']:
        raise FinancialValidationError('优惠金额必须有明确来源；不能将待核对余额归入优惠。')
    if 'discount_evidence' in data:
        rows = data['discount_evidence']
        if not isinstance(rows, list) or len(rows) > 1000:
            raise FinancialValidationError('优惠凭证必须是列表，最多1000行。')
        result['discount_evidence'] = []
        for index, row in enumerate(rows):
            if not isinstance(row, dict) or row.get('scope') not in ('summary', 'detail'):
                raise FinancialValidationError('优惠凭证范围必须明确为汇总或明细。')
            if row.get('kind') not in (None, '', *DISCOUNT_KINDS):
                raise FinancialValidationError('请选择明确优惠分类，无法分类时保留待确认。')
            clean = {key: str(row.get(key) or '').strip() for key in ('source', 'evidence_key', 'group_key', 'kind')}
            if any(len(value) > 500 for value in clean.values()):
                raise FinancialValidationError('优惠凭证身份或来源不得超过500字。')
            clean.update(scope=row['scope'], amount=decimal_text(row.get('amount'), f'优惠凭证第{index+1}行金额', optional=True))
            result['discount_evidence'].append(clean)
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
    from .report_pump_scope import active_pumps
    pumps = active_pumps(data)
    prices = data.get('price_tiers') or []
    settlements = data.get('settlements') or []
    volume_by_oil = {}
    gross_by_oil = {}
    return_by_oil = {}
    if 'return_oil_totals' in data:
        # Aggregate physical meters without inventing a per-gun return mapping.
        grouped = {}
        for row in pumps:
            grouped.setdefault(row['oil'], []).append(row.get('gross_liters'))
        pumps = [dict(oil=oil,
            gross_liters=str(sum(Decimal(v) for v in values)) if all(v is not None for v in values) else None,
            returned_liters=data['return_oil_totals'].get(oil)) for oil, values in grouped.items()]
    for row in pumps:
        oil = row['oil']
        if row.get('gross_liters') is None or row.get('returned_liters') is None:
            absent('pump_or_return_missing', '缺少有效确认泵码或回罐量。', oil=oil)
            volume_by_oil[oil] = None
            continue
        net = Decimal(row['gross_liters']) - Decimal(row['returned_liters'])
        gross_by_oil[oil] = gross_by_oil.get(oil, Decimal(0)) + Decimal(row['gross_liters'])
        return_by_oil[oil] = return_by_oil.get(oil, Decimal(0)) + Decimal(row['returned_liters'])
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
                   allocated_liters=str(price_volumes[oil]) if oil in price_volumes else None,
                   difference_liters=format(price_volumes[oil] - volume_by_oil[oil], '+f')
                   if oil in price_volumes and volume_by_oil.get(oil) is not None else None)
            bad_prices = True
            invalid_price_oils.add(oil)
    volume = sum(volume_by_oil.values(), Decimal(0)) if pumps and all(v is not None for v in volume_by_oil.values()) else None
    receivable = sum((Decimal(v) for v in tier_amounts), Decimal(0)) if not bad_prices else None
    totals = {key: Decimal(0) for key in ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus', 'member_consumption', 'cash_sales')}
    daily_bonus = data.get('recharge_bonus_total')
    complete_payments = bool(settlements)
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
        required_fields = ('fuel_sales', 'non_oil_sales', 'recharge_principal') + (() if daily_bonus is not None else ('recharge_bonus',))
        if any(row.get(field) is None for field in required_fields):
            absent('received_component_missing', '实收必要分项缺失，合计不完整。', channel_id=row['channel_id'])
            complete_payments = False
            continue
        for field in ('fuel_sales', 'non_oil_sales', 'recharge_principal', 'recharge_bonus'):
            if row.get(field) is not None: totals[field] += Decimal(row[field])
        consumed = Decimal(row['fuel_sales']) + Decimal(row['non_oil_sales'])
        if channel and channel['kind'] == 'member':
            totals['member_consumption'] += consumed
            if Decimal(row['recharge_principal']) != 0:
                absent('member_recharge_channel', '充值本金必须记录实际资金渠道。', channel_id=row['channel_id'])
                complete_payments = False
        else:
            totals['cash_sales'] += consumed
    if daily_bonus is not None:
        known_bonus = [Decimal(r['recharge_bonus']) for r in settlements if r.get('recharge_bonus') is not None]
        if sum(known_bonus, Decimal(0)) > Decimal(daily_bonus) or (settlements and len(known_bonus) == len(settlements) and sum(known_bonus, Decimal(0)) != Decimal(daily_bonus)):
            absent('recharge_bonus_mismatch', '充值返利与已保存的渠道赠金分项不一致，请核对原格和分项。')
        totals['recharge_bonus'] = Decimal(daily_bonus)
    refund_total = Decimal(0)
    complete_refunds = True
    for event in refunds:
        if event.get('status') != 'confirmed' or event.get('amount') is None or not event.get('refunded_at') or not channels.get(event.get('channel_id')) or channels[event['channel_id']]['kind'] != 'receipt':
            absent('refund_unconfirmed', '退款事件缺日期、金额、资金渠道或可靠身份，需人工确认。', event_key=event['event_key'])
            complete_refunds = False
        else:
            refund_total += Decimal(event['amount'])
    discount, discount_components, discount_warnings, discount_ledger = reconcile_discounts(data)
    warnings.extend(discount_warnings)
    if discount is None:
        warnings.append({'code': 'discount_pending', 'message': '优惠缺少明确来源，保留待确认。'})
    paid = totals['fuel_sales'] if complete_payments else None
    difference = receivable - paid - discount if receivable is not None and paid is not None and discount is not None else None
    if difference is not None and difference != 0:
        warnings.append({'code': 'unexplained_balance', 'message': '余额保留待核对差额。', 'amount': money(difference)})
    def cell(value, source, fmt=money, *, fact_confirmed=None):
        trusted = confirmed if fact_confirmed is None else fact_confirmed
        return {'value': fmt(value) if trusted and value is not None else None, 'missing': not trusted or value is None,
                'status': 'confirmed' if trusted and value is not None else 'missing', 'source': source}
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
        values['actual_refunds'] = cell(sum((Decimal(event['amount']) for event in events), Decimal(0))
                                        if event_complete else None, '当日实际退款流水',
                                        fact_confirmed=confirmed or bool(events))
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
            'recharge_bonus': cell(totals['recharge_bonus'] if complete_payments or daily_bonus is not None else None, '当日充值返利（赠金），不计实收' if daily_bonus is not None else '充值赠金'),
            'actual_refunds': cell(refund_total if complete_refunds else None, '当日实际资金退款事件',
                                   fact_confirmed=confirmed or bool(refunds)),
            'net_cash_inflow': cell(totals['cash_sales'] + totals['recharge_principal'] - refund_total if complete_payments and complete_refunds else None, '资金渠道销售＋充值本金－当日实际退款'),
            'discount': cell(discount, '明确优惠凭证去重汇总' if discount_ledger else data.get('discount_source', '')),
            'price_discount': cell(discount_components['price_discount'], '去重后明确价差优惠凭证'),
            'consumption_redemption': cell(discount_components['consumption_redemption'], '去重后消费抵扣凭证（与充值赠金及退款分列）'),
            'other_confirmed_discount': cell(discount_components['other_confirmed'], '去重后其他已核对优惠凭证'),
            'unexplained_difference': cell(difference, '应收－油品结算－明确优惠；待核对'),
        },
        'tier_receivables': tier_amounts if confirmed else [None for _ in tier_amounts],
        'discount_evidence': discount_ledger,
        'channel_metrics': channel_metrics,
        'oil_metrics': {oil: {
            'net_liters': format(volume_by_oil[oil], 'f') if confirmed and volume_by_oil.get(oil) is not None else None,
            'gross_liters': format(gross_by_oil[oil], 'f') if confirmed and volume_by_oil.get(oil) is not None else None,
            'returned_liters': format(return_by_oil[oil], 'f') if confirmed and volume_by_oil.get(oil) is not None else None,
            'fuel_receivable': money(receivable_by_oil[oil]) if confirmed and oil not in invalid_price_oils and oil in receivable_by_oil else None,
        } for oil in sorted(volume_by_oil)},
    }
