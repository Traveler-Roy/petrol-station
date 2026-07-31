from __future__ import annotations

import json
import socket
import threading
import time
from urllib.request import urlopen
import webbrowser
import sys
from pathlib import Path
import os


if not getattr(sys, "frozen", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from petrol_station_app.paths import application_root
from petrol_station_app.build_info import BUILD_ID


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

    log_path = application_root() / "runtime" / "desktop.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    stream = log_path.open("a", encoding="utf-8")
    if is_windowed_process or not getattr(sys.stdout, "write", None):
        sys.stdout = stream
    if is_windowed_process or not getattr(sys.stderr, "write", None):
        sys.stderr = stream
    return log_path


configure_windowed_logging()
print(f"BUILD_ID={BUILD_ID}", file=sys.stderr, flush=True)

import uvicorn

from petrol_station_app.app import app


def local_port() -> int:
    return int(os.environ.get("PETROL_STATION_PORT", "8765"))


BASE_PORT = local_port()


def server_ready(url: str) -> bool:
    try:
        with urlopen(f"{url}/api/health", timeout=0.5) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read())
            return isinstance(payload, dict) and payload.get("build_id") == BUILD_ID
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
    """优先复用探测范围内的当前版本，否则返回首个可绑定端口。"""
    first_available = None
    for port in range(base_port, base_port + max_ports):
        if port_available(port):
            if first_available is None:
                first_available = port
        elif server_ready(f"http://127.0.0.1:{port}"):
            return port, True
    return first_available, False


def open_browser_when_ready(url: str) -> None:
    for _ in range(100):
        if server_ready(url):
            webbrowser.open(url)
            return
        time.sleep(0.1)


if __name__ == "__main__":
    admin_reset_pin = "--admin-reset-pin" in sys.argv
    selected, already_running = select_server_port(BASE_PORT)
    if selected is None:
        raise SystemExit(f"端口 {BASE_PORT}~{BASE_PORT + 999} 均不可用，请检查系统端口占用后重试。")
    url = f"http://127.0.0.1:{selected}"
    if already_running:
        if admin_reset_pin:
            raise SystemExit("已有实例在运行，无法注入本机管理 token；请先关闭运行中的实例再以管理模式启动。")
        webbrowser.open(url)
    else:
        open_url = url
        if admin_reset_pin:
            # 一次性本机管理 token 只存内存、经 URL 片段交给浏览器，不落盘、不写日志。
            from petrol_station_app import security

            admin_token = security.issue_local_admin_token()
            open_url = f"{url}/admin/pin-reset#{admin_token}"
        threading.Thread(target=open_browser_when_ready, args=(open_url,), daemon=True).start()
        uvicorn.run(app, host="127.0.0.1", port=selected, access_log=False)
