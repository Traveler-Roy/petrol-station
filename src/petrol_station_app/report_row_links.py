"""Identity links for a handover row; arithmetic stays in the settlement model.

Older independent pump/price records remain independent. Only explicitly linked
rows share an editable basis. Never infer a link from oil name or list position.
"""
from decimal import Decimal, localcontext


def normalize_links(result, error):
    pumps = {row['report_row_id']: row for row in result['pumps'] if row.get('report_row_id')}
    for group in ('pumps', 'price_tiers'):
        identifiers = [r['report_row_id'] for r in result[group] if r.get('report_row_id')]
        if len(identifiers) != len(set(identifiers)):
            raise error('交接班表出现重复行标识，请重新读取后核对。')
    for tier in result['price_tiers']:
        identifier = tier.get('report_row_id')
        if not identifier:
            continue
        pump = pumps.get(identifier)
        if not pump or pump['oil'] != tier['oil']:
            raise error('交接班表的油品行与单价行不一致，请核对对应行。')
        gross, returned = pump['gross_liters'], pump['returned_liters']
        if gross is None or returned is None:
            tier['net_liters'] = None
        else:
            with localcontext() as context:
                context.prec = 50
                net = Decimal(gross) - Decimal(returned)
                if net < 0:
                    raise error('交接班表回罐量不能大于本行走字数。')
                tier['net_liters'] = format(net, 'f')
