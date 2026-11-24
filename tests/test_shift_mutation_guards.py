from datetime import date
from urllib.parse import quote

import pytest

from petrol_station_app import database, paths
from petrol_station_app.app import app
from petrol_station_app.business_date_policy import BusinessDatePolicy, BusinessDateLockedError
from petrol_station_app.revision_service import RevisionConflictError, RevisionService
from petrol_station_app.shift_query_service import ShiftQueryService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService
from station_client import StationAwareTestClient


@pytest.fixture
def station(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, 'runtime_dir', lambda: tmp_path / 'runtime')
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 10, 9))))
    database.ensure_runtime_dirs()
    name = '交接班保护合成站'
    StationSettingsService().ensure_station(name)
    return name


def test_direct_shift_writes_require_strict_revision_and_repair_reason(station):
    client = StationAwareTestClient(app)
    headers = {'X-Station': quote(station, safe='')}
    url = '/api/shifts/2026-10-08/draft'
    for invalid in (None, True, '0', -1):
        body = {'payload': {'cash_actual': 0}}
        if invalid is not None:
            body['expected_revision'] = invalid
        assert client.put(url, headers=headers, json=body).status_code == 422
    first = client.put(url, headers=headers, json={'payload': {'cash_actual': 0}, 'expected_revision': 0})
    assert first.status_code == 200
    missing = client.put(url, headers=headers, json={'payload': {'cash_actual': 50}, 'expected_revision': 1})
    assert missing.status_code == 409
    assert client.get(url[:-6], headers=headers).json()['cash_actual'] == 0
    assert client.put(url, headers=headers, json={'payload': {'cash_actual': 50},
        'expected_revision': 1, 'reason': '核对现金凭证后修订'}).status_code == 200
    stale = client.put(url, headers=headers, json={'payload': {'cash_actual': 999},
        'expected_revision': 1, 'reason': '旧标签尝试保存'})
    assert stale.status_code == 409
    assert stale.json()['detail']['current_value']['cash_actual'] == 50
    audit = RevisionService().fact_history(station, '2026-10-08')[0]
    assert audit['data']['before']['cash_actual'] == 0
    assert audit['data']['after']['cash_actual'] == 50
    assert audit['reason'] == '核对现金凭证后修订'


def test_partial_draft_preserves_other_facts_and_return_checks_date(station, monkeypatch):
    service = ShiftWorkflowService()
    first = service.save_draft('2026-10-08', {'shift_start': '08:00', 'shift_end': '20:00', 'cash_actual': 0,
        'gun_rows': [{'gun_no': 1, 'oil': '92#', 'start_meter': 100, 'end_meter': 120,
                      'returned_liters': 1, 'note': '原核对备注'}]}, station, 0)
    second = service.save_draft('2026-10-08', {'gun_rows': [{'gun_no': 1, 'end_meter': 125}],
        'tank_rows': [{'tank_no': 2, 'oil': '92#', 'opening_liters': 50}]}, station, first['revision'], reason='只修订交班字码及库存')
    assert (second['shift_start'], second['shift_end'], second['cash_actual']) == ('08:00', '20:00', 0)
    assert (second['gun_rows'][0]['returned_liters'], second['gun_rows'][0]['note']) == (1, '原核对备注')
    with pytest.raises(RevisionConflictError) as stale:
        service.save_draft('2026-10-08', {}, station, first['revision'], reason='旧窗口')
    assert stale.value.current_value == second
    handover = service.save_handover('2026-10-08', second, station, second['revision'], reason='核对后提交交班')
    takeover = service.confirm_takeover('2026-10-08', {'gun_numbers': [1], 'takeover_leader': '合成人',
        'takeover_employee_id': 'S-1'}, station, handover['revision'], reason='逐枪复核接班')
    with pytest.raises(ValueError, match='先退回'):
        service.save_handover('2026-10-08', second, station, takeover['revision'], reason='绕过退回')
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 10, 7))))
    with pytest.raises(BusinessDateLockedError):
        service.return_handover('2026-10-08', {'gun_numbers': [1], 'return_reason': '锁定后退回'}, station, takeover['revision'])
    assert ShiftQueryService().for_business_day('2026-10-08', station, 'shift')['status'] == 'confirmed'
