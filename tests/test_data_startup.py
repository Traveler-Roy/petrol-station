"""Upgrade-copy matrix. All mutations use synthetic isolated homes."""
import json
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, paths, migrations
from petrol_station_app.app import app
from petrol_station_app import data_lifecycle as lifecycle
from petrol_station_app.dataset_repository import DATASET_APPLICATION_ID
from petrol_station_app.backup_service import validate_full_backup
from petrol_station_app.desktop_instance import DesktopInstance


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv('PETROL_STATION_HOME', str(tmp_path))
    return tmp_path


def seed(home, old=False):
    database.ensure_runtime_dirs()
    path = paths.database_path()
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE test_evidence(value TEXT)')
        conn.execute("INSERT INTO test_evidence VALUES ('keep this')")
        if old:
            conn.execute('PRAGMA application_id=0')
    return path


def upgrade_state(home):
    path = seed(home)
    with sqlite3.connect(path) as conn:
        conn.execute('DELETE FROM schema_migrations WHERE version=?', (migrations.CURRENT_SCHEMA_VERSION,))
    return path


def test_fresh_initialize_and_restart_reuses_database(home):
    assert lifecycle.prepare_startup()['state'] == 'ready'
    path = paths.database_path()
    with sqlite3.connect(path) as conn:
        assert conn.execute('PRAGMA application_id').fetchone()[0] == DATASET_APPLICATION_ID
    before = path.read_bytes()
    database.invalidate_database_initialization()
    assert lifecycle.prepare_startup()['state'] == 'ready'
    assert path.read_bytes() == before
    assert not (home / 'active-dataset.json').exists()


def test_old_current_schema_is_blocked_without_modification(home):
    path = seed(home, old=True)
    before = path.read_bytes()
    assert lifecycle.startup_status()['state'] == 'legacy'
    with pytest.raises(lifecycle.DataActionRequired, match='旧测试'):
        database.connect()
    assert path.read_bytes() == before


def test_interrupted_empty_sqlite_creation_can_initialize(home):
    path = paths.database_path(); path.parent.mkdir(parents=True)
    sqlite3.connect(path).close()
    assert lifecycle.prepare_startup()['state'] == 'ready'


def test_analytics_cache_is_partitioned_by_dataset_even_with_equal_revisions(home, monkeypatch):
    from petrol_station_app import analytics_cache
    analytics_cache.clear_cache()
    monkeypatch.setattr(analytics_cache, 'revision_signature', lambda station: (1,2,3))
    with paths.isolated_data_home(home/'first'):
        first=analytics_cache.load_analytics_v2('同名站','2026-11-05',lambda *_:{'value':'old'})
    with paths.isolated_data_home(home/'second'):
        second=analytics_cache.load_analytics_v2('同名站','2026-11-05',lambda *_:{'value':'new'})
    assert first['value']=='old' and second['value']=='new'


def test_reset_archives_and_switches_home_without_migrating_old(home):
    path = seed(home, old=True)
    original = path.read_bytes()
    source = paths.uploads_dir() / 'retained.xlsx'
    source.write_bytes(b'original source')
    old_lock = DesktopInstance('build-test', 19001)
    assert old_lock.acquire()
    state = lifecycle.startup_status()
    result = lifecycle.prepare_startup()
    assert result['state'] == 'ready'
    assert paths.database_path() != path
    assert path.read_bytes() == original
    backup = Path(result['archive'])
    assert validate_full_backup(backup)['valid']
    assert validate_full_backup(backup)['manifest']['purpose'] == 'before-new-test-dataset'
    assert (backup / 'runtime/uploads/retained.xlsx').read_bytes() == source.read_bytes()
    with sqlite3.connect(paths.database_path()) as conn:
        assert conn.execute('SELECT COUNT(*) FROM order_records').fetchone()[0] == 0
        assert not conn.execute("SELECT name FROM sqlite_master WHERE name='test_evidence'").fetchall()
    new_lock = DesktopInstance('build-test', 19001)
    try:
        assert not new_lock.acquire()  # selector does not create a second instance
    finally:
        new_lock.close(); old_lock.close()
    selected = paths.database_path()
    database.invalidate_database_initialization()
    assert lifecycle.prepare_startup()['state'] == 'ready'
    assert paths.database_path() == selected
    with pytest.raises(lifecycle.DataActionRequired):
        lifecycle.perform_startup_action('new-test', state['token'])
    assert len(list((home / 'datasets').iterdir())) == 1


@pytest.mark.parametrize('failure', ['backup', 'initialize', 'publish'])
def test_reset_failure_leaves_original_selected_and_recoverable(home, monkeypatch, failure):
    from petrol_station_app import backup_service
    path = seed(home, old=True); before = path.read_bytes()
    def fail(*args, **kwargs):
        raise OSError('injected transition failure')
    if failure == 'backup':
        monkeypatch.setattr(backup_service, 'create_pre_upgrade_backup', fail)
    elif failure == 'initialize':
        monkeypatch.setattr(database, 'ensure_runtime_dirs', fail)
    else:
        original_replace = lifecycle.os.replace
        def replace(source, target):
            if Path(target).name == 'active-dataset.json': fail()
            return original_replace(source, target)
        monkeypatch.setattr(lifecycle.os, 'replace', replace)
    with pytest.raises(OSError):
        lifecycle.prepare_startup()
    assert paths.database_path() == path
    assert path.read_bytes() == before
    assert not (home / 'active-dataset.json').exists()


