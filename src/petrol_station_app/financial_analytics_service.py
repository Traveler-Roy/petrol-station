"""Replace business finance totals with the same confirmed facts as reports.

Customer segmentation still uses identifiable original transactions. Finance
totals have their own completeness and never fall back to those transactions.
"""
from datetime import date, timedelta
from decimal import Decimal, localcontext, ROUND_HALF_UP
from copy import deepcopy

from .database import begin_read, borrow_transaction, connect
from .financial_fact_service import FinancialFactService
from .analysis_confirmation import analysis_view, period_completeness
from .financial_rules import TARGET_FINANCIAL_RULE_VERSION
from .confirmed_report_models import total, difference
from .financial_display import available_view, available_total


FIELDS = {'fuel_paid_amount': 'fuel_settlement', 'fuel_gross_amount': 'fuel_receivable',
          'volume_liters': 'net_liters', 'paid_amount': 'sales_settlement', 'store_amount': 'non_oil_settlement',
          'recharge_amount': 'recharge_principal', 'discount_amount': 'discount',
          'net_cash_inflow': 'net_cash_inflow', 'recharge_bonus': 'recharge_bonus', 'actual_refunds': 'actual_refunds',
          'member_consumption': 'member_consumption', 'unexplained_difference': 'unexplained_difference'}


def divide(value, denominator):
    if value is None or not denominator:
        return None
    with localcontext() as context:
        context.prec = 50
        return format((Decimal(value) / Decimal(denominator)).quantize(Decimal('.01'), rounding=ROUND_HALF_UP), 'f')


def interval(start, end):
    cursor, stop = date.fromisoformat(start), date.fromisoformat(end)
    days = []
    while cursor <= stop:
        days.append(cursor.isoformat())
        cursor += timedelta(days=1)
    return days


def comparison(current, previous):
    result = {}
    for key in (*FIELDS, 'fuel_order_count'):
        first, second = current.get(key), previous.get(key)
        change = difference(first, second)
        ratio = None
        state = 'unavailable'
        if change is not None:
            if Decimal(second) == 0:
                state = 'new' if Decimal(first) > 0 else 'zero_base'
            else:
                state = 'comparable'
                with localcontext() as context:
                    context.prec = 50
                    ratio = format((Decimal(change) / Decimal(second)).quantize(Decimal('.0001'), rounding=ROUND_HALF_UP), 'f')
        result[key] = {'recent': first, 'previous': second, 'absolute_change': change,
                       'relative_change': ratio, 'status': state, 'reason': '缺少确认事实或业务日' if state == 'unavailable' else ''}
    return result


