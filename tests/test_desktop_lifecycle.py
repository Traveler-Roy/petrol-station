import subprocess
import sys
from pathlib import Path

from fastapi.testclient import TestClient
from petrol_station_app.app import app
from petrol_station_app.desktop_instance import DesktopInstance
from petrol_station_app.desktop_session import DesktopSession


def test_last_tab_grace_refresh_and_startup_timeout():
    now = [0]
    session = DesktopSession(clock=lambda: now[0])
    now[0] = 119
    assert not session.should_stop()
    assert session.connect() and session.connect()
    session.disconnect()
    now[0] = 1000  # A background tab is still connected.
    assert not session.should_stop()
    session.disconnect()
    now[0] += 4
    assert not session.should_stop()
    assert session.connect()  # Refresh cancels the pending exit.
    now[0] += 20
    assert not session.should_stop()
    session.disconnect()
    now[0] += 5
    assert session.should_stop()
    assert not session.connect()


def test_failed_browser_open_does_not_leave_permanent_server():
    now = [0]
    session = DesktopSession(clock=lambda: now[0])
    now[0] = 120
    assert session.should_stop()


def test_page_release_is_idempotent_and_old_stream_cannot_release_reconnection():
    now=[0];session=DesktopSession(clock=lambda:now[0])
    old=session.connect('tab-a');other=session.connect('tab-b')
    current=session.connect('tab-a')
    assert session.clients==2
    assert not session.connected(old) and session.connected(current)
    session.disconnect(old)
    assert session.clients==2
    session.release_page('tab-a')
    session.disconnect(current)
    assert session.clients==1
    session.disconnect(other)
    now[0]=4
    session.release_page('tab-a')  # Late duplicate must not extend shutdown grace.
    assert not session.should_stop()
    now[0]=5
    assert session.should_stop()


def test_close_beacon_can_arrive_before_event_stream():
    session=DesktopSession()
    session.release_page('closing-page')
    assert not session.connect('closing-page')
    assert session.clients==0
    assert session.connect('new-page')


def test_standalone_server_does_not_enable_browser_shutdown():
    with TestClient(app) as client:
        assert client.get("/api/desktop/session").status_code == 204


def test_foreign_origin_cannot_keep_desktop_alive(monkeypatch):
    session = DesktopSession()
    monkeypatch.setattr(app.state, "desktop_session", session, raising=False)
    with TestClient(app) as client:
        assert client.get("/api/desktop/session", headers={"origin": "http://evil.example"}).status_code == 403
    assert session.clients == 0


def test_close_endpoint_releases_only_its_page_and_rejects_foreign_origin(monkeypatch):
    session=DesktopSession()
    monkeypatch.setattr(app.state,'desktop_session',session,raising=False)
    first=session.connect('page-one');session.connect('page-two')
    with TestClient(app) as client:
        path='/api/desktop/session/page-one/close'
        assert client.post(path,headers={'origin':'http://evil.example'}).status_code==403
        assert session.clients==2
        assert client.post(path,headers={'origin':'http://testserver'}).status_code==204
        assert session.clients==1 and not session.connected(first)
        assert client.post(path).status_code==204
        assert session.clients==1


def test_instance_lock_serializes_launchers_and_recovers_after_crash(tmp_path, monkeypatch):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    first = DesktopInstance("test-build", 8765)
    second = DesktopInstance("test-build", 8765)
    try:
        assert first.acquire()
        first.publish(8767)
        assert not second.acquire()
        assert second.read()["port"] == 8767
        first.close()
        assert second.acquire()
    finally:
        if not first.file.closed:
            first.close()
        second.close()
    # The OS, not a pid-file timeout, releases the lock on an abrupt exit.
    code = ("import os,desktop_launcher; from petrol_station_app.desktop_instance import DesktopInstance;"
            "a=DesktopInstance('test-build',8765);assert a.acquire();"
            "a.publish(8768);os._exit(0)")
    subprocess.run([sys.executable, "-c", code], check=True)
    recovered = DesktopInstance("test-build", 8765)
    try:
        assert recovered.acquire()
    finally:
        recovered.close()


def test_launcher_fast_path_stops_at_first_free_port(monkeypatch):
    import desktop_launcher
    calls = []
    monkeypatch.setattr(desktop_launcher, "server_ready", lambda url: calls.append(url) or False)
    port, sock, reused = desktop_launcher.reserve_server_socket(0, scan_existing=False)
    try:
        assert port > 0 and not reused and not calls
    finally:
        sock.close()


def test_launcher_import_does_not_load_business_app():
    root = Path(__file__).resolve().parents[1]
    subprocess.run([sys.executable, "-c",
                    "import desktop_launcher,sys; assert 'petrol_station_app.app' not in sys.modules"],
                   cwd=root, check=True)


def test_windows_metadata_readers_do_not_break_atomic_publish(tmp_path, monkeypatch):
    import petrol_station_app.desktop_instance as module
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    instance=DesktopInstance('busy-file',8765)
    assert instance.acquire()
    replace=module.os.replace;calls=[]
    def busy_replace(source,target):
        calls.append(target)
        if len(calls)<3:raise PermissionError('Windows reader denies delete')
        return replace(source,target)
    monkeypatch.setattr(module.os,'replace',busy_replace)
    monkeypatch.setattr(module.time,'sleep',lambda delay:None)
    try:
        instance.publish(8765,ready=True)
        assert len(calls)==3 and instance.read()['ready']
    finally:instance.close()


def test_persistent_metadata_sharing_violation_still_releases_instance_lock(tmp_path,monkeypatch):
    import petrol_station_app.desktop_instance as module
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path))
    first=DesktopInstance('busy-close',8765);second=DesktopInstance('busy-close',8765)
    assert first.acquire();first.publish(8765)
    unlink=Path.unlink
    def busy_unlink(path,*args,**kwargs):
        if path==first.path:raise PermissionError('held by reader')
        return unlink(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'unlink',busy_unlink)
        patch.setattr(module.time,'sleep',lambda delay:None)
        first.close()
    assert first.file.closed and not first.owned
    try:
        assert second.acquire()
        second.publish(8766)
        assert second.read()['port']==8766
    finally:second.close()
