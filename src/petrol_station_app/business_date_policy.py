"""Local-calendar mutation policy, recalculated for every validation call."""
from __future__ import annotations

from datetime import date
from typing import Callable, Iterable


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
        allowed = day <= today
        return {
            'business_date': day.isoformat(), 'can_modify': allowed,
            'allowed_to': today.isoformat(),
            'read_only_reason': '' if allowed else 'future_business_date',
        }

    def validate(self, business_dates: Iterable[str], *, connection=None):
        # One consistent local date for every date in the same operation. A
        # later operation, including one using this same instance, reads again.
        today = self.today()
        dates = sorted({date.fromisoformat(value) for value in business_dates})
        locked = [day for day in dates if day > today]
        if locked:
            raise BusinessDateLockedError({
                'code': 'business_date_read_only', 'message': '未来业务日只读，无法保存修改。',
                'affected_dates': [day.isoformat() for day in dates],
                'locked_dates': [day.isoformat() for day in locked],
                'allowed_to': today.isoformat(),
                'read_only_reasons': {day.isoformat(): 'future_business_date' for day in locked},
            })


def assert_business_dates_writable(connection, station_name, business_dates):
    from .database import begin_immediate
    if not connection.in_transaction:
        begin_immediate(connection)
    BusinessDatePolicy().validate(business_dates, connection=connection)
