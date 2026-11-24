from datetime import date

import pytest

from petrol_station_app.business_date_policy import BusinessDateLockedError, BusinessDatePolicy


def test_today_and_old_dates_are_writable_only_future_is_locked():
    policy = BusinessDatePolicy(lambda: date(2026, 9, 30))
    for day in ['2026-09-30', '2026-09-01', '2026-08-31', '2025-01-01']:
        assert policy.permissions(day)['can_modify']
        policy.validate([day])
    future = '2026-10-01'
    assert not policy.permissions(future)['can_modify']
    with pytest.raises(BusinessDateLockedError) as error:
        policy.validate([future, '2026-09-30'])
    assert error.value.status_code == 409
    assert error.value.detail['locked_dates'] == [future]
    assert error.value.detail['read_only_reasons'][future] == 'future_business_date'
    assert set(error.value.detail['affected_dates']) == {future, '2026-09-30'}


def test_same_policy_instance_refreshes_local_date_across_midnight():
    clock = [date(2026, 9, 30)]
    policy = BusinessDatePolicy(lambda: clock[0])
    with pytest.raises(BusinessDateLockedError):
        policy.validate(['2026-10-01'])
    clock[0] = date(2026, 10, 1)
    policy.validate(['2025-01-01', '2026-10-01'])
    assert policy.permissions('2025-01-01')['allowed_to'] == '2026-10-01'
