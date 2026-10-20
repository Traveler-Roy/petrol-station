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


def test_standalone_server_does_not_enable_browser_shutdown():
    with TestClient(app) as client:
        assert client.get("/api/desktop/session").status_code == 204


def test_foreign_origin_cannot_keep_desktop_alive(monkeypatch):
    session = DesktopSession()
    monkeypatch.setattr(app.state, "desktop_session", session, raising=False)
    with TestClient(app) as client:
        assert client.get("/api/desktop/session", headers={"origin": "http://evil.example"}).status_code == 403
    assert session.clients == 0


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
