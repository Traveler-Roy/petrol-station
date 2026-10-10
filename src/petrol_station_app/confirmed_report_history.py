"""Report comparisons use confirmed pump facts through the selected day only."""
from datetime import date, timedelta
from decimal import Decimal, localcontext

from .database import connect, begin_read, borrow_transaction
from .financial_fact_service import FinancialFactService
from .financial_fact_repository import FinancialFactRepository
from .station_settings_service import StationSettingsService


def confirmed_sales_history(station, business_date):
    cutoff = date.fromisoformat(business_date)
    previous_date = (cutoff - timedelta(days=1)).isoformat()
    with connect() as connection:
        begin_read(connection)
        days = FinancialFactRepository(connection).financial_days(station, business_date)
        factory = lambda: borrow_transaction(connection)
        service = FinancialFactService(factory)
        settings_service = StationSettingsService(factory)
        # The source list, every day's facts and effective configuration must
        # come from one database snapshot, including during another tab's save.
        sources = [(day, service.view(station, day),
                    settings_service.configuration_snapshot_for_station(station, day + ' 12:00:00')['settings'])
                   for day in days]
    cumulative, previous = {}, {}
    previous_tiers = []
    missing_days, missing_oils = [], set()
    if days:
        cursor = date.fromisoformat(days[0])
        known = set(days)
        while cursor <= cutoff:
            if cursor.isoformat() not in known:
                missing_days.append(cursor.isoformat())
            cursor += timedelta(days=1)
    for day, view, settings in sources:
        oil_metrics = view['settlement']['oil_metrics']
        if not view['data'] or not view['data'].get('confirmed') or not oil_metrics:
            missing_days.append(day)
            continue
        # The density valid for that source day, rather than a later setting,
        # governs the historical conversion. Missing density stays missing.
        density = settings.get('density', {})
        if day == previous_date and view.get('source_binding_status') != 'changed':
            previous_tiers = view['data'].get('price_tiers', [])
        for oil, metrics in oil_metrics.items():
            value = metrics.get('net_liters')
            if day == previous_date:
                previous[oil] = value
            if value is None or oil not in density:
                missing_oils.add(oil)
                continue
            with localcontext() as context:
                context.prec = 50
                cumulative[oil] = cumulative.get(oil, Decimal(0)) + Decimal(value) * Decimal(str(density[oil])) / Decimal(1000)
    incomplete = bool(missing_days)
    oils = set(cumulative) | missing_oils
    return {
        'history_available': bool(days), 'history_incomplete': incomplete or bool(missing_oils),
        'previous_by_oil': previous,
        'previous_price_tiers': previous_tiers,
        'cumulative_tons_by_oil': {oil: None if incomplete or oil in missing_oils else format(cumulative[oil], 'f') for oil in oils},
        'unavailable_days': sorted(set(missing_days)), 'unavailable_oils': sorted(missing_oils),
        'cutoff': business_date, 'source': '已确认泵码净量；累计自本地首个业务日至所选日期，按各日有效密度折吨',
    }