def test_startup_upgrades_and_retains_facts(home):
    path = upgrade_state(home); before = path.read_bytes()
    assert lifecycle.startup_status()['state'] == 'upgrade'
    assert path.read_bytes() == before
    with pytest.raises(lifecycle.DataActionRequired): database.connect()
    result = lifecycle.prepare_startup()
    assert result['state'] == 'ready'
    with sqlite3.connect(path) as conn:
        assert conn.execute('SELECT value FROM test_evidence').fetchone()[0] == 'keep this'
    backup = next((paths.backups_dir() / 'full').glob('pre_upgrade_*'))
    assert validate_full_backup(backup)['schema_version'] == migrations.CURRENT_SCHEMA_VERSION - 1
    assert not (home / 'active-dataset.json').exists()


def test_failed_upgrade_preserves_original(home, monkeypatch):
    path = upgrade_state(home); before = path.read_bytes()
    monkeypatch.setattr(migrations, 'MIGRATIONS', [(migrations.CURRENT_SCHEMA_VERSION, 'injected', 'INSERT INTO absent VALUES(1)')])
    with pytest.raises(migrations.MigrationError):
        lifecycle.prepare_startup()
    assert path.read_bytes() == before
    assert lifecycle.startup_status()['state'] == 'upgrade'


def test_newer_database_is_never_reset_or_modified(home):
    path = seed(home)
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO schema_migrations VALUES (999, 'future', 'future')")
    before = path.read_bytes()
    state = lifecycle.prepare_startup()
    assert state['state'] == 'newer'
    for action in ['new-test', 'upgrade']:
        with pytest.raises(lifecycle.DataActionRequired): lifecycle.perform_startup_action(action, state['token'])
    assert path.read_bytes() == before


def test_old_data_changed_after_preview_requires_new_confirmation(home):
    path = seed(home, old=True)
    state = lifecycle.startup_status()
    with sqlite3.connect(path) as conn:
        conn.execute("INSERT INTO test_evidence VALUES ('later edit')")
    with pytest.raises(lifecycle.DataActionRequired, match='状态已变化'):
        lifecycle.perform_startup_action('new-test', state['token'])
    assert not (home/'active-dataset.json').exists()


def test_corrupt_database_is_not_replaced(home):
    path = paths.database_path(); path.parent.mkdir(parents=True)
    path.write_bytes(b'not a SQLite database')
    assert lifecycle.prepare_startup()['state'] == 'error'
    assert path.read_bytes() == b'not a SQLite database'


@pytest.mark.parametrize('selector', ['not json', '{"directory":"../../other"}', '{"directory":"dataset-' + 'a'*32 + '"}'])
def test_invalid_selector_never_falls_back_to_old_database(home, selector):
    path = seed(home); before = path.read_bytes()
    (home / 'active-dataset.json').write_text(selector)
    assert lifecycle.prepare_startup()['state'] == 'error'
    assert path.read_bytes() == before


def test_http_requires_same_origin_and_confirmation(home):
    path = seed(home, old=True); before = path.read_bytes()
    with TestClient(app) as client:
        assert client.get('/api/health').status_code == 200
        state = client.get('/api/startup').json()
        body = {'action':'new-test', 'expected_token':state['token'], 'confirmed':True}
        assert client.post('/api/startup', json=body).status_code == 403
        assert client.post('/api/startup', json=body, headers={'Origin':'http://other'}).status_code == 403
        body['confirmed'] = False
        assert client.post('/api/startup', json=body, headers={'Origin':'http://testserver'}).status_code == 422
        assert path.read_bytes() == before
        body['confirmed'] = True
        result = client.post('/api/startup', json=body, headers={'Origin':'http://testserver'})
        assert state['state'] == 'ready'
        assert result.status_code == 409
        assert path != paths.database_path()

def test_foreign_unmarked_database_stops_server_before_serving(home):
    path = paths.database_path()
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated(value TEXT)")
    before = path.read_bytes()
    with pytest.raises(lifecycle.DataActionRequired, match="身份无法识别"):
        with TestClient(app):
            pytest.fail("startup should not serve the application")
    assert path.read_bytes() == before
    assert not (home / 'active-dataset.json').exists()


def test_concurrent_startups_archive_old_database_once(home):
    from concurrent.futures import ThreadPoolExecutor
    seed(home, old=True)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: lifecycle.prepare_startup(), range(2)))
    assert [r['state'] for r in results] == ['ready', 'ready']
    assert len(list((home / 'archives').glob('pre_upgrade_*'))) == 1
    assert len(list((home / 'datasets').iterdir())) == 1
