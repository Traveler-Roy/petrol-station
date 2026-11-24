"""经营分析 V2 的进程内记忆化缓存。

_load_v2_analytics 每次请求都要逐日重建 DataFrame 并全量 build_analytics_v2，
两年百万订单规模下每次翻页都重算不可接受。本模块提供：

- revision_signature：用快速聚合 SQL 派生数据修订签名，任何影响分析结果的
  数据变化（导入/删除订单批次、班报确认/重传/删除、手动补录、业务日状态变化）
  都会改变签名；不依赖逐处手动递增计数器，避免漏点。
- load_analytics_v2：以 (station, cutoff, signature, 规则版本) 为键的 LRU 缓存，
  签名未变时直接复用上次构建结果。
"""
from __future__ import annotations

import threading
from concurrent.futures import Future
from collections import OrderedDict
from datetime import date
from typing import Any, Callable

from . import database, paths

# 分析规则（build_analytics_v2 的口径、分层阈值、窗口等）变更时递增，
# 旧规则下构建的缓存条目自动失效。
ANALYTICS_RULES_VERSION = "v2-rules-13-volume-confirmation"

_CACHE_CAPACITY = 16

_MISS = object()


def revision_signature(station: str) -> tuple:
    """用事务修订计数与快速聚合 SQL 派生数据修订签名。

    lifecycle_revision 由 SQLite 触发器在来源写入事务中更新，覆盖同秒内容
    替换、日期重分配与回滚；全库计数只会安全地过度失效，不会跨站复用。

    组成部分：
    - business_days（按站点）：行数、MAX(updated_at)、按日期排序的
      business_date:status 拼接 —— 新增/删除业务日、任意状态翻转（含绕过
      updated_at 的直接 SQL 修改）都会改变；
    - order_records（全库）：行数 + MAX(id) —— 订单导入/删除都会改变。
      取全库而非按站点 JOIN 是为了避免大表 JOIN，跨站点变化只造成安全的
      过度失效，不会串数据（缓存键本身含站点）；
    - order_import_batches（按站点）：行数 —— 新增/删除导入批次；
    - shift_report_imports（按站点）：行数 + MAX(created_at) —— 班报
      导入/重传/删除（确认动作还会改 business_days.updated_at，双重覆盖）；
    - manual_supplements（按站点）：行数 + MAX(updated_at) —— 手动补录。
    """
    database.ensure_runtime_dirs()
    with database.connect() as connection:
        business = connection.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(updated_at), ''), COALESCE(GROUP_CONCAT(sig, '|'), '')
            FROM (
                SELECT business_date || ':' || status AS sig, updated_at
                FROM business_days
                WHERE station_name = ?
                ORDER BY business_date
            )
            """,
            (station,),
        ).fetchone()
        orders = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(id), 0) FROM order_records"
        ).fetchone()
        batches = connection.execute(
            "SELECT COUNT(*) FROM order_import_batches WHERE station_name = ?",
            (station,),
        ).fetchone()
        shifts = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(created_at), '') FROM shift_report_imports WHERE station_name = ?",
            (station,),
        ).fetchone()
        supplements = connection.execute(
            """
            SELECT COUNT(*), COALESCE(MAX(m.updated_at), '')
            FROM manual_supplements m
            JOIN business_days d ON d.id = m.business_day_id
            WHERE d.station_name = ?
            """,
            (station,),
        ).fetchone()
        formal_batches = connection.execute(
            "SELECT COUNT(*), COALESCE(MAX(id), 0) FROM report_batches "
            "WHERE station_name=? AND report_mode='formal' AND status='valid' AND needs_regeneration=0",
            (station,),
        ).fetchone()
        revision = connection.execute("SELECT revision FROM lifecycle_revision WHERE id = 1").fetchone()[0]
    return (
        int(revision),
        (int(business[0]), str(business[1]), str(business[2])),
        (int(orders[0]), int(orders[1])),
        int(batches[0]), tuple(formal_batches),
        (int(shifts[0]), str(shifts[1])),
        (int(supplements[0]), str(supplements[1])),
    )


class _LruCache:
    """容量受限的线程安全 LRU；仅在条目操作上持锁，构建在锁外进行。"""

    def __init__(self, capacity: int) -> None:
        self._capacity = capacity
        self._entries: OrderedDict = OrderedDict()
        self._lock = threading.Lock()

    def get(self, key: tuple) -> Any:
        with self._lock:
            value = self._entries.get(key, _MISS)
            if value is not _MISS:
                self._entries.move_to_end(key)
            return value

    def put(self, key: tuple, value: Any) -> None:
        with self._lock:
            self._entries[key] = value
            self._entries.move_to_end(key)
            while len(self._entries) > self._capacity:
                self._entries.popitem(last=False)

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


_cache = _LruCache(_CACHE_CAPACITY)
_build_lock = threading.Lock()
_building: dict[tuple, Future] = {}


def load_analytics_v2(
    station: str,
    requested_cutoff: str | None,
    builder: Callable[[str, str | None], dict],
    namespace: str = "analytics-v2",
) -> dict:
    """签名未变时复用缓存的构建结果，否则调用 builder 重建并写入 LRU。

    缓存键 = (station, 解析后的 cutoff, revision_signature, 规则版本)。
    requested_cutoff 为 None 时按当天日期入键：无已确认业务日时 cutoff 解析为
    当天，跨天必须换键，避免隔夜后仍返回昨天的 cutoff。
    """
    signature = revision_signature(station)
    cutoff_key = requested_cutoff if requested_cutoff else date.today().isoformat()
    key = (str(paths.database_path().resolve()), namespace, station, cutoff_key, signature, ANALYTICS_RULES_VERSION)
    cached = _cache.get(key)
    if cached is not _MISS:
        return cached
    with _build_lock:
        # The preceding builder may have completed while we acquired the lock.
        cached = _cache.get(key)
        if cached is not _MISS:
            return cached
        pending = _building.get(key)
        owner = pending is None
        if owner:
            pending = Future()
            _building[key] = pending
    if not owner:
        return pending.result()
    try:
        result = builder(station, requested_cutoff)
        _cache.put(key, result)
        pending.set_result(result)
        return result
    except BaseException as exc:
        pending.set_exception(exc)
        raise
    finally:
        with _build_lock:
            _building.pop(key, None)


def clear_cache() -> None:
    """清空全部缓存条目（测试与运维调试用）。"""
    _cache.clear()


def cache_size() -> int:
    return len(_cache)


_warm_lock = threading.Lock()
_warm_running: set = set()


def warm_async(
    station: str,
    builder: Callable[[str, str | None], dict],
    *,
    requested_cutoff: str | None = None,
    namespace: str = 'analytics-v2',
) -> bool:
    """导入/确认后后台预热对应日期和用途的分析缓存。

    大库（两年百万订单）下首次全量构建可能需要数十秒；导入成功后立即
    在后台预构建，站长打开经营分析时即可命中热缓存。每站点同时只允许
    一个预热任务，重复调用直接返回 False。预热失败静默忽略——下一次
    前台请求仍会按需重建。
    """
    home = paths.application_root()
    warm_key = (str(home), station)
    with _warm_lock:
        if warm_key in _warm_running:
            return False
        _warm_running.add(warm_key)

    def _run() -> None:
        try:
            with paths.isolated_data_home(home):
                load_analytics_v2(station, requested_cutoff, builder, namespace=namespace)
        except Exception:
            pass
        finally:
            with _warm_lock:
                _warm_running.discard(warm_key)

    thread = threading.Thread(target=_run, daemon=True, name=f"analytics-warm-{station}")
    thread.start()
    return True
