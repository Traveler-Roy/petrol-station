"""Calendar-period analysis from confirmed financial facts at one snapshot."""
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP, localcontext

from .database import begin_read, borrow_transaction, connect
from .financial_fact_repository import FinancialFactRepository
from .financial_fact_service import FinancialFactService
from .analysis_confirmation import analysis_view, period_completeness
from .financial_analytics_service import FIELDS, comparison, interval
from .financial_rules import TARGET_FINANCIAL_RULE_VERSION
from .confirmed_report_models import total, difference
from .order_status import is_effective_fuel_payload
from .file_utils import strict_business_date as business_date_text
from .analysis_configuration_repository import AnalysisConfigurationRepository
from .settlement_calculator import decimal_text


def prior_calendar_days(days):
    """Feb 29 maps to Feb 28; a shared destination is counted once."""
    mapped = []
    for text in days:
        day = date.fromisoformat(text)
        try:
            previous = day.replace(year=day.year - 1)
        except ValueError:
            previous = day.replace(year=day.year - 1, day=28)
        if previous.isoformat() not in mapped:
            mapped.append(previous.isoformat())
    return mapped


def money(value):
    return format(value.quantize(Decimal('.01'), rounding=ROUND_HALF_UP), 'f')


def confirmed_oil_total(views, oil, field):
    amounts = []
    for view in views:
        if view.get('preview_reference'):
            return None
        settlement = view['settlement']
        row = settlement['oil_metrics'].get(oil)
        if row is None and not settlement['can_generate']:
            return None
        amounts.append(row.get(field) if row else '0')
    return total(amounts)


