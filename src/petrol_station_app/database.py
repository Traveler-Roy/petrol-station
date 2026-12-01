"""SQLite 连接与数据库启动：目录准备、基础结构、迁移协调、升级锁、启动恢复。

本模块是数据库基础设施入口，不包含任何业务 API。业务代码应依赖各领域的
Service / Query Service / Repository。
"""
from __future__ import annotations

import contextlib
from contextvars import ContextVar
from datetime import datetime
import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Iterator
from uuid import uuid4

from . import database_schema, paths
from .database_constraints import set_foreign_keys


def now_text() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def begin_immediate(connection: sqlite3.Connection) -> None:
    """以写锁开启跨表事务，直到调用方 with 块提交或回滚。"""
    if isinstance(connection, _BorrowedConnection) and connection.in_transaction:
        return
    connection.execute("BEGIN IMMEDIATE")


def begin_read(connection: sqlite3.Connection) -> None:
    """Hold one consistent read snapshot across repository queries."""
    if isinstance(connection, _BorrowedConnection) and connection.in_transaction:
        return
    connection.execute("BEGIN")


def connect() -> sqlite3.Connection:
    """Return a ready connection, initializing schema and migrations on first use."""
    active = _ACTIVE_WRITE.get() or _ACTIVE_READ.get()
    if active is not None:
        return _BorrowedConnection(active)
    ensure_runtime_dirs()
    connection = sqlite3.connect(paths.database_path())
    connection.row_factory = sqlite3.Row
    # Explicit legacy business policy; strict configuration writes opt in.
    set_foreign_keys(connection, enabled=False)
    return connection


class _WriteScope:
    def __init__(self, connection):
        self.connection = connection
        self.failed = False


class _BorrowedConnection:
    """A nested service may use the transaction but cannot commit or close it."""
    def __init__(self, scope):
        self.scope = scope

    def __getattr__(self, name):
        return getattr(self.scope.connection, name)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if exc_type is not None:
            self.scope.failed = True
        return False

    def commit(self):
        # Services using a borrowed connection never own the commit boundary.
        return None

    def rollback(self):
        self.scope.failed = True

    def close(self):
        return None


_ACTIVE_WRITE = ContextVar("petrol_atomic_write", default=None)


_ACTIVE_READ = ContextVar("petrol_report_read", default=None)


@contextlib.contextmanager
def read_snapshot_scope():
    """Share a pinned, read-only SQLite snapshot across nested query services.

    The owner closes the read transaction before Excel rendering/file output.
    When called inside an atomic write, read its uncommitted state instead.
    """
    active = _ACTIVE_WRITE.get() or _ACTIVE_READ.get()
    if active is not None:
        yield _BorrowedConnection(active)
        return
    connection = connect()
    token = None
    try:
        connection.execute("PRAGMA query_only=ON")
        begin_read(connection)
        connection.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()
        token = _ACTIVE_READ.set(_WriteScope(connection))
        yield _BorrowedConnection(_ACTIVE_READ.get())
    finally:
        if token is not None:
            _ACTIVE_READ.reset(token)
        connection.rollback()
        connection.close()


def borrow_transaction(connection):
    """Nested services may read/write an existing transaction without committing it."""
    if isinstance(connection, _BorrowedConnection):
        return connection
    if not connection.in_transaction:
        raise RuntimeError("借用连接必须已有事务，调用方负责提交或回滚。")
    active = _ACTIVE_WRITE.get()
    return _BorrowedConnection(active if active and active.connection is connection else _WriteScope(connection))


