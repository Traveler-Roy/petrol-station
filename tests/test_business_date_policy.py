from datetime import date

import pytest

from petrol_station_app.business_date_policy import BusinessDateLockedError, BusinessDatePolicy


def test_today_29_day_boundary_30_days_and_future_are_distinct():
    policy = BusinessDatePolicy(lambda: date(2026, 9, 30))
    policy.validate(['2026-09-30', '2026-09-01'])
    for day, reason in [('2026-08-31', 'outside_30_day_window'), ('2026-10-01', 'future_business_date')]:
        info = policy.permissions(day)
        assert info['can_modify'] is False
        assert info['allowed_from'] == '2026-09-01'
        with pytest.raises(BusinessDateLockedError) as error:
            policy.validate([day, '2026-09-30'])
        assert error.value.status_code == 409
        assert error.value.detail['locked_dates'] == [day]
        assert error.value.detail['read_only_reasons'][day] == reason
        assert set(error.value.detail['affected_dates']) == {day, '2026-09-30'}


def test_same_policy_instance_refreshes_local_date_across_midnight():
    clock = [date(2026, 9, 30)]
    policy = BusinessDatePolicy(lambda: clock[0])
    policy.validate(['2026-09-01'])
    clock[0] = date(2026, 10, 1)
    with pytest.raises(BusinessDateLockedError):
        policy.validate(['2026-09-01'])
    assert policy.permissions('2026-09-01')['allowed_from'] == '2026-09-02'
    policy.validate(['2026-10-01'])


def test_move_checks_old_and_new_dates_as_one_operation():
    policy = BusinessDatePolicy(lambda: date(2026, 9, 30))
    with pytest.raises(BusinessDateLockedError) as error:
        policy.validate(['2026-08-31', '2026-09-30'])
    assert error.value.detail['affected_dates'] == ['2026-08-31', '2026-09-30']


def test_first_history_exception_requires_no_saved_facts_and_never_allows_future():
    import sqlite3
    from petrol_station_app.business_date_policy import BusinessDateImportPolicy
    connection = sqlite3.connect(':memory:')
    connection.executescript('CREATE TABLE business_days(id INTEGER, station_name TEXT, business_date TEXT);')
    for table in ('order_records', 'shift_report_imports', 'manual_supplements', 'shift_sessions', 'customer_references'):
        connection.execute(f'CREATE TABLE {table}(business_day_id INTEGER)')
    connection.execute("INSERT INTO business_days VALUES (1, '甲', '2026-06-25')")
    policy = BusinessDateImportPolicy(BusinessDatePolicy(lambda: date(2026, 9, 30)))
    assert policy.validate(connection, '甲', ['2026-06-25']) == ['2026-06-25']
    connection.execute('INSERT INTO manual_supplements VALUES (1)')
    with pytest.raises(BusinessDateLockedError):
        policy.validate(connection, '甲', ['2026-06-25', '2026-09-30'])
    assert policy.validate(connection, '乙', ['2026-06-25']) == ['2026-06-25']
    with pytest.raises(BusinessDateLockedError):
        policy.validate(connection, '乙', ['2026-10-01'])
