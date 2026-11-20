from __future__ import annotations

import json
import socket
import threading
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser
import sys
from pathlib import Path
import os
from hashlib import sha256


if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from petrol_station_app.paths import data_home_base, bundled_resource_dir, data_instance_id
from petrol_station_app.build_info import BUILD_ID
from petrol_station_app.static_assets import versioned_index


def configure_windowed_logging():
    """Provide writable streams when launched by Windows without a console."""
    executable_name = Path(sys.executable).name.lower()
    is_windowed_process = executable_name in {"pythonw.exe", "runw.exe"}
    if (
        not is_windowed_process
        and getattr(sys.stdout, "write", None)
        and getattr(sys.stderr, "write", None)
    ):
        return None

    log_path = data_home_base() / "runtime" / "desktop.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stream = log_path.open("a", encoding="utf-8")
    if is_windowed_process or not getattr(sys.stdout, "write", None):
        sys.stdout = stream
    if is_windowed_process or not getattr(sys.stderr, "write", None):
        sys.stderr = stream
    return log_path


configure_windowed_logging()
print(f"BUILD_ID={BUILD_ID}", file=sys.stderr, flush=True)

# Local health checks must not pass through system HTTP proxies.
urlopen = build_opener(ProxyHandler({})).open


def local_port() -> int:
    return int(os.environ.get("PETROL_STATION_PORT", "8765"))


BASE_PORT = local_port()


def server_ready(url: str) -> bool:
    try:
        with urlopen(f"{url}/api/health", timeout=0.5) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read())
            return (isinstance(payload, dict)
                    and payload.get("build_id") == BUILD_ID
                    and payload.get("data_instance_id") == data_instance_id())
    except (OSError, TypeError, ValueError):
        return False


def port_available(port: int) -> bool:
    """先用原始 socket 试绑定；uvicorn 绑定失败只记日志不抛异常，不能直接靠它重试。"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind(("127.0.0.1", port))
            return True
        except OSError:
            return False


def select_server_port(base_port: int, max_ports: int = 1000):
    """仅复用相同版本且相同数据目录的实例，否则返回首个可绑定端口。"""
    first_available = None
    for port in range(base_port, base_port + max_ports):
        if port_available(port):
            if first_available is None:
                first_available = port
        elif server_ready(f"http://127.0.0.1:{port}"):
            return port, True
    return first_available, False


def reserve_server_socket(base_port: int, max_ports: int = 1000, scan_existing=True):
    """Hold the bind until Uvicorn takes over; a probe is never a reservation."""
    reserved = None
    try:
        for port in range(base_port, min(65536, base_port + max_ports)):
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
                sock.bind(('127.0.0.1', port))
            except OSError:
                sock.close()
                if server_ready(f'http://127.0.0.1:{port}'):
                    if reserved is not None:
                        reserved.close()
                    return port, None, True
            else:
                if reserved is None:
                    reserved = sock
                    if not scan_existing:
                        return reserved.getsockname()[1], reserved, False
                else:
                    sock.close()
        return (reserved.getsockname()[1], reserved, False) if reserved is not None else (None, None, False)
    except BaseException:
        if reserved is not None:
            reserved.close()
        raise


def open_browser_when_ready(url: str, instance=None) -> None:
    for _ in range(100):
        if server_ready(url):
            webbrowser.open(browser_entry_url(url))
            if instance is not None:
                instance.publish(int(url.rsplit(":", 1)[1]), ready=True)
            return
        time.sleep(0.1)


def browser_entry_url(base_url: str) -> str:
    """Use a new navigation URL whenever the bundled HTML or assets change."""
    static_dir = bundled_resource_dir("static")
    html = versioned_index((static_dir / "index.html").read_text(encoding="utf-8"), static_dir)
    return f"{base_url}/?v={sha256(html.encode('utf-8')).hexdigest()[:12]}"


def main():
    from petrol_station_app.desktop_instance import DesktopInstance
    instance = DesktopInstance(BUILD_ID, BASE_PORT)
    try:
        waiting_for_startup = False
        deadline = time.monotonic() + 120
        while not instance.acquire():
            record = instance.read()
            if record.get("ready") and server_ready(f"http://127.0.0.1:{record['port']}"):
                if not waiting_for_startup:
                    webbrowser.open(browser_entry_url(f"http://127.0.0.1:{record['port']}"))
                return
            waiting_for_startup = True
            if time.monotonic() >= deadline:
                raise SystemExit("程序启动尚未完成，请查看 runtime/desktop.log。")
            time.sleep(0.1)
        # Clear stale crash metadata before expensive application imports.
        instance.publish(BASE_PORT)
        selected, server_socket, already_running = reserve_server_socket(BASE_PORT, scan_existing=False)
        if selected is None:
            raise SystemExit(f"端口 {BASE_PORT}~{BASE_PORT + 999} 均不可用，请检查系统端口占用后重试。")
        url = f"http://127.0.0.1:{selected}"
        if already_running:
            webbrowser.open(browser_entry_url(url))
            return
        instance.publish(selected)
        try:
            import uvicorn
            from petrol_station_app.app import app
            from petrol_station_app.desktop_session import DesktopSession
            class DesktopServer(uvicorn.Server):
                async def startup(self, sockets=None):
                    await super().startup(sockets=sockets)
                    if self.started:
                        # Start browser/idle deadlines only after database preparation.
                        session = DesktopSession()
                        app.state.desktop_session = session
                        threading.Thread(target=session.monitor, args=(self,), daemon=True).start()
                        threading.Thread(target=open_browser_when_ready, args=(url, instance), daemon=True).start()

            server = DesktopServer(uvicorn.Config(app, host="127.0.0.1", port=selected, access_log=False, lifespan="on"))
            server.run(sockets=[server_socket])
        finally:
            server_socket.close()
    finally:
        instance.close()


if __name__ == "__main__":
    main()