@contextlib.contextmanager
def atomic_write_scope(*, stage=contextlib.nullcontext, before_rollback=None):
    """Share one write transaction across synchronous application services.

    Context-local ownership keeps concurrent requests separate. A caught nested
    failure still marks the entire batch for rollback; it cannot be published.
    """
    if _ACTIVE_WRITE.get() is not None:
        raise RuntimeError("不能嵌套创建整批写入事务。")
    with stage('db_connect'):
        connection = connect()
    scope = _WriteScope(connection)
    token = None
    try:
        with stage('db_begin'):
            begin_immediate(connection)
        token = _ACTIVE_WRITE.set(scope)
        yield connection
        if scope.failed:
            raise RuntimeError("整批保存失败，所有写入已回滚，请修正预览后重试。")
        with stage('db_commit'):
            connection.commit()
    except BaseException:
        with stage('db_rollback'):
            try:
                if before_rollback is not None and connection.in_transaction:
                    before_rollback()
            finally:
                connection.rollback()
        raise
    finally:
        if token is not None:
            _ACTIVE_WRITE.reset(token)
        with stage('db_close'):
            connection.close()


def ensure_runtime_dirs() -> None:
    for path in (paths.data_dir(), paths.uploads_dir(), paths.reports_dir(), paths.backups_dir()):
        path.mkdir(parents=True, exist_ok=True)
    init_database()


def backup_database() -> Path | None:
    ensure_runtime_dirs()
    source = paths.database_path()
    if not source.exists():
        return None
    target = paths.backups_dir() / f"petrol_station_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid4().hex}.db"
    source_connection = sqlite3.connect(source)
    destination = sqlite3.connect(target)
    try:
        source_connection.backup(destination)
    finally:
        destination.close()
        source_connection.close()
    return target


def _acquire_file_lock(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        deadline = time.monotonic() + 60
        while True:
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                return
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.05)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


def _release_file_lock(handle) -> None:
    if os.name == "nt":
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextlib.contextmanager
def _upgrade_lock(lock_path: Path) -> Iterator[None]:
    """跨进程互斥：同一时刻只允许一个进程初始化/迁移同一个数据库。

    POSIX 用 fcntl.flock，Windows 用 msvcrt.locking（Win7 x86/Python 3.8 可用）。
    """
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    handle = open(lock_path, "a+b")
    try:
        _acquire_file_lock(handle)
        yield
    finally:
        try:
            _release_file_lock(handle)
        finally:
            handle.close()


_initialized_signatures: dict[str, tuple[int, ...]] = {}
_report_recovery_checked_paths: set[str] = set()


def database_signature(path: Path) -> tuple[int, ...] | None:
    """Database identity and schema, independent of normal data writes."""
    from .migrations import schema_version
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        connection.execute("BEGIN")
        cookie = int(connection.execute("PRAGMA schema_version").fetchone()[0])
        app_id = int(connection.execute("PRAGMA application_id").fetchone()[0])
        return stat.st_dev, stat.st_ino, cookie, schema_version(connection), app_id
    finally:
        connection.close()


def invalidate_database_initialization(path: Path | None = None) -> None:
    """Call after a controlled restore, with request handling stopped."""
    key = str(path or paths.database_path())
    _initialized_signatures.pop(key, None)
    _report_recovery_checked_paths.discard(key)


