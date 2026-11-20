"""Local-calendar mutation policy, recalculated for every validation call."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable, Iterable
from .history_protection_repository import protection_snapshot


class BusinessDateLockedError(RuntimeError):
    status_code = 409

    def __init__(self, detail):
        self.detail = detail
        super().__init__(detail['message'])


class BusinessDatePolicy:
    def __init__(self, today: Callable[[], date] | None = None):
        self.today = today or date.today

    def permissions(self, business_date: str, *, connection=None):
        day = date.fromisoformat(business_date)
        today = self.today()
        protection = protection_snapshot(connection)
        start = today - timedelta(days=29) if protection['enabled'] else date.min
        allowed = start <= day <= today
        return {
            'business_date': day.isoformat(), 'can_modify': allowed,
            'allowed_from': start.isoformat(), 'allowed_to': today.isoformat(),
            'protection_enabled': protection['enabled'], 'protection_revision': protection['revision'],
            'read_only_reason': '' if allowed else ('future_business_date' if day > today else 'outside_30_day_window'),
        }

    def validate(self, business_dates: Iterable[str], *, connection=None):
        # One consistent local date for every date in the same operation. A
        # later operation, including one using this same instance, reads again.
        today = self.today()
        protection = protection_snapshot(connection)
        start = today - timedelta(days=29) if protection['enabled'] else date.min
        dates = sorted({date.fromisoformat(value) for value in business_dates})
        locked = [day for day in dates if not start <= day <= today]
        if locked:
            raise BusinessDateLockedError({
                'code': 'business_date_read_only', 'message': '业务日期只读，无法修改；查询、下载与按既有事实重新生成不受影响。',
                'affected_dates': [day.isoformat() for day in dates],
                'locked_dates': [day.isoformat() for day in locked],
                'allowed_from': start.isoformat(), 'allowed_to': today.isoformat(),
                'read_only_reasons': {day.isoformat(): 'future_business_date' if day > today else 'outside_30_day_window' for day in locked},
            })


def assert_business_dates_writable(connection, station_name, business_dates):
    from .database import begin_immediate
    if not connection.in_transaction:
        begin_immediate(connection)
    BusinessDatePolicy().validate(business_dates, connection=connection)
