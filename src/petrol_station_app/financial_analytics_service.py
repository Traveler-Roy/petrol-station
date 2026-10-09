"""Replace business finance totals with the same confirmed facts as reports.

Customer segmentation still uses identifiable original transactions. Finance
totals have their own completeness and never fall back to those transactions.
"""
from datetime import date, timedelta
from decimal import Decimal, localcontext, ROUND_HALF_UP
from copy import deepcopy

from .database import begin_read, borrow_transaction, connect
from .financial_fact_service import FinancialFactService
from .financial_rules import TARGET_FINANCIAL_RULE_VERSION
from .confirmed_report_models import total, difference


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
    def apply(self, station, payload):
        cutoff = payload['data_quality']['cutoff']
        rows = payload.get('daily_series_30', []) + payload.get('daily_series', [])
        days = set(payload['data_quality'].get('recent_dates', []) + payload['data_quality'].get('previous_dates', [])
                   + payload.get('rolling_30_business_dates', []))
        days.update(row['business_date'] for row in rows)
        days.update(day for day in payload['data_quality'].get('customer_business_dates', []) if day <= cutoff)
        # Include the prior 30-day comparison even when outside this calendar year.
        from .financial_fact_repository import FinancialFactRepository
        from .operational_analysis_service import OperationalAnalysisService
        with connect() as connection:
            begin_read(connection)
            repository = FinancialFactRepository(connection)
            days.update(repository.financial_days(station, cutoff))
            service = FinancialFactService(lambda: borrow_transaction(connection))
            views = {day: service.view(station, day) for day in sorted(days) if day <= cutoff}
            current = payload.get('current_business_date')
            payment_counts = {}
            if current in views:
                from .order_status import is_effective_fuel_payload
                channels = views[current]['channels']
                for record in repository.sales_orders(repository.day(station, current)):
                    order = record['data']
                    # Store exports do not require a status column; explicit cancellations still exclude the order.
                    if (record['order_type'] == 'fuel' or '订单状态' in order) and not is_effective_fuel_payload(order):
                        continue
                    name = str(order.get('支付方式') or '')
                    # Historical orders still belong to disabled channels. Active-only matching
                    # is reserved for admitting new transactions (FinancialFactService.map_channel).
                    matches = [channel for channel in channels
                               if any(keyword in name for keyword in channel['keywords'])]
                    identifier = matches[0]['channel_id'] if len(matches) == 1 else 'other'
                    payment_counts[identifier] = payment_counts.get(identifier, 0) + 1
            operations = OperationalAnalysisService().overview_from_views(station, cutoff, views, repository)
        payload['order_finance_reference'] = deepcopy({key: payload.get(key) for key in (
            'current_day_summary', 'recent_summary', 'rolling_30_summary', 'daily_series_30', 'monthly_series', 'fact_breakdowns')})
        def aggregate(expected_days, base):
            selected = [views[day] for day in expected_days if day in views]
            missing_days = [day for day in expected_days if day not in views]
            unavailable = [view['business_date'] for view in selected if not view['settlement']['can_generate']]
            result = dict(base or {})
            for key, metric_key in FIELDS.items():
                result[key] = total(view['settlement']['metrics'][metric_key]['value'] for view in selected) if not missing_days else None
            result['average_ticket'] = divide(result['fuel_paid_amount'], result.get('fuel_order_count'))
            result['average_volume_per_order'] = divide(result['volume_liters'], result.get('fuel_order_count'))
            result['average_paid_per_business_day'] = divide(result['paid_amount'], len(expected_days))
            result['average_volume_per_business_day'] = divide(result['volume_liters'], len(expected_days))
            result['financial_rule_version'] = TARGET_FINANCIAL_RULE_VERSION
            result['completeness'] = {'complete': bool(expected_days) and not missing_days and not unavailable,
                'missing_days': missing_days, 'unconfirmed_days': unavailable,
                'sources': {view['business_date']: {'financial_revision': view['revision'], 'source_revision': view['source_revision']}
                            for view in selected}, 'expected_days': expected_days}
            result['metrics'] = {key: {'value': result[key], 'missing': result[key] is None,
                'status': 'confirmed' if result[key] is not None else 'missing', 'source': '确认财务服务'} for key in FIELDS}
            return result
        current = payload.get('current_business_date')
        payload['current_day_summary'] = aggregate([current] if current else [], payload.get('current_day_summary'))
        for summary_key, dates_key in (('recent_summary', 'recent_dates'), ('previous_summary', 'previous_dates')):
            selected_dates = payload['data_quality'].get(dates_key, [])
            expected = interval(selected_dates[0], selected_dates[-1]) if selected_dates else []
            payload[summary_key] = aggregate(expected, payload.get(summary_key))
        end = date.fromisoformat(cutoff)
        for summary_key, start, stop in (
            ('rolling_30_summary', end-timedelta(days=29), end),
            ('previous_30_summary', end-timedelta(days=59), end-timedelta(days=30))):
            payload[summary_key] = aggregate(interval(start.isoformat(), stop.isoformat()), payload.get(summary_key))
        payload['comparison'] = comparison(payload['recent_summary'], payload['previous_summary'])
        payload['rolling_30_comparison'] = comparison(payload['rolling_30_summary'], payload['previous_30_summary'])
        for key in ('daily_series', 'daily_series_30'):
            payload[key] = [{'business_date': row['business_date'], **aggregate([row['business_date']], row)} for row in payload.get(key, [])]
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
                             'paid_amount': total(values[field]['value'] for field in ('fuel_sales', 'non_oil_sales')) if values else None,
                             'orders': payment_counts.get(channel['channel_id'], 0),
                             'orders_source': '有效油品与非油品原订单笔数，按渠道关键词匹配；不含充值和独立退款事件',
                             'source': '确认渠道销售结算，不含充值与退款'}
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
