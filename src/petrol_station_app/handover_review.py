"""Screen-only arithmetic provenance and independent channel-balance checks."""
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .confirmed_report_models import numeric


def text(value):
    return format(value, 'f') if value is not None else None


def annotate_handover_review(sheets):
    for sheet in sheets:
        cells = {cell['address']: cell['descriptor'] for row in sheet['rows'] for cell in row['cells']}
        cells.update(sheet.get('calculation_inputs', {}))
        cache = {}

        def origin(address):
            if address in cache:
                return cache[address]
            descriptor = cells.get(address, {})
            formula = descriptor.get('calculation')
            if formula:
                values = [origin(ref) for ref in formula['refs']]
                value = None
                known=[v for v in values if v is not None]
                if formula['operation']=='known_sum':
                    with localcontext() as context:
                        context.prec=50
                        value=sum(known,Decimal(0)) if known else None
                elif values and len(known)==len(values):
                    with localcontext() as context:
                        context.prec = 50
                        if formula['operation'] == 'sum':
                            value = sum(values, Decimal(0))
                        elif formula['operation'] == 'subtract':
                            value = values[0] - values[1]
                        elif formula['operation'] == 'money_product':
                            value = (values[0] * values[1]).quantize(Decimal('.01'), rounding=ROUND_HALF_UP)
                descriptor['calculated_origin'] = text(value)
            else:
                value = numeric(descriptor.get('edit_origin', descriptor.get('value')))
            cache[address] = value
            return value

        for address, descriptor in cells.items():
            if descriptor.get('calculation'):
                origin(address)
                descriptor['calculation_sources'] = [
                    {'address': ref, 'label': cells.get(ref, {}).get('change_label', ref),
                     'value': cells.get(ref, {}).get('value')}
                    for ref in descriptor['calculation']['refs']]
                if descriptor.get('subtotal') and descriptor.get('partial'):
                    def missing_inputs(ref):
                        source=cells.get(ref,{})
                        if numeric(source.get('value')) is not None:return []
                        if source.get('fact_target'):return [ref]
                        return [item for dep in source.get('calculation',{}).get('refs',[]) for item in missing_inputs(dep)]
                    refs=dict.fromkeys(ref for dep in descriptor['calculation']['refs'] for ref in missing_inputs(dep))
                    descriptor['missing_inputs']=[{'address':ref,'label':cells[ref].get('change_label',ref)} for ref in refs]
        for row in sheet['rows']:
            if (row.get('action') or {}).get('group') != 'price_tiers' or row['action']['index'] < 0:
                continue
            number = row['number']
            net_address = f'D{number}'
            net = numeric(cells.get(net_address, {}).get('value'))
            channels = [numeric(cells.get(f'{col}{number}', {}).get('value')) for col in 'EFGH']
            known=[value for value in channels if value is not None]
            balance = {'net_address': net_address, 'status': 'incomplete', 'net': text(net), 'channel_total': None, 'delta': None,
                       'message': '请先填写渠道升数；四项全空时不生成净销量。'}
            if known:
                with localcontext() as context:
                    context.prec = 50
                    total = sum(known, Decimal(0))
                    balance['channel_total'] = text(total)
                    if net is not None:
                        delta = total - net
                        balance.update(status='balanced' if delta == 0 else 'mismatch', delta=text(delta),
                                       message='渠道合计与净销量一致。' if delta == 0 else
                                       f'渠道合计 {text(total)} 升，净销量 {text(net)} 升，{"多出" if delta > 0 else "少了"} {text(abs(delta))} 升。')
                    else:balance['message']=f'已填渠道合计 {text(total)} 升，可点击对齐净销量。'
            row['balance'] = balance
    return sheets