def init_database() -> None:
    """初始化数据库；高版本库在任何写入前只读拒绝。

    快速路径：进程内已对同一文件签名成功初始化过则直接返回，避免每个请求
    重跑建表/触发器核对与迁移探测。跨进程用锁文件串行化初始化与迁移。
    """
    from .migrations import (
        CURRENT_SCHEMA_VERSION,
        MigrationError,
        backup_before_upgrade,
        cleanup_replaced_database,
        consistent_snapshot,
        ensure_schema_current,
        use_delete_journal_mode,
    )

    path = paths.database_path()
    key = str(path)
    signature = database_signature(path)
    if signature is not None and _initialized_signatures.get(key) == signature:
        return

    with _upgrade_lock(paths.runtime_dir() / "schema-upgrade.lock"):
        # 锁内重读，避免与其他进程竞态。
        signature = database_signature(path)
        if signature is not None and _initialized_signatures.get(key) == signature:
            return
        from .data_lifecycle import require_ready_identity
        from .dataset_repository import DatasetRepository
        require_ready_identity(path)
        new_database = not DatasetRepository().inspect(path)["exists"]
        from_version = database_schema.read_schema_version_readonly(path)
        if from_version > CURRENT_SCHEMA_VERSION:
            raise MigrationError(
                f"数据库版本 v{from_version} 高于本程序支持的 v{CURRENT_SCHEMA_VERSION}，"
                "请使用更新版本的程序打开，已保持原库不变。"
            )
        if not new_database and from_version < CURRENT_SCHEMA_VERSION:
            from .backup_service import create_pre_upgrade_backup

            try:
                create_pre_upgrade_backup(path, paths.backups_dir() / "full")
            except Exception as exc:
                raise MigrationError(f"升级前完整恢复点创建失败，原库保持不变：{exc}") from exc
            # 备份后所有基础结构修复与版本化迁移都只作用于工作副本。
            # 任一后续步骤失败时只删除副本，原库字节不变；全部校验通过后
            # 才在同一目录原子替换，兼容 Windows 的文件替换约束。
            backup_before_upgrade(path, from_version, paths.backups_dir())
            work_path = path.with_name(f".{path.stem}.initialize_{uuid4().hex}.db")
            try:
                consistent_snapshot(path, work_path)
                use_delete_journal_mode(work_path)
                database_schema.apply_base_schema(work_path)
                ensure_schema_current(work_path, paths.backups_dir(), skip_backup=True)
                verification = sqlite3.connect(work_path)
                try:
                    integrity = verification.execute("PRAGMA integrity_check").fetchone()
                    if not integrity or str(integrity[0]).lower() != "ok":
                        raise MigrationError(
                            f"升级工作副本完整性校验失败：{integrity[0] if integrity else '无结果'}"
                        )
                finally:
                    verification.close()
                os.replace(work_path, path)
                cleanup_replaced_database(path, CURRENT_SCHEMA_VERSION)
            except MigrationError:
                raise
            except Exception as exc:
                raise MigrationError(f"数据库升级失败，原库保持不变：{exc}") from exc
            finally:
                if work_path.exists():
                    work_path.unlink()
        else:
            database_schema.apply_base_schema(path)
            ensure_schema_current(path, paths.backups_dir())
        if new_database:
            DatasetRepository().mark_new(path)
        # Only the first initialization of this database in the current process is
        # a startup boundary. Schema changes can re-enter init_database; ordinary
        # data writes reuse the initialized schema. Neither they must not "recover" a live generation.
        if key not in _report_recovery_checked_paths:
            _recover_interrupted_report_batches(path)
            _report_recovery_checked_paths.add(key)
        _initialized_signatures[key] = database_signature(path)


def upgrade_database() -> None:
    """Explicit maintenance entry. Unmarked old test datasets are never migrated."""
    from .data_lifecycle import authorize_schema_upgrade
    with authorize_schema_upgrade():
        init_database()


def _recover_interrupted_report_batches(path: Path) -> None:
    """Mark process-interrupted generations failed and remove their private staging dirs."""
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    try:
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(report_batches)")}
        if not {"status", "output_dir", "failure_reason", "completed_at"} <= columns:
            return
        rows = connection.execute(
            "SELECT id, output_dir FROM report_batches WHERE status = 'generating'"
        ).fetchall()
        if rows:
            current = now_text()
            connection.execute(
                """
                UPDATE report_batches
                SET status = 'failed', failure_reason = ?, completed_at = ?
                WHERE status = 'generating'
                """,
                ("程序在生成完成前退出，已在启动时标记失败。", current),
            )
            connection.commit()
    finally:
        connection.close()
    reports_root = paths.reports_dir().resolve()
    for row in rows:
        candidate = (paths.application_root() / str(row["output_dir"] or "")).resolve()
        if (
            reports_root in candidate.parents
            and candidate.name.startswith(".")
            and ".generating_" in candidate.name
            and candidate.is_dir()
        ):
            shutil.rmtree(candidate)
