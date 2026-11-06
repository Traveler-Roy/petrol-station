"""Daily prices share supplement revisions and financial-fact transactions."""
from copy import deepcopy
from decimal import Decimal
import json

from .database import connect, begin_read, borrow_transaction
from .business_date_policy import BusinessDatePolicy, assert_business_dates_writable
from .file_utils import business_date_text
from .station_write_service import begin_station_write
from .financial_fact_repository import FinancialFactRepository
from .financial_fact_service import FinancialFactService
from .manual_supplement_query_service import ManualSupplementWriteService
from .report_import_reference import imported_reference
from .revision_service import RevisionConflictError
from .daily_prices import allocate_prices, canonical_prices
from .daily_returns import shift_reference, supplement, apply_returns


class DailyPriceService:
    def __init__(self, connection_factory=None):
        self.connection_factory = connection_factory or connect

    def view(self, station, day, config=None):
        day = business_date_text(day)
        with self.connection_factory() as connection:
            begin_read(connection)
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            row = connection.execute("SELECT payload_json FROM manual_supplements WHERE business_day_id=? AND category='daily_prices'", (day_id,)).fetchone()
            saved = json.loads(row[0]) if row else None
            revision = connection.execute("SELECT revision FROM object_revisions WHERE station_name=? AND business_date=? AND object_key='supplement:daily_prices'", (station, day)).fetchone()
            previous = connection.execute("""SELECT d.business_date,s.payload_json FROM manual_supplements s
                JOIN business_days d ON d.id=s.business_day_id
                WHERE d.station_name=? AND d.business_date<? AND s.category='daily_prices'
                ORDER BY d.business_date DESC LIMIT 1""", (station, day)).fetchone()
            orders = repo.fuel_orders(day_id)
            result = allocate_prices(orders, config if config is not None else saved or {'oils': []})
            returns = supplement(repo, day_id, 'daily_returns')
            if returns:
                result['price_tiers'] = apply_returns(result['price_tiers'], config if config is not None else saved or {'oils': []}, returns)
            facts = repo.facts(day_id)
            originals = shift_reference(repo, day_id)
            from .analytics import normalize_oil_name
            from .order_status import is_effective_fuel_payload
            return {'station_name': station, 'business_date': day, 'config': saved,
                'original_prices': originals,
                'required_oils': sorted({normalize_oil_name(o.get('油号')) for o in orders if is_effective_fuel_payload(o)} | {oil for oil,item in originals.items() if item['gross_liters'] is not None and Decimal(item['gross_liters']) > 0}),
                'revision': revision[0] if revision else 0, 'financial_revision': facts['revision'],
                'has_saved_tiers': bool((facts['data'] or {}).get('price_tiers')),
                'source_bindings': repo.source_bindings(day_id),
                'mutation_permissions': BusinessDatePolicy().permissions(day, connection=connection),
                'previous': {'business_date': previous[0], 'config': json.loads(previous[1])} if previous else None,
                **result}

    def save(self, station, day, config, expected_revision, financial_revision, source_bindings, apply, reason):
        day = business_date_text(day)
        config = canonical_prices(config)
        with self.connection_factory() as connection:
            begin_station_write(connection, station)
            assert_business_dates_writable(connection, station, [day])
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            before = repo.facts(day_id)
            if day_id is None:
                raise ValueError('请先导入当天订单。')
            if source_bindings != repo.source_bindings(day_id):
                raise RevisionConflictError('订单、班报或今日价格已变化，请重新读取后试算。', current_revision=before['revision'], current_value=before)
            if apply:
                FinancialFactService._revision(before, financial_revision)
            result = allocate_prices(repo.fuel_orders(day_id), config)
            if result['issues']:
                first = result['issues'][0]
                raise ValueError(f"有{len(result['issues'])}笔订单待核对：{first['oil']}／{first['order_no']}：{first['message']}")
            returns = supplement(repo, day_id, 'daily_returns')
            if returns:
                # Validate before committing even when retaining existing tiers.
                result['price_tiers'] = apply_returns(result['price_tiers'], config, returns)
            ManualSupplementWriteService(connection_factory=lambda: borrow_transaction(connection), require_active_station=True).save(
                day, 'daily_prices', config, station_name=station, reason=reason, recorded_by='',
                expected_revision=expected_revision)
            if apply:
                data = deepcopy(before['data'])
                if data is None:
                    data, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id))
                # Keep original pump/return records, receipts and annotations.
                # They no longer share row identities with freshly allocated tiers.
                from .report_pump_scope import with_pump_roles
                data=with_pump_roles(data)
                for pump in data.get('pumps', []):
                    pump.pop('report_row_id', None)
                # Carry legacy per-tier inputs into the new review step before replacing tiers.
                suggestions = dict(data.get('return_review_suggestions') or {})
                for oil in {r['oil'] for r in data['price_tiers']}:
                    values = [r.get('report_returned_liters') for r in data['price_tiers'] if r['oil'] == oil and r.get('report_returned_liters') is not None]
                    if values: suggestions[oil] = str(sum(Decimal(v) for v in values))
                if suggestions: data['return_review_suggestions'] = suggestions
                data['price_tiers'] = result['price_tiers']
                returns = supplement(repo, day_id, 'daily_returns')
                if returns:
                    data['price_tiers'] = apply_returns(data['price_tiers'], config, returns)
                    data['return_oil_totals'] = {r['oil']: r['liters'] for r in returns['rows']}
                data['confirmed'] = False
                data['source'] = '今日优惠价与已支付订单自动分档；原走字、回罐和收款资料保留待核对'
                FinancialFactService(lambda: borrow_transaction(connection)).save(
                    station, day, data, financial_revision, reason, system_update=True)
        return self.view(station, day)
