"""Daily prices share supplement revisions and financial-fact transactions."""
from decimal import Decimal

from .database import connect, begin_read, borrow_transaction
from .business_date_policy import BusinessDatePolicy, assert_business_dates_writable
from .file_utils import business_date_text
from .station_write_service import begin_station_write
from .financial_fact_repository import FinancialFactRepository
from .financial_fact_service import FinancialFactService
from .manual_supplement_query_service import ManualSupplementWriteService
from .report_import_reference import imported_reference
from .revision_service import RevisionConflictError, RevisionRepository
from .report_source_repository import ReportSourceRepository
from .daily_prices import CHANNEL_PRICE_RULE, OILS, allocate_prices, canonical_prices, prices_for_editor
from .daily_returns import shift_reference, supplement, apply_returns, original_price_config, return_review_basis
from .report_save_service import ReportRevisionConfirmationRequired
from .settlement_calculator import FinancialValidationError, price_tier_limit_error


class DailyPriceService:
    def __init__(self, connection_factory=None):
        self.connection_factory = connection_factory or connect

    def view(self, station, day, config=None):
        day = business_date_text(day)
        with self.connection_factory() as connection:
            begin_read(connection)
            return self._view(connection, station, day, config)

    def _view(self, connection, station, day, config, orders=None, result=None):
        repo = FinancialFactRepository(connection)
        day_id = repo.day(station, day)
        sources = ReportSourceRepository(connection)
        saved = sources.supplement(day_id, 'daily_prices')
        editable = prices_for_editor(saved)
        revision = RevisionRepository(connection).object_revision(station, day, 'supplement:daily_prices')
        previous = sources.previous_supplement(station, day, 'daily_prices')
        if previous:
            previous['config'] = prices_for_editor(previous['config'])
        if orders is None:
            orders = repo.fuel_orders(day_id)
        effective_config = config if config is not None else editable or {'oils': []}
        if result is None:
            result = allocate_prices(orders, effective_config, include_sources=False)
            returns = supplement(repo, day_id, 'daily_returns')
        else:
            returns = None  # The save result already includes confirmed returns.
            tiers = []
            for row in result['price_tiers']:
                tier = {k: v for k, v in row.items() if k not in ('report_order_allocations', 'report_order_binding')}
                if 'report_order_binding' in row:
                    tier['report_order_source_detached'] = True
                tiers.append(tier)
            result = {**result, 'price_tiers': tiers}
        if returns:
            result['price_tiers'] = apply_returns(
                result['price_tiers'], original_price_config(repo, day_id, config=effective_config), returns)
        facts = repo.facts(day_id)
        formal = repo.current_formal_batch(station, day)
        originals = shift_reference(repo, day_id)
        from .analytics import normalize_oil_name
        from .order_status import is_effective_fuel_payload
        order_oils = {normalize_oil_name(o.get('油号')) for o in orders if is_effective_fuel_payload(o)}
        required_oils = [oil for oil in OILS if oil in order_oils or
                         (originals[oil]['gross_liters'] is not None and Decimal(originals[oil]['gross_liters']) > 0)]
        return {'station_name': station, 'business_date': day, 'config': editable,
            'original_prices': originals, 'required_oils': required_oils, 'has_orders': bool(order_oils),
            'from_channel_prices': bool(saved and saved.get('rule') == CHANNEL_PRICE_RULE),
            'formal_batch_id': formal['id'] if formal else None,
            'revision': revision, 'financial_revision': facts['revision'],
            'has_saved_tiers': bool((facts['data'] or {}).get('price_tiers')),
            'source_bindings': repo.source_bindings(day_id),
            'mutation_permissions': BusinessDatePolicy().permissions(day, connection=connection),
            'previous': previous, 'generation_error': price_tier_limit_error(len(result['price_tiers'])),
            **result}

    def save(self, station, day, config, expected_revision, financial_revision, source_bindings, apply, reason,
             confirmed_formal_batch_id=None):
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
            formal = repo.current_formal_batch(station, day)
            if formal and formal['id'] != confirmed_formal_batch_id:
                raise ReportRevisionConfirmationRequired(formal['id'], day)
            if source_bindings != repo.source_bindings(day_id):
                raise RevisionConflictError('订单、班报或今日价格已变化，请重新读取后试算。', current_revision=before['revision'], current_value=before)
            if apply:
                FinancialFactService._revision(before, financial_revision)
            orders = repo.fuel_orders(day_id)
            raw_allocation = allocate_prices(orders, config)
            result = raw_allocation
            if apply and not result['price_tiers']:
                raise ValueError('该业务日暂无已支付油品订单，无法生成价档。')
            returns = supplement(repo, day_id, 'daily_returns')
            if returns:
                # Validate before committing even when retaining existing tiers.
                result = {**raw_allocation, 'price_tiers': apply_returns(
                    raw_allocation['price_tiers'], original_price_config(repo, day_id, config=config), returns)}
            if apply and (error := price_tier_limit_error(len(result['price_tiers']))):
                raise FinancialValidationError(error)
            supplements = ManualSupplementWriteService(connection_factory=lambda: borrow_transaction(connection),
                                                       require_active_station=True)
            # Preserve the evidence of a still-current legacy confirmation before replacing the price config.
            if returns and 'review_basis' not in returns and returns.get('source_bindings') == source_bindings:
                previous_originals = original_price_config(repo, day_id)
                basis = return_review_basis(returns['rows'], previous_originals, source_bindings)
                revision = RevisionRepository(connection).object_revision(station, day, 'supplement:daily_returns')
                supplements.save(day, 'daily_returns', {**returns, 'review_basis': basis},
                    station_name=station, reason='保留旧回罐确认所依据的订单、班报与原价',
                    recorded_by='', expected_revision=revision)
            supplements.save(
                day, 'daily_prices', config, station_name=station, reason=reason, recorded_by='',
                expected_revision=expected_revision)
            if apply:
                initial_system_output = None
                data = before['data']
                if data is None:
                    data, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id), allocation=raw_allocation)
                    initial_system_output = data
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
                if returns:
                    data['return_oil_totals'] = {r['oil']: r['liters'] for r in returns['rows']}
                data['confirmed'] = False
                data['source'] = '今日优惠价与已支付订单自动分档；原走字、回罐和收款资料保留待核对'
                FinancialFactService(lambda: borrow_transaction(connection)).save(
                    station, day, data, financial_revision, reason, system_update=True,
                    include_view=False, initial_system_output=initial_system_output)
            return self._view(connection, station, day, config, orders, result)
