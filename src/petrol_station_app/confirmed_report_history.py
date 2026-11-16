"""Previous-day references never grant financial confirmation or save facts."""
from datetime import date, timedelta
from decimal import Decimal, localcontext

from .database import connect, begin_read, borrow_transaction
from .financial_fact_service import FinancialFactService
from .financial_fact_repository import FinancialFactRepository
from .station_settings_service import StationSettingsService
from .report_fact_scope import sales_rows
from .report_import_reference import preview_financial_view


def recharge_reference(view):
    """Same known-principal subtotal as the current report; never include gifts."""
    members={row['channel_id'] for row in view.get('channels',[]) if row.get('kind')=='member'}
    values=[Decimal(str(row['recharge_principal'])) for row in (view.get('data') or {}).get('settlements',[])
            if row.get('channel_id') not in members and row.get('recharge_principal') is not None]
    # Keep the prior comparison consistent with that day's customer report.
    # A refund value alone cannot establish a recharge principal.
    refunded=(view.get('data') or {}).get('payment_recharge_refund')
    if values and refunded is not None:
        values.append(Decimal(str(refunded)))
    with localcontext() as context:
        context.prec=50
        return format(sum(values,Decimal(0)),'f') if values else None


def confirmed_sales_history(station, business_date):
    cutoff = date.fromisoformat(business_date)
    previous_date = (cutoff - timedelta(days=1)).isoformat()
    with connect() as connection:
        begin_read(connection)
        days = FinancialFactRepository(connection).report_history_days(station, business_date)
        factory = lambda: borrow_transaction(connection)
        service = FinancialFactService(factory)
        settings_service = StationSettingsService(factory)
        # The source list, every day's facts and effective configuration must
        # come from one database snapshot, including during another tab's save.
        sources = [(day, service.view(station, day, include_report_tokens=False),
                    settings_service.configuration_snapshot_for_station(station, day + ' 12:00:00')['settings'])
                   for day in days]
    cumulative, previous = {}, {}
    cumulative_before = {}
    last_day = {}
    previous_tiers = []
    previous_recharge = None
    missing_days, missing_oils = [], set()
    if days:
        cursor = date.fromisoformat(days[0])
        known = set(days)
        while cursor <= cutoff:
            if cursor.isoformat() not in known:
                missing_days.append(cursor.isoformat())
            cursor += timedelta(days=1)
    for day, view, settings in sources:
        saved = view.get('data')
        if view.get('source_binding_status') == 'changed':
            missing_days.append(day)
            continue
        # Use the same detached reference as that day's preview. An imported
        # day need not be saved in the newer financial document format first.
        # Saved sales rows, including explicit empty lists, still take priority.
        displayed = preview_financial_view(view)
        oil_metrics = displayed['settlement']['oil_metrics']
        if (displayed.get('data') or {}).get('sales_reference'):
            from .report_fact_scope import customer_sales_volumes
            oil_metrics = {oil: {'net_liters': value} for oil, value in customer_sales_volumes(displayed['data']).items()}
        if day == previous_date:
            previous_tiers = sales_rows(displayed.get('data') or {})
            previous = {oil: metrics.get('net_liters') for oil, metrics in oil_metrics.items()}
            previous_recharge = recharge_reference(displayed)
        # Allow raw sources for the previous-day comparison only. Do not turn
        # an unsaved day into a saved cumulative anchor or bridge a missing day.
        if not saved or not view.get('revision'):
            missing_days.append(day)
            continue
        if not oil_metrics:
            missing_days.append(day)
            continue
        # The density valid for that source day, rather than a later setting,
        # governs the historical conversion. Missing density stays missing.
        density = settings.get('density', {})
        for oil, metrics in oil_metrics.items():
            value = metrics.get('net_liters')
            if value is None or oil not in density:
                missing_oils.add(oil)
                continue
            field={'92#':'cumulative_before_92','95#':'cumulative_before_95','0#':'cumulative_before_0'}.get(oil)
            anchor=view['data'].get(field)
            prior=(date.fromisoformat(day)-timedelta(days=1)).isoformat()
            if field in view['data']:
                cumulative[oil]=Decimal(anchor) if anchor is not None else None
            elif last_day.get(oil) != prior:
                cumulative[oil]=None
            if day == business_date: cumulative_before[oil]=cumulative.get(oil)
            with localcontext() as context:
                context.prec = 50
                if cumulative.get(oil) is not None:
                    cumulative[oil] += Decimal(value) * Decimal(str(density[oil])) / Decimal(1000)
            last_day[oil]=day
    for oil,last in last_day.items():
        if last == previous_date: cumulative_before[oil]=cumulative.get(oil)
    incomplete = bool(missing_days)
    oils = set(cumulative) | missing_oils
    return {
        'history_available': bool(days), 'history_incomplete': incomplete or bool(missing_oils),
        'previous_by_oil': previous,
        'cumulative_before_tons_by_oil': {oil:format(value,'f') if value is not None else None for oil,value in cumulative_before.items()},
        'previous_price_tiers': previous_tiers,
        'previous_recharge_principal': previous_recharge,
        'cumulative_tons_by_oil': {oil: None if oil in missing_oils or cumulative.get(oil) is None else format(cumulative[oil], 'f') for oil in oils},
        'unavailable_days': sorted(set(missing_days)), 'unavailable_oils': sorted(missing_oils),
        'cutoff': business_date, 'source': '前日销量优先已保存报表，无新版保存记录时取有效原始资料参考，不代替财务确认；累计仍从已保存人工基数连续结转，按各日有效密度折吨；缺基数或断日留空',
    }
