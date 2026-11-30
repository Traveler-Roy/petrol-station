"""Atomic return review and original-price allocation."""
from copy import deepcopy
from decimal import Decimal

from .database import connect, begin_read, borrow_transaction
from .business_date_policy import BusinessDatePolicy, assert_business_dates_writable
from .file_utils import business_date_text
from .station_write_service import begin_station_write
from .financial_fact_repository import FinancialFactRepository
from .financial_fact_service import FinancialFactService
from .manual_supplement_query_service import ManualSupplementWriteService
from .revision_service import RevisionConflictError, RevisionRepository
from .daily_returns import supplement, return_view, canonical_returns, apply_returns, original_price_config, return_review_basis


class DailyReturnService:
    def __init__(self, connection_factory=None):
        self.connection_factory = connection_factory or connect

    def view(self, station, day):
        day = business_date_text(day)
        with self.connection_factory() as connection:
            begin_read(connection)
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            revision = RevisionRepository(connection).object_revision(station, day, 'supplement:daily_returns')
            return {**return_view(repo, day_id), 'revision': revision,
                'financial_revision': repo.facts(day_id)['revision'], 'source_bindings': repo.source_bindings(day_id),
                'mutation_permissions': BusinessDatePolicy().permissions(day, connection=connection)}

    def save(self, station, day, value, expected_revision, financial_revision, source_bindings, reason):
        day = business_date_text(day)
        with self.connection_factory() as connection:
            begin_station_write(connection, station)
            assert_business_dates_writable(connection, station, [day])
            repo = FinancialFactRepository(connection)
            day_id = repo.day(station, day)
            before = repo.facts(day_id)
            from .daily_returns import return_number, OILS
            manual = value.get('original_prices', (supplement(repo, day_id, 'daily_returns') or {}).get('original_prices', {}))
            if not isinstance(manual, dict) or any(oil not in OILS for oil in manual):
                raise ValueError('原价油品无效。')
            manual = {oil: str(return_number(v)) for oil,v in manual.items() if v not in (None, '')}
            if any(Decimal(v)<=0 or Decimal(v)>=1000 or Decimal(v)!=Decimal(v).quantize(Decimal('.01')) for v in manual.values()):
                raise ValueError('原价须大于0、小于1000，最多两位小数。')
            config = original_price_config(repo, day_id, manual)
            if source_bindings != repo.source_bindings(day_id):
                raise RevisionConflictError('订单、班报或价格已变化，请重新读取后核对回罐。', current_revision=before['revision'], current_value=before)
            if before['data'] and before['data'].get('source_bindings') != source_bindings:
                raise ValueError('价格或原始资料已变化，请先重新生成或核对并保存交接班明细，再核对回罐。')
            FinancialFactService._revision(before, financial_revision)
            value = canonical_returns(value, [r['oil'] for r in return_view(repo, day_id)['rows']])
            data = deepcopy(before['data'])
            if data is None:
                from .report_import_reference import imported_reference
                data, _ = imported_reference(repo, day_id, repo.report_channels(station, day_id))
            data['price_tiers'] = apply_returns(data['price_tiers'], config, value)
            data['return_oil_totals'] = {r['oil']: r['liters'] for r in value['rows']}
            data['confirmed'] = False
            data['source'] = '已支付订单价档；按油品确认回罐并归入原价档；原油枪走字独立核对'
            value['source_bindings'] = source_bindings
            value['review_basis'] = return_review_basis(value['rows'], config, source_bindings)
            value['original_prices'] = manual
            ManualSupplementWriteService(connection_factory=lambda: borrow_transaction(connection), require_active_station=True).save(
                day, 'daily_returns', value, station_name=station, reason=reason, recorded_by='', expected_revision=expected_revision)
            FinancialFactService(lambda: borrow_transaction(connection)).save(station, day, data, financial_revision, reason, system_update=True)
        return self.view(station, day)
