from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path
import sys


def application_root() -> Path:
    """Location for durable user data, outside a PyInstaller temporary bundle."""
    configured = os.environ.get("PETROL_STATION_HOME", "").strip()
    if configured:
        return Path(configured).expanduser().resolve()
    if getattr(sys, "frozen", False):
        # 打包版：数据目录放在桌面，客户容易找到（备份/报表/数据库都在里面）
        desktop = Path.home() / "Desktop"
        if desktop.is_dir():
            return desktop / "PetrolStationApp"
        local_app_data = os.environ.get("LOCALAPPDATA", "").strip()
        if local_app_data:
            return Path(local_app_data).expanduser().resolve() / "PetrolStationApp"
        return Path.home() / "AppData" / "Local" / "PetrolStationApp"
    return Path(__file__).resolve().parents[2]


def bundled_resource_dir(*parts: str) -> Path:
    """Locate read-only files bundled with the application or used from source."""
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "petrol_station_app" / Path(*parts)
    return Path(__file__).resolve().parent / Path(*parts)


def data_instance_id() -> str:
    """Identify the resolved data home without exposing its path to clients.

    Copies of a database in different homes are separate instances. Resolve
    aliases and normalize Windows casing so the same home can still be reused.
    Computing this identity does not create or modify any data.
    """
    canonical = os.path.normcase(str(application_root().resolve()))
    return sha256(("petrol-data-home-v1\0" + canonical).encode("utf-8")).hexdigest()


def runtime_dir() -> Path:
    return application_root() / "runtime"


def data_dir() -> Path:
    return runtime_dir() / "data"


def database_path() -> Path:
    return data_dir() / "petrol_station.db"


def uploads_dir() -> Path:
    return runtime_dir() / "uploads"


def reports_dir() -> Path:
    return runtime_dir() / "reports"


def backups_dir() -> Path:
    return runtime_dir() / "backups"
