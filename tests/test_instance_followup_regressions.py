from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app import paths
from petrol_station_app.station_settings_service import StationSettingsService
from test_analytics_v2_api import activate, seed_station
from test_packaging import _HealthResponse


@pytest.mark.parametrize('identity', [None, 'different-data-directory'])
def test_launcher_rejects_same_build_without_matching_data_identity(monkeypatch, identity):
    import json
    import desktop_launcher
    payload = {'build_id': desktop_launcher.BUILD_ID}
    if identity is not None:
        payload['data_instance_id'] = identity
    monkeypatch.setattr(desktop_launcher, 'urlopen', lambda *a, **kw: _HealthResponse(json.dumps(payload).encode()))
    assert not desktop_launcher.server_ready('http://127.0.0.1:23000')
    monkeypatch.setattr(desktop_launcher, 'port_available', lambda port: port == 23001)
    assert desktop_launcher.select_server_port(23000, max_ports=2) == (23001, False)


@pytest.mark.parametrize('day', ['2026-06-25', '2026-07-28'])
def test_current_followups_visible_with_historical_consumption_cutoff(tmp_path, monkeypatch, day):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'isolated'))
    station, other, customer = '跟进隔离甲', '跟进隔离乙', '同号客户'
    original = activate(station)
    try:
        for name in [station, other]:
            StationSettingsService().ensure_station(name)
            seed_station(tmp_path, name, [(day, [{'customer_id': customer, 'amount': 100}], 'confirmed'),
                ('2026-10-01', [{'customer_id': customer, 'amount': 900}], 'confirmed')])
        client = TestClient(app)
        headers = {'X-Station': quote(station, safe='')}
        endpoint = '/api/analytics/customers/' + quote(customer, safe='')
        detail_url = endpoint + '?cutoff=' + day
        before = client.get(detail_url, headers=headers).json()
        assert before['fuel_paid_amount'] == 100 and before['orders'] == 1
        assert before['followups'] == []
        for index, action in enumerate(['followup', 'reminder', 'postpone'], start=1):
            note = day + '今天保存的' + action
            created = client.post(endpoint + '/followups', headers=headers,
                json={'action_type': action, 'note': note, 'reminder_at': '2026-12-01T10:00' if action == 'reminder' else ''})
            assert created.status_code == 200, created.text
            after = client.get(detail_url, headers=headers).json()
            assert len(after['followups']) == index
            assert after['followups'][0]['note'] == note
            assert after['followups'][0]['created_at'][:10] > day
            assert {k:v for k,v in after.items() if k != 'followups'} == {k:v for k,v in before.items() if k != 'followups'}
            listing = client.get('/api/analytics/customers', headers=headers, params={'cutoff':day,'followup_state':action}).json()
            assert [row['customer_id'] for row in listing['items']] == [customer]
            assert listing['items'][0]['followup_state'] == action
            assert listing['items'][0]['followup_updated_at'] == created.json()['item']['created_at']
            assert client.get('/api/analytics/customers', headers=headers, params={'cutoff':day,'followup_state':'untracked'}).json()['total'] == 0
            other_headers = {'X-Station': quote(other, safe='')}
            assert client.get(detail_url, headers=other_headers).json()['followups'] == []
            assert client.get('/api/analytics/customers', headers=other_headers, params={'cutoff':day,'followup_state':'untracked'}).json()['total'] == 1
    finally:
        StationSettingsService().save(original)


def test_data_instance_identity_is_stable_for_alias_and_different_for_copy(tmp_path, monkeypatch):
    original = tmp_path / 'first'
    original.mkdir()
    alias = tmp_path / 'alias'
    alias.symlink_to(original, target_is_directory=True)
    monkeypatch.setenv('PETROL_STATION_HOME', str(original))
    identity = paths.data_instance_id()
    monkeypatch.setenv('PETROL_STATION_HOME', str(alias))
    assert paths.data_instance_id() == identity
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'second'))
    assert paths.data_instance_id() != identity
    assert not (tmp_path / 'second').exists()


def test_health_and_launcher_agree_on_data_home(tmp_path, monkeypatch):
    import json
    import desktop_launcher
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'health-home'))
    with TestClient(app) as client:
        payload = client.get('/api/health').json()
    assert payload['data_instance_id'] == paths.data_instance_id()
    monkeypatch.setattr(desktop_launcher, 'urlopen', lambda *a, **kw: _HealthResponse(json.dumps(payload).encode()))
    assert desktop_launcher.server_ready('http://127.0.0.1:23000')
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'other-home'))
    assert not desktop_launcher.server_ready('http://127.0.0.1:23000')


def test_browser_waits_for_own_data_home(monkeypatch, tmp_path):
    import json
    import desktop_launcher
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path / 'own-home'))
    own = {'build_id': desktop_launcher.BUILD_ID, 'data_instance_id': paths.data_instance_id()}
    replies = iter([dict(own, data_instance_id='other-home'), own])
    monkeypatch.setattr(desktop_launcher, 'urlopen', lambda *a, **kw: _HealthResponse(json.dumps(next(replies)).encode()))
    monkeypatch.setattr(desktop_launcher.time, 'sleep', lambda _: None)
    opened = []
    monkeypatch.setattr(desktop_launcher.webbrowser, 'open', opened.append)
    desktop_launcher.open_browser_when_ready('http://127.0.0.1:23000')
    assert opened == [desktop_launcher.browser_entry_url('http://127.0.0.1:23000')]