class OperationalAnalysisService:
    @staticmethod
    def dates(start, end):
        start, end = business_date_text(start), business_date_text(end)
        if start > end:
            raise ValueError('区间开始日期不能晚于结束日期。')
        if (date.fromisoformat(end) - date.fromisoformat(start)).days > 3660:
            raise ValueError('单次对比区间不能超过十年。')
        return interval(start, end)

    @staticmethod
    def _period(station, days, views, repository):
        selected = [views[day] for day in days if day in views]
        missing = [day for day in days if day not in views]
        completeness = period_completeness(days, selected, missing)
        values = {key: total(view['settlement']['metrics'][metric]['value'] for view in selected) if not missing else None
                  for key, metric in FIELDS.items()}
        values['fuel_order_count'] = (sum(sum(is_effective_fuel_payload(row) for row in repository.fuel_orders(repository.day(station, day)))
                                          for day in days if day in views) if not missing else None)
        oils = sorted({oil for view in selected for oil in view['settlement']['oil_metrics']})
        oil_metrics = {}
        with localcontext() as context:
            context.prec = 50
            for oil in oils:
                volume = confirmed_oil_total(selected, oil, 'net_liters') if not missing else None
                receivable = confirmed_oil_total(selected, oil, 'fuel_receivable') if not missing else None
                tiers = [tier for view in selected for tier in (view['data'] or {}).get('price_tiers', []) if tier['oil'] == oil]
                weighted = (sum((Decimal(tier['unit_price']) * Decimal(tier['net_liters']) for tier in tiers), Decimal(0))
                            if receivable is not None else Decimal(0))
                price = format(weighted / Decimal(volume), 'f') if volume is not None and Decimal(volume) > 0 and receivable is not None else None
                oil_metrics[oil] = {'net_liters': volume, 'receivable': receivable, 'weighted_price': price,
                    'reason': '' if price is not None else '缺确认价格、业务日或销量为零，综合价格不可确定'}
        return {**values, 'business_dates': days, 'oil_metrics': oil_metrics,
            'completeness': {**completeness,
                'missing_items': {view['business_date']: view['settlement']['missing_items'] for view in selected if not view['settlement']['can_generate']}},
            'sources': {view['business_date']: {'financial_revision': view['revision'], 'source_revision': view['source_revision']} for view in selected}}

    @staticmethod
    def _price_effect(current, previous):
        result = []
        with localcontext() as context:
            context.prec = 50
            for oil in sorted(set(current['oil_metrics']) | set(previous['oil_metrics'])):
                first, second = current['oil_metrics'].get(oil), previous['oil_metrics'].get(oil)
                if not first or not second or first['weighted_price'] is None or second['weighted_price'] is None:
                    result.append({'oil': oil, 'can_calculate': False, 'price_effect': None, 'volume_effect': None,
                                   'reason': '缺确认价格、完整区间或销量为零，无法分解'})
                    continue
                quantity, old_quantity = Decimal(first['net_liters']), Decimal(second['net_liters'])
                price, old_price = Decimal(first['weighted_price']), Decimal(second['weighted_price'])
                price_effect = money(quantity * (price - old_price))
                volume_effect = money(old_price * (quantity - old_quantity))
                receivable_change = difference(first['receivable'], second['receivable'])
                result.append({'oil': oil, 'can_calculate': True, 'current_weighted_price': first['weighted_price'],
                    'previous_weighted_price': second['weighted_price'], 'current_liters': first['net_liters'], 'previous_liters': second['net_liters'],
                    'price_effect': price_effect, 'volume_effect': volume_effect, 'receivable_change': receivable_change,
                    'rounding_difference': money(Decimal(receivable_change) - Decimal(price_effect) - Decimal(volume_effect)),
                    'reason': '', 'source': '本期量×价差；上期综合价×量差；综合价仅用于因素分解'})
        return {'oils': result, 'discount_change': difference(current['discount_amount'], previous['discount_amount']),
                'source': '确认价档加权价格；不替代逐价档应收；优惠变化单列'}

    def compare(self, station, current_start, current_end, previous_start=None, previous_end=None, *, cutoff=None, year_over_year=False):
        current_days = self.dates(current_start, current_end)
        if year_over_year:
            previous_days = prior_calendar_days(current_days)
        else:
            previous_days = self.dates(previous_start, previous_end)
        cutoff = business_date_text(cutoff or max(current_days[-1], previous_days[-1]))
        if max(current_days[-1], previous_days[-1]) > cutoff:
            raise ValueError('对比区间不能晚于事实截止日。')
        with connect() as connection:
            begin_read(connection)
            repository = FinancialFactRepository(connection)
            known = set(repository.financial_days(station, cutoff))
            service = FinancialFactService(lambda: borrow_transaction(connection))
            views = {day: analysis_view(service, repository, station, day) for day in sorted(set(current_days + previous_days) & known)}
            current = self._period(station, current_days, views, repository)
            previous = self._period(station, previous_days, views, repository)
        return {'station_name': station, 'cutoff': cutoff, 'financial_rule_version': TARGET_FINANCIAL_RULE_VERSION,
            'current': current, 'previous': previous, 'comparison': comparison(current, previous),
            'price_analysis': self._price_effect(current, previous), 'year_over_year': year_over_year,
            'completeness': {'complete': current['completeness']['complete'] and previous['completeness']['complete']}}

    @staticmethod
    def _target_progress(station, cutoff, period, repository):
        month = cutoff[:7]
        record = AnalysisConfigurationRepository(repository.connection).target(station, month)
        target = record['data'] or {}
        metrics = {}
        with localcontext() as context:
            context.prec = 50
            for key, period_key in (('sales_settlement', 'paid_amount'), ('volume_liters', 'volume_liters')):
                goal, actual = target.get(key), period.get(period_key)
                ratio = (format(Decimal(actual) / Decimal(goal), 'f') if goal is not None and Decimal(goal) > 0 and actual is not None else None)
                metrics[key] = {'target': goal, 'actual': actual, 'completion_ratio': ratio,
                    'reason': '未设置整月目标' if goal is None else '整月目标为零，完成率不可计算' if Decimal(goal) == 0 else '当月确认事实不完整' if actual is None else ''}
        return {'month': month, 'cutoff': cutoff, 'target_revision': record['revision'], 'metrics': metrics,
                'completeness': period['completeness'], 'sources': period['sources'], 'source': '截至所选日期的当月累计 / 整月目标；不按天摊派'}

    @staticmethod
    def _crews(station, days, repository):
        mappings = AnalysisConfigurationRepository(repository.connection).mappings(station, days[-1])
        groups, missing_days = {}, []
        with localcontext() as context:
            context.prec = 50
            known = set(repository.financial_days(station, days[-1]))
            for day in days:
                if day not in known:
                    missing_days.append(day)
                    continue
                for order in repository.fuel_orders(repository.day(station, day)):
                    if not is_effective_fuel_payload(order):
                        continue
                    attendant = str(order.get('加油员') or '').strip()
                    matches = [row for row in mappings if row['attendant'] == attendant and row['start_date'] <= day <= (row['end_date'] or '9999-12-31')]
                    matched = len(matches) == 1
                    crew = matches[0]['crew'] if matched else None
                    group = groups.setdefault(crew, {'crew': crew, 'label': crew or '未匹配', 'matched': matched,
                        'order_count': 0, 'order_volume_liters': Decimal(0), 'order_sales_settlement': Decimal(0), 'missing_fields': []})
                    group['order_count'] += 1
                    for field, column in (('order_volume_liters', '油量(升)'), ('order_sales_settlement', '实付金额')):
                        try:
                            raw = order.get(column)
                            value = decimal_text(str(raw) if raw is not None else None, column, optional=True)
                        except ValueError:
                            value = None
                        if value is None:
                            group['missing_fields'].append({'business_date': day, 'order_no': str(order.get('订单号') or ''), 'field': column})
                            group[field] = None
                        elif group[field] is not None:
                            group[field] += Decimal(value)
            for group in groups.values():
                for key in ('order_volume_liters', 'order_sales_settlement'):
                    group[key] = format(group[key], 'f') if group[key] is not None else None
        return {'business_dates': days, 'groups': sorted(groups.values(), key=lambda row: (not row['matched'], row['label'])),
            'completeness': {'complete': not missing_days and not any(group['missing_fields'] for group in groups.values()), 'missing_days': missing_days},
            'mapping_revisions': {row['mapping_id']: row['revision'] for row in mappings},
            'source': '按订单加油员和业务日匹配生效班组；销量为原消费订单量，不分摊泵码量'}

    def monthly_progress(self, station, cutoff):
        cutoff = business_date_text(cutoff)
        days = self.dates(cutoff[:7] + '-01', cutoff)
        with connect() as connection:
            begin_read(connection)
            repository = FinancialFactRepository(connection)
            known = set(repository.financial_days(station, cutoff))
            service = FinancialFactService(lambda: borrow_transaction(connection))
            views = {day: analysis_view(service, repository, station, day) for day in days if day in known}
            return self._target_progress(station, cutoff, self._period(station, days, views, repository), repository)

    def crew_results(self, station, start, end, cutoff=None):
        days = self.dates(start, end)
        cutoff = business_date_text(cutoff or end)
        if end > cutoff:
            raise ValueError('班组区间不能晚于事实截止日。')
        with connect() as connection:
            begin_read(connection)
            return {'station_name': station, 'cutoff': cutoff, **self._crews(station, days, FinancialFactRepository(connection))}

    def overview_from_views(self, station, cutoff, views, repository):
        end = date.fromisoformat(cutoff)
        days = interval((end-timedelta(days=29)).isoformat(), cutoff)
        prior_days = interval((end-timedelta(days=59)).isoformat(), (end-timedelta(days=30)).isoformat())
        year_days = prior_calendar_days(days)
        current = self._period(station, days, views, repository)
        previous = self._period(station, prior_days, views, repository)
        year = self._period(station, year_days, views, repository)
        month = self._period(station, interval(cutoff[:7] + '-01', cutoff), views, repository)
        return {'year_over_year': {'current': current, 'previous': year, 'comparison': comparison(current, year),
                    'completeness': {'complete': current['completeness']['complete'] and year['completeness']['complete']}},
                'month_target': self._target_progress(station, cutoff, month, repository),
                'price_analysis': self._price_effect(current, previous), 'crew_results': self._crews(station, days, repository)}
