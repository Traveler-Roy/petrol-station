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


class BusinessDateFactsRepository:
    """Determine whether a date already has durable business facts."""
    def __init__(self, connection):
        self.connection = connection
        self.tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def has_facts(self, station_name, business_date):
        for table in ('order_records', 'shift_report_imports', 'manual_supplements', 'shift_sessions', 'customer_references'):
            if table not in self.tables:
                continue
            if self.connection.execute(
                f'SELECT 1 FROM {table} f JOIN business_days d ON d.id = f.business_day_id '
                'WHERE d.station_name = ? AND d.business_date = ? LIMIT 1',
                (station_name, business_date)).fetchone():
                return True
        for table in ('financial_day_facts', 'refund_events'):
            if table in self.tables and self.connection.execute(
                f'SELECT 1 FROM {table} f JOIN business_days d ON d.id=f.business_day_id '
                'WHERE d.station_name=? AND d.business_date=? LIMIT 1', (station_name,business_date)).fetchone():
                return True
        return False

    def has_shift_report(self, station_name, business_date):
        return self.connection.execute(
            'SELECT 1 FROM shift_report_imports s JOIN business_days d ON d.id=s.business_day_id '
            'WHERE d.station_name=? AND d.business_date=? LIMIT 1',
            (station_name, business_date)).fetchone() is not None


class BusinessDateImportPolicy:
    def __init__(self, policy=None):
        self.policy = policy or BusinessDatePolicy()

    def validate(self, connection, station_name, business_dates):
        """Only the atomic batch coordinator may grant first-history exceptions."""
        repository = BusinessDateFactsRepository(connection)
        dates = sorted(set(business_dates))
        exceptions = []
        existing_or_future = []
        for business_date in dates:
            info = self.policy.permissions(business_date, connection=connection)
            if info['read_only_reason'] == 'outside_30_day_window' and not repository.has_facts(station_name, business_date):
                exceptions.append(business_date)
            else:
                existing_or_future.append(business_date)
        self.policy.validate(existing_or_future, connection=connection)
        return exceptions


from contextvars import ContextVar

_INITIAL_IMPORT = ContextVar('petrol_initial_import_dates', default=None)


def bind_initial_import(connection, station_name, business_dates):
    """Internal coordinator grant; never populated from a request flag."""
    return _INITIAL_IMPORT.set((connection, station_name, frozenset(business_dates)))


def reset_initial_import(token):
    _INITIAL_IMPORT.reset(token)


def assert_business_dates_writable(connection, station_name, business_dates, *, allow_initial=False):
    from .database import begin_immediate
    if not connection.in_transaction:
        begin_immediate(connection)
    policy = BusinessDatePolicy()
    initial = _INITIAL_IMPORT.get()
    borrowed = getattr(connection, 'scope', None)
    raw = borrowed.connection if borrowed is not None else connection
    allowed = initial[2] if initial and initial[0] is raw and initial[1] == station_name else frozenset()
    repository = BusinessDateFactsRepository(connection)
    protected = []
    for business_date in sorted(set(business_dates)):
        info = policy.permissions(business_date, connection=connection)
        if info['read_only_reason'] == 'outside_30_day_window' and (
            business_date in allowed or (allow_initial and not repository.has_facts(station_name, business_date))
        ):
            continue
        protected.append(business_date)
    policy.validate(protected, connection=connection)
