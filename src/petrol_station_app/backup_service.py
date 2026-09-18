"""Complete local recovery points without retention or automatic-restore policy."""
from __future__ import annotations

from datetime import datetime
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
from uuid import uuid4

from . import migrations, paths
from .build_info import BUILD_ID
from .database import connect, ensure_runtime_dirs


class BackupError(RuntimeError):
    pass


def _hash(path: Path) -> str:
    digest = sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _source_signature() -> tuple[int, int, int]:
    with connect() as connection:
        revision = connection.execute("SELECT revision FROM lifecycle_revision WHERE id=1").fetchone()[0]
        reports = connection.execute("SELECT COALESCE(MAX(id),0), COUNT(*) FROM report_batches").fetchone()
    return int(revision), int(reports[0]), int(reports[1])


def _database_backup(target: Path) -> None:
    source = sqlite3.connect(paths.database_path())
    destination = sqlite3.connect(target)
    try:
        source.backup(destination)
    finally:
        destination.close()
        source.close()


def _registered_paths(snapshot_db: Path) -> list[str]:
    connection = sqlite3.connect(snapshot_db)
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        paths: set[str] = set()
        queries = {
            "upload_batches": "SELECT stored_path FROM upload_batches",
            "order_import_batches": "SELECT stored_path FROM order_import_batches",
            "shift_report_imports": "SELECT stored_path FROM shift_report_imports",
            "customer_references": "SELECT stored_path FROM customer_references",
            "report_files": "SELECT file_path FROM report_files",
        }
        for table, query in queries.items():
            if table in tables:
                paths.update(str(row[0]) for row in connection.execute(query) if row[0])
        return sorted(paths)
    finally:
        connection.close()


def create_full_backup(destination_dir: Path | None = None, *, attempts: int = 3) -> Path:
    """Create an atomically published, self-validating recovery-point directory."""
    ensure_runtime_dirs()
    parent = Path(destination_dir) if destination_dir else paths.backups_dir() / "full"
    parent.mkdir(parents=True, exist_ok=True)
    root = paths.application_root().resolve()
    runtime_root = paths.runtime_dir().resolve()
    last_error = "来源在备份期间持续变化。"
    for _ in range(max(1, attempts)):
        name = f"recovery_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid4().hex[:8]}"
        final = parent / name
        staging = parent / f".{name}.creating"
        try:
            before = _source_signature()
            snapshot_db = staging / "runtime" / "data" / "petrol_station.db"
            snapshot_db.parent.mkdir(parents=True)
            _database_backup(snapshot_db)
            for relative in _registered_paths(snapshot_db):
                source = (root / relative).resolve()
                if runtime_root not in source.parents or not source.is_file():
                    raise BackupError(f"登记文件缺失或越界，完整备份已中止：{relative}")
                target = staging / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
            after = _source_signature()
            if before != after:
                last_error = "来源在备份期间发生变化，已丢弃不一致副本。"
                shutil.rmtree(staging)
                continue
            files = []
            for path in sorted(item for item in staging.rglob("*") if item.is_file()):
                files.append({
                    "path": path.relative_to(staging).as_posix(),
                    "size": path.stat().st_size,
                    "sha256": _hash(path),
                })
            manifest = {
                "format": "petrol-station-full-backup-v1",
                "created_at": datetime.now().isoformat(timespec="seconds"),
                "build_id": BUILD_ID,
                "schema_version": migrations.CURRENT_SCHEMA_VERSION,
                "source_signature": list(before),
                "files": files,
            }
            (staging / "manifest.json").write_text(
                json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8",
            )
            validate_full_backup(staging)
            os.replace(staging, final)
            return final
        except Exception:
            if staging.exists():
                shutil.rmtree(staging)
            raise
    raise BackupError(last_error)


def validate_full_backup(backup_dir: Path) -> dict:
    """Validate manifest, every payload hash, database integrity/version and file links."""
    root = Path(backup_dir).resolve()
    manifest_path = root / "manifest.json"
    if not manifest_path.is_file():
        raise BackupError("完整备份缺少 manifest.json。")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise BackupError(f"完整备份清单不可读：{exc}") from exc
    if manifest.get("format") != "petrol-station-full-backup-v1":
        raise BackupError("完整备份格式不受支持。")
    listed: set[str] = set()
    for item in manifest.get("files", []):
        relative = str(item.get("path") or "")
        path = (root / relative).resolve()
        if root not in path.parents or not path.is_file():
            raise BackupError(f"备份文件缺失或越界：{relative}")
        if path.stat().st_size != int(item.get("size", -1)) or _hash(path) != item.get("sha256"):
            raise BackupError(f"备份文件身份校验失败：{relative}")
        listed.add(relative)
    database = root / "runtime" / "data" / "petrol_station.db"
    if database.relative_to(root).as_posix() not in listed:
        raise BackupError("完整备份清单未登记数据库。")
    connection = sqlite3.connect(database)
    try:
        integrity = connection.execute("PRAGMA integrity_check").fetchone()[0]
        version = migrations.schema_version(connection)
    finally:
        connection.close()
    if str(integrity).lower() != "ok":
        raise BackupError(f"备份数据库完整性失败：{integrity}")
    if version > migrations.CURRENT_SCHEMA_VERSION:
        raise BackupError(f"备份数据库版本 v{version} 高于当前支持版本。")
    missing_links = [path for path in _registered_paths(database) if path not in listed]
    if missing_links:
        raise BackupError(f"备份缺少数据库登记文件：{missing_links[0]}")
    return {"valid": True, "schema_version": version, "file_count": len(listed), "manifest": manifest}
