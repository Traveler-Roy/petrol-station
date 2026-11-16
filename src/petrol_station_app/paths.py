from __future__ import annotations

import os
from hashlib import sha256
from pathlib import Path
import sys
import json
import re
from contextvars import ContextVar
from contextlib import contextmanager


def data_home_base() -> Path:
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


_HOME_OVERRIDE = ContextVar("petrol_data_home_override", default=None)


def application_root() -> Path:
    """Resolve the selected dataset; invalid selectors never fall back to old data."""
    if _HOME_OVERRIDE.get() is not None:
        return _HOME_OVERRIDE.get()
    base = data_home_base()
    selector = base / "active-dataset.json"
    if not selector.exists():
        return base
    try:
        value = json.loads(selector.read_text(encoding="utf-8"))
        name = value["directory"]
        if not re.fullmatch(r"dataset-[a-f0-9]{32}", name):
            raise ValueError("invalid dataset directory")
        target = base / "datasets" / name
        if target.is_symlink() or target.resolve().parent != (base / "datasets").resolve():
            raise ValueError("dataset points outside its home")
        if not (target / "runtime/data/petrol_station.db").is_file():
            raise ValueError("selected database is missing")
        return target
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise RuntimeError("数据目录记录损坏或所选数据库缺失，请保留目录并联系维护人员；未切回旧库。") from exc


@contextmanager
def isolated_data_home(root: Path):
    """A context-local home for initializing a new dataset before publication."""
    token = _HOME_OVERRIDE.set(Path(root).resolve())
    try:
        yield
    finally:
        _HOME_OVERRIDE.reset(token)


def bundled_resource_dir(*parts: str) -> Path:
    """Locate read-only files bundled with the application or used from source."""
    if hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / "petrol_station_app" / Path(*parts)
    return Path(__file__).resolve().parent / Path(*parts)


def data_instance_id() -> str:
    """Identify the stable launcher home without exposing its path.

    Selecting a new dataset inside that home must not create a second desktop
    server. Database caches use the actual selected database path separately.
    This identity stays readable even if the active selector needs repair.
    """
    canonical = os.path.normcase(str(data_home_base().resolve()))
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