class FinancialAnalyticsService:
    def read_inputs(self, station, cutoff, current):
        from .financial_fact_repository import FinancialFactRepository
        from .operational_analysis_service import OperationalAnalysisService
        with connect() as connection:
            begin_read(connection)
            repository = FinancialFactRepository(connection)
            days = repository.financial_days(station, cutoff)
            service = FinancialFactService(lambda: borrow_transaction(connection))
            views = {day: available_view(analysis_view(service, repository, station, day)) for day in days}
            payment_counts = {}
            if current in views:
                from .source_payment_channels import effective_order
                from .sales_channel_bindings import SalesChannelBindings, order_binding_key
                records = repository.sales_orders(repository.day(station, current))
                bindings = SalesChannelBindings(repository).resolve(
                    station, current, views[current]['data'], records)['bindings']
                for record in records:
                    order = record['data']
                    if not effective_order(record['order_type'], order):
                        continue
                    identifier = bindings[order_binding_key(record)]['channel_id']
                    payment_counts[identifier] = payment_counts.get(identifier, 0) + 1
            operations = OperationalAnalysisService().overview_from_views(station, cutoff, views, repository)
        return views, payment_counts, operations

    def apply(self, payload, finance_inputs):
        cutoff = payload['data_quality']['cutoff']
        views, payment_counts, operations = finance_inputs
        payload['order_finance_reference'] = deepcopy({key: payload.get(key) for key in (
            'current_day_summary', 'recent_summary', 'rolling_30_summary', 'daily_series_30', 'monthly_series', 'fact_breakdowns')})
        def aggregate(expected_days, base):
            selected = [views[day] for day in expected_days if day in views]
            missing_days = [day for day in expected_days if day not in views]
            completeness = period_completeness(expected_days, selected, missing_days)
            result = dict(base or {})
            for key, metric_key in FIELDS.items():
                result[key] = available_total(selected, metric_key)
            result['average_ticket'] = divide(result['fuel_paid_amount'], result.get('fuel_order_count'))
            result['average_volume_per_order'] = divide(result['volume_liters'], result.get('fuel_order_count'))
            known_days = {
                key: sum(view['settlement']['metrics'][FIELDS[key]]['value'] is not None for view in selected)
                for key in ('paid_amount', 'volume_liters')
            }
            result['average_paid_per_business_day'] = divide(result['paid_amount'], known_days['paid_amount'])
            result['average_volume_per_business_day'] = divide(result['volume_liters'], known_days['volume_liters'])
            result['average_basis_days'] = known_days
            result['financial_rule_version'] = TARGET_FINANCIAL_RULE_VERSION
            result['completeness'] = {**completeness,
                'sources': {view['business_date']: {'financial_revision': view['revision'], 'source_revision': view['source_revision']}
                            for view in selected}, 'expected_days': expected_days}
            result['metrics'] = {}
            for key, metric in FIELDS.items():
                verified = (bool(selected) and not missing_days and not completeness['unconfirmed_days']
                            and all(v['settlement']['metrics'][metric]['status'] == 'confirmed' for v in selected))
                result['metrics'][key] = {'value': result[key], 'missing': result[key] is None,
                    'status': 'missing' if result[key] is None else 'confirmed' if verified else 'reference',
                    'source': '已有资料小计；缺日和核对状态见完整性提示'}
            return result
        current = payload.get('current_business_date')
        payload['current_day_summary'] = aggregate([current] if current else [], payload.get('current_day_summary'))
        for summary_key, dates_key in (('recent_summary', 'recent_dates'), ('previous_summary', 'previous_dates')):
            selected_dates = payload['data_quality'].get(dates_key, [])
            payload[summary_key] = aggregate(selected_dates, payload.get(summary_key))
        end = date.fromisoformat(cutoff)
        for summary_key, start, stop in (
            ('rolling_30_summary', end-timedelta(days=29), end),
            ('previous_30_summary', end-timedelta(days=59), end-timedelta(days=30))):
            payload[summary_key] = aggregate(interval(start.isoformat(), stop.isoformat()), payload.get(summary_key))
        payload['comparison'] = comparison(payload['recent_summary'], payload['previous_summary'])
        payload['rolling_30_comparison'] = comparison(payload['rolling_30_summary'], payload['previous_30_summary'])
        for key, dates in (('daily_series', payload['data_quality'].get('recent_dates', [])),
                           ('daily_series_30', payload['rolling_30_summary']['completeness']['sources'])):
            original = {row['business_date']: row for row in payload.get(key, [])}
            payload[key] = [{'business_date': day, **aggregate([day], original.get(day))} for day in dates]
        for row in payload.get('monthly_series', []):
            month = row.get('month')
            if not month:
                continue
            start = date.fromisoformat(month + '-01')
            next_month = date(start.year + (start.month == 12), start.month % 12 + 1, 1)
            stop = min(end, next_month-timedelta(days=1))
            row.update(aggregate(interval(start.isoformat(), stop.isoformat()), row))
        if current and current in views:
            view = views[current]
            original = payload['order_finance_reference']['fact_breakdowns'].get('oil', [])
            counts = {row['name']: row.get('orders') for row in original}
            payload['fact_breakdowns'] = {'oil': [
                {'name': oil, 'volume_liters': values['net_liters'], 'receivable_amount': values['fuel_receivable'],
                 'paid_amount': None, 'orders': counts.get(oil), 'source': '确认泵码净量；渠道结算不分摊到油品'}
                for oil, values in view['settlement']['oil_metrics'].items()],
                'payment': [{'channel_id': channel['channel_id'], 'name': channel['label'],
                             'paid_amount': total(values[field]['value'] for field in ('fuel_sales', 'non_oil_sales') if values[field]['value'] is not None) if values else None,
                             'orders': payment_counts.get(channel['channel_id'], 0),
                             'orders_source': '有效油品与非油品原订单笔数，按确认时绑定的稳定渠道编号；缺历史映射归其他／待核对；不含充值和独立退款事件',
                             'source': '已填渠道销售小计，不含充值与退款；缺项见完整性提示'}
                            for channel in view['channels']
                            for values in [view['settlement']['channel_metrics'].get(channel['channel_id'])]
                            if values or payment_counts.get(channel['channel_id'])]}
        else:
            payload['fact_breakdowns'] = {'oil': [], 'payment': []}
        # Existing finance insights were generated from the order reference.
        payload['insights'] = []
        payload['financial_rule_version'] = TARGET_FINANCIAL_RULE_VERSION
        payload['data_quality']['financial_completeness'] = payload['current_day_summary']['completeness']
        payload['operations'] = operations
        return payload
