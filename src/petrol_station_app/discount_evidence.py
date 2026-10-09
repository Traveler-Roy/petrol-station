"""Reconcile explicit source discount evidence without inferring balances."""
from decimal import Decimal


DISCOUNT_KINDS = ('price_discount', 'consumption_redemption', 'other_confirmed')


def reconcile_discounts(data):
    rows = data.get('discount_evidence') or []
    if not rows:
        amount = data.get('discount_amount')
        return (Decimal(amount) if amount is not None else None,
                {kind: None for kind in DISCOUNT_KINDS}, [], [])
    warnings, ledger, identities, groups = [], [], {}, {}
    for index, row in enumerate(rows):
        identity = (row.get('source'), row.get('evidence_key'))
        if not all(identity) or not row.get('group_key') or row.get('amount') is None or row.get('kind') not in DISCOUNT_KINDS:
            warnings.append({'code': 'discount_evidence_pending', 'row': index,
                'message': '优惠凭证缺少可靠身份、范围、金额或分类；保留待确认，不推算优惠。'})
            ledger.append({**row, 'included': False, 'status': 'pending'})
            continue
        if identity in identities:
            previous = identities[identity]
            if previous != row:
                warnings.append({'code': 'discount_evidence_conflict', 'row': index,
                    'message': '同一优惠凭证身份内容不一致，需核对原资料。'})
            ledger.append({**row, 'included': False, 'status': 'duplicate' if previous == row else 'conflict'})
            continue
        identities[identity] = row
        groups.setdefault((row['source'], row['group_key']), []).append(row)
    totals = {kind: Decimal(0) for kind in DISCOUNT_KINDS}
    for group in groups.values():
        summaries = [row for row in group if row['scope'] == 'summary']
        details = [row for row in group if row['scope'] == 'detail']
        # Multiple summary identities are not guessed to represent one event.
        summary_amount = sum((Decimal(row['amount']) for row in summaries), Decimal(0))
        detail_amount = sum((Decimal(row['amount']) for row in details), Decimal(0))
        summary_kinds = {kind: sum((Decimal(row['amount']) for row in summaries if row['kind'] == kind), Decimal(0)) for kind in DISCOUNT_KINDS}
        detail_kinds = {kind: sum((Decimal(row['amount']) for row in details if row['kind'] == kind), Decimal(0)) for kind in DISCOUNT_KINDS}
        uncertain = len(summaries) > 1 or bool(summaries and details and (summary_amount != detail_amount or summary_kinds != detail_kinds))
        if uncertain:
            warnings.append({'code': 'discount_summary_detail_mismatch',
                'message': '优惠汇总与明细金额或分类不一致，或有多个汇总身份；保留待确认，不重复汇总。',
                'source': group[0]['source'], 'group_key': group[0]['group_key']})
        chosen = details if details else summaries
        for row in group:
            included = not uncertain and row in chosen
            ledger.append({**row, 'included': included,
                'status': 'pending' if uncertain else 'confirmed' if included else 'covered_by_details'})
            if included:
                totals[row['kind']] += Decimal(row['amount'])
    total = sum(totals.values(), Decimal(0))
    if data.get('discount_amount') is not None and Decimal(data['discount_amount']) != total:
        warnings.append({'code': 'discount_declared_total_mismatch',
            'message': '人工优惠合计与去重后凭证不一致，优惠保留待确认。'})
    if warnings:
        return None, {kind: None for kind in DISCOUNT_KINDS}, warnings, ledger
    return total, totals, warnings, ledger
