"""Preview-only links from customer cells to the single financial fact document.

Never make a calculated aggregate writable. Multiple pump records for one oil
must be edited individually, not by overwriting their displayed sum.
"""
def attach_fact_cells(payload, view):
    data = view.get('data') or {}
    trusted = data.get('confirmed') and view.get('source_binding_status') != 'changed'

    def link(cell, group, field, **identity):
        cell['fact_target'] = dict(group=group, field=field, **identity)
        rows = data.get(group, []) if group != 'discount' else [data]
        matches = ([rows[identity['index']]] if 'index' in identity else
                   [row for row in rows if all(row.get(k) == v for k, v in identity.items())])
        if len(matches) == 1:
            value = matches[0].get(field)
            cell.update(value=value, pending=value is None or value == '',
                        status='confirmed' if trusted else 'reference', source=data.get('source') or '未确认报表草稿')

    for name in ('sales', 'handover'):
        report = payload[name]
        tiers = report.get('price_reference_block' if name == 'sales' else 'tier_block', {})
        for index, row in enumerate(tiers.get('rows', [])):
            for col, field in ((0, 'oil'), (1, 'unit_price'), (2, 'net_liters')):
                row[col]['fact_target'] = dict(group='price_tiers', index=index, field=field)
                value = data['price_tiers'][index].get(field)
                row[col].update(value=value, pending=value is None, status='confirmed' if trusted else 'reference')
    from .report_pump_scope import active_pump_indices
    indices=active_pump_indices(data)
    pumps = data.get('pumps', [])
    for name, key in (('sales', 'comparison_block'), ('handover', 'classified_block')):
        for row in payload[name].get(key, {}).get('rows', []):
            oil = row[0]['value']
            matches = [index for index,p in enumerate(pumps) if index in indices and p['oil'] == oil]
            if len(matches) == 1:
                for col, field in ((1, 'gross_liters'), (2, 'returned_liters')):
                    link(row[col], 'pumps', field, index=matches[0])
            else:
                for col in (1, 2):
                    row[col].pop('fact_target',None)
    channels = view['channels']
    for name, key in (('payment', 'split_block'), ('handover', 'channel_block')):
        report = payload[name]
        block = report.get(key, {})
        for index, row in enumerate(block.get('rows', [])):
            for col, identifier in enumerate(block.get('channel_ids', [])):
                if identifier:
                    link(row[col], 'settlements', ('fuel_sales', 'recharge_principal', 'non_oil_sales')[index], channel_id=identifier)
    block = payload['payment'].get('customer_block', {})
    for index, row in enumerate(block.get('rows', [])):
        for col, label in enumerate(block.get('headers', [])):
            identifier = block.get('channel_ids', [None] * len(block['headers']))[col]
            if identifier:
                link(row[col], 'settlements', ('fuel_sales', 'recharge_principal', 'non_oil_sales')[index], channel_id=identifier)
    payload['fact_document'] = data
    payload['fact_settlement'] = view['settlement']
    payload['report_confirmation'] = view['report_confirmation']
