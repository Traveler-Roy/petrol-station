"""Station-scoped targets and effective crew mappings with audit and conflicts."""
import re

from .analysis_configuration_repository import AnalysisConfigurationRepository
from .database import connect, now_text
from .financial_fact_service import FinancialFactService
from .file_utils import strict_business_date as business_date_text
from .revision_service import RevisionService
from .settlement_calculator import decimal_text
from .station_write_service import begin_station_write


class AnalysisConfigurationService:
    def __init__(self, connection_factory=None, now=None):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.revisions = RevisionService(self.connection_factory, self.now)

    @staticmethod
    def month(value):
        if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}', value):
            raise ValueError('月份必须是YYYY-MM。')
        business_date_text(value + '-01')
        return value

    def target(self, station, month):
        month = self.month(month)
        with self.connection_factory() as connection:
            return {'station_name': station, 'month': month, **AnalysisConfigurationRepository(connection).target(station, month)}

    def save_target(self, station, month, data, expected_revision, reason):
        month = self.month(month)
        reason = FinancialFactService._reason(reason)
        clean = {key: decimal_text(data.get(key), key, optional=True) for key in ('sales_settlement', 'volume_liters')}
        if all(value is None for value in clean.values()):
            raise ValueError('至少填写一个月度目标；缺目标不以零代替。')
        with self.connection_factory() as connection:
            begin_station_write(connection, station)
            repository = AnalysisConfigurationRepository(connection)
            before = repository.target(station, month)
            FinancialFactService._revision(before, expected_revision)
            revision = before['revision'] + 1
            repository.save_target(station, month, clean, revision, self.now())
            self.revisions.append_fact_in_connection(connection, station, month + '-01', 'monthly_target', month,
                'updated' if before['data'] else 'created', {'before': before['data'], 'after': clean}, reason=reason, revision=revision)
        return self.target(station, month)

    def mappings(self, station, cutoff=None):
        cutoff = business_date_text(cutoff) if cutoff else None
        with self.connection_factory() as connection:
            return {'station_name': station, 'cutoff': cutoff, 'mappings': AnalysisConfigurationRepository(connection).mappings(station, cutoff)}

    def save_mapping(self, station, mapping_id, data, expected_revision, reason):
        reason = FinancialFactService._reason(reason)
        if not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', mapping_id):
            raise ValueError('班组映射编号必须是1至64位字母、数字、下划线或短横线。')
        clean = {'attendant': str(data.get('attendant') or '').strip(), 'crew': str(data.get('crew') or '').strip(),
                 'start_date': business_date_text(data.get('start_date')), 'end_date': business_date_text(data['end_date']) if data.get('end_date') else None}
        if not clean['attendant'] or not clean['crew'] or max(len(clean['attendant']), len(clean['crew'])) > 100:
            raise ValueError('加油员和班组名称必填，且不超过100字。')
        if clean['end_date'] and clean['end_date'] < clean['start_date']:
            raise ValueError('班组映射结束日不能早于开始日。')
        with self.connection_factory() as connection:
            begin_station_write(connection, station)
            repository = AnalysisConfigurationRepository(connection)
            before = repository.mapping(station, mapping_id)
            FinancialFactService._revision(before or {'revision': 0}, expected_revision)
            for row in repository.mappings(station):
                if row['mapping_id'] == mapping_id or row['attendant'] != clean['attendant']:
                    continue
                if row['start_date'] <= (clean['end_date'] or '9999-12-31') and clean['start_date'] <= (row['end_date'] or '9999-12-31'):
                    raise ValueError('同一加油员的生效日期区间不得重叠；请先修订原区间。')
            revision = (before or {'revision': 0})['revision'] + 1
            repository.save_mapping(station, mapping_id, clean, revision, self.now())
            self.revisions.append_fact_in_connection(connection, station, min(clean['start_date'], (before or {}).get('start_date', clean['start_date'])),
                'crew_mapping', mapping_id, 'updated' if before else 'created', {'before': before, 'after': clean}, reason=reason, revision=revision)
        return self.mappings(station)
