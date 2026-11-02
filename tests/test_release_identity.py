from pathlib import Path
import json
import shutil

import pytest
from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.release_version import read_release_version
from tools.sync_version import sync_version

ROOT = Path(__file__).resolve().parents[1]


def test_single_version_source_matches_installer():
    meta = sync_version(ROOT, check=True)
    assert read_release_version() == meta
    assert meta['version'].split('-')[0] == '.'.join(meta['windows_file_version'].split('.')[:3])


def test_version_bump_requires_installer_sync(tmp_path):
    resource = tmp_path/'src/petrol_station_app/version.json'
    recipe = tmp_path/'installer/PetrolStationApp.iss'
    resource.parent.mkdir(parents=True);recipe.parent.mkdir(parents=True)
    shutil.copy2(ROOT/'installer/PetrolStationApp.iss',recipe)
    current = sync_version(ROOT, check=True)
    major, minor, patch = map(int, current['version'].split('-')[0].split('.'))
    base = f'{major}.{minor}.{patch + 1}'
    meta = dict(version=base+'-beta.1', windows_file_version=base+'.1', channel='beta')
    resource.write_text(json.dumps(meta))
    with pytest.raises(ValueError, match='不一致'):
        sync_version(tmp_path, check=True)
    sync_version(tmp_path)
    assert sync_version(tmp_path, check=True) == meta
    assert read_release_version(resource) == meta


def test_bad_resource_does_not_invent_a_version(tmp_path):
    resource = tmp_path/'version.json'
    assert read_release_version(resource)['version'] is None
    resource.write_text('{invalid')
    assert read_release_version(resource)['version'] is None
    resource.write_text(json.dumps({'version':12,'windows_file_version':'3.1.0.1','channel':'beta'}))
    assert read_release_version(resource)['version'] is None


def test_health_identifies_this_program_without_using_station_data(monkeypatch,tmp_path):
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    with TestClient(app) as client:
        result = client.get('/api/health')
    assert result.status_code == 200
    assert result.json()['version'] == read_release_version()['version']
    assert result.json()['version_channel'] == read_release_version()['channel']
    assert result.json()['build_id']
