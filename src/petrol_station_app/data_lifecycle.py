"""Explicit dataset transition policy, separate from business and schema migrations."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
from uuid import uuid4

from . import paths
from .dataset_repository import DatasetRepository, DATASET_APPLICATION_ID
from .migrations import CURRENT_SCHEMA_VERSION, MigrationError

_UPGRADE_AUTHORIZED = ContextVar("petrol_upgrade_authorized", default=False)


class DataActionRequired(MigrationError):
    pass


def require_ready_identity(path: Path) -> None:
    info = DatasetRepository().inspect(path)
    if not info["exists"]:
        return
    if info["schema"] > CURRENT_SCHEMA_VERSION:
        raise MigrationError("数据库版本高于当前程序，请使用更新版本；原库未修改。")
    if info["application_id"] != DATASET_APPLICATION_ID:
        raise DataActionRequired("检测到旧测试数据，请重新启动程序以完成自动封存；原数据未修改。")
    if info["schema"] < CURRENT_SCHEMA_VERSION and not _UPGRADE_AUTHORIZED.get():
        raise DataActionRequired("数据库需要升级，请重新启动程序以完成自动升级；原库未修改。")


@contextmanager
def authorize_schema_upgrade():
    """Only the explicit maintenance command may enter this context."""
    token = _UPGRADE_AUTHORIZED.set(True)
    try:
        yield
    finally:
        _UPGRADE_AUTHORIZED.reset(token)


def startup_status() -> dict:
    try:
        root = paths.application_root()
        info = DatasetRepository().inspect(paths.database_path())
        if not info["exists"]:
            state = "new"
        elif info["schema"] > CURRENT_SCHEMA_VERSION:
            state = "newer"
        elif info["application_id"] not in (0, DATASET_APPLICATION_ID):
            state = "foreign"
        elif info["application_id"] == 0:
            state = "legacy" if info["legacy_tables"] else "foreign"
        elif info["schema"] < CURRENT_SCHEMA_VERSION:
            state = "upgrade"
        else:
            state = "ready"
        identities = []
        for candidate in (paths.database_path(), Path(str(paths.database_path())+'-wal')):
            try:
                stat = candidate.stat()
                identities.append([stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns])
            except FileNotFoundError:
                identities.append(None)
        token = sha256(json.dumps([str(root), info, identities], sort_keys=True).encode()).hexdigest()
        return {"state": state, "token": token, "schema": info["schema"],
                "supported_schema": CURRENT_SCHEMA_VERSION, "data_directory": str(root)}
    except Exception as exc:
        return {"state": "error", "message": str(exc)}


def prepare_startup() -> dict:
    """Finish the transition once, before the server accepts any requests."""
    from .database import _upgrade_lock
    with _upgrade_lock(paths.data_home_base() / "runtime/dataset-transition.lock"):
        return _prepare_dataset(startup_status())


def perform_startup_action(action: str, expected_token: str) -> dict:
    from .database import _upgrade_lock
    from .history_protection_service import HistoryProtectionService
    with _upgrade_lock(paths.data_home_base() / "runtime/dataset-transition.lock"):
        before = startup_status()
        if before.get("token") != expected_token:
            raise DataActionRequired("数据状态已变化，未重复执行。")
        if (action, before["state"]) not in {("upgrade", "upgrade"), ("new-test", "legacy")}:
            raise DataActionRequired("当前数据状态不允许此操作。")
        result = _prepare_dataset(before)
        if action == "upgrade" and result["state"] == "ready":
            HistoryProtectionService().restore_on_startup()
        return result


def _prepare_dataset(before: dict) -> dict:
    from .database import ensure_runtime_dirs, invalidate_database_initialization
    from .backup_service import create_pre_upgrade_backup

    if before["state"] == "upgrade":
        with authorize_schema_upgrade():
            ensure_runtime_dirs()
        return startup_status()
    if before["state"] in {"ready", "new"}:
        ensure_runtime_dirs()
        return startup_status()
    if before["state"] != "legacy":
        return before

    base = paths.data_home_base()
    # The original home remains intact. A verified backup and initialized
    # separate home must both exist before the active selector changes.
    archive = create_pre_upgrade_backup(paths.database_path(), base / "archives", purpose="before-new-test-dataset")
    name = "dataset-" + uuid4().hex
    target = base / "datasets" / name
    target.mkdir(parents=True)
    with paths.isolated_data_home(target):
        ensure_runtime_dirs()
    record = {"directory": name, "created_at": datetime.now().isoformat(),
              "previous_home": before["data_directory"], "archive": str(archive),
              "schema": CURRENT_SCHEMA_VERSION}
    temporary = base / (".active-dataset-" + uuid4().hex + ".json")
    try:
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(record, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, base / "active-dataset.json")
    finally:
        temporary.unlink(missing_ok=True)
    invalidate_database_initialization()
    return {**startup_status(), "archive": str(archive)}
