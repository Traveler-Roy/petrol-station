"""Available-data dashboard values; never upgrades a financial confirmation."""
from .report_import_reference import preview_financial_view
from .confirmed_report_models import total, numeric


def available_view(view):
    view = preview_financial_view(view)
    metrics = view['settlement']['metrics']
    rows = list(view['settlement']['channel_metrics'].values())
    for key, fields in (('fuel_settlement', ('fuel_sales',)),
                        ('non_oil_settlement', ('non_oil_sales',)),
                        ('sales_settlement', ('fuel_sales', 'non_oil_sales')),
                        ('recharge_principal', ('recharge_principal',))):
        if metrics[key]['value'] is not None:
            continue
        values = [row[field]['value'] for row in rows for field in fields]
        known = [v for v in values if numeric(v) is not None]
        if known:
            metrics[key].update(value=total(known), missing=False, status='reference', partial=True,
                                source='已填渠道金额小计；空白未计入，尚未完整核对')
    return view


def available_total(views, key):
    known = [view['settlement']['metrics'][key]['value'] for view in views
             if view['settlement']['metrics'][key]['value'] is not None]
    return total(known)
