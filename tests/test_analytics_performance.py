"""经营分析 V2 缓存的性能测试。

合成夹具（不含任何真实客户数据）：客户编号为 PERF-Cxxxxx 的合成序列。
默认规模 2 万订单 / 60 业务日，普通 pytest 运行应在 10 秒内完成；
更大规模用 marker 运行：

    ANALYTICS_PERF_ORDERS=500000 ANALYTICS_PERF_DAYS=730 \\
        .venv-check/bin/python -m pytest -m large_scale -s
"""
from __future__ import annotations

import json
import os
import time
from datetime import date, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import analytics_cache, database
from petrol_station_app.app import app
from petrol_station_app.station_settings_service import StationSettingsService


def _scale(prefix: str, default_orders: int, default_days: int) -> tuple[int, int]:
    orders = int(os.environ.get(f"{prefix}_ORDERS", default_orders))
    days = int(os.environ.get(f"{prefix}_DAYS", default_days))
    return orders, days


def _seed_synthetic(station: str, total_orders: int, day_count: int) -> None:
    """直接 SQL 批量写入合成订单，全量 confirmed，避免走 Excel 导入路径。"""
    database.ensure_runtime_dirs()
    batch_id = f"perf-batch-{station}"
    created = "2026-01-01 00:00:00"
    start = date(2026, 1, 1)
    if total_orders < day_count or day_count < 1:
        raise ValueError("Performance fixture needs at least one order per business day")
    per_day, remainder = divmod(total_orders, day_count)
    customer_count = max(10, total_orders // 10)
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (batch_id, "perf.xlsx", f"perf-hash-{station}", station, "perf.xlsx", created),
        )
        records = []
        sequence = 0
        for day_index in range(day_count):
            day = (start + timedelta(days=day_index)).isoformat()
            connection.execute(
                "INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)"
                " VALUES (?, ?, 'confirmed', ?, ?)"
                " ON CONFLICT(station_name, business_date) DO UPDATE SET status = 'confirmed'",
                (station, day, created, created),
            )
            day_id = int(connection.execute(
                "SELECT id FROM business_days WHERE station_name = ? AND business_date = ?",
                (station, day),
            ).fetchone()["id"])
            for order_index in range(per_day + (1 if day_index < remainder else 0)):
                sequence += 1
                amount = 50 + sequence % 400
                payload = {
                    "订单号": f"PERF-NO-{sequence}",
                    "支付时间": f"{day} {8 + order_index % 12:02d}:{order_index % 60:02d}:00",
                    "支付方式": "微信" if sequence % 2 else "支付宝",
                    "应付金额": amount,
                    "实付金额": amount,
                    "优惠金额": 0,
                    "订单状态": "已支付",
                    "消单状态": "已消单",
                    "油号": "92#" if sequence % 3 else "95#",
                    "油量(升)": round(amount / 8.0, 2),
                    "客户子编号": f"PERF-C{sequence % customer_count:06d}",
                    "手机号": f"PHONE-{sequence % customer_count:06d}",
                }
                records.append((
                    day_id, batch_id, "fuel", f"PERF-NO-{sequence}", payload["支付时间"],
                    json.dumps(payload, ensure_ascii=False), created,
                ))
        connection.executemany(
            "INSERT OR IGNORE INTO order_records("
            "business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            records,
        )


def _activate(station: str) -> dict:
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    return original


def _measure(station: str, total_orders: int, day_count: int) -> dict:
    client = TestClient(app)
    analytics_cache.clear_cache()
    original = _activate(station)
    try:
        t0 = time.perf_counter()
        first = client.get("/api/analytics/overview")
        first_build = time.perf_counter() - t0
        assert first.status_code == 200

        t0 = time.perf_counter()
        second = client.get("/api/analytics/overview")
        overview_hit = time.perf_counter() - t0
        assert second.status_code == 200
        assert second.json() == first.json()

        t0 = time.perf_counter()
        page = client.get("/api/analytics/customers?page=1&page_size=20")
        customers_hit = time.perf_counter() - t0
        assert page.status_code == 200
        assert len(page.json()["items"]) == 20
        assert page.json()["total"] > 0
    finally:
        StationSettingsService().save(original)
        analytics_cache.clear_cache()
    timings = {
        "first_overview_build": first_build,
        "cached_overview_hit": overview_hit,
        "cached_customers_page1": customers_hit,
    }
    print(
        f"[perf] station={station} orders={total_orders} days={day_count} "
        f"首次构建 overview={first_build:.3f}s "
        f"缓存命中 overview={overview_hit:.4f}s "
        f"缓存命中 customers 第1页={customers_hit:.4f}s"
    )
    return timings


@pytest.fixture(scope="module")
def default_perf_station():
    total_orders, day_count = _scale("ANALYTICS_PERF", 20000, 60)
    station = f"PERF默认-{uuid4().hex[:8]}"
    t0 = time.perf_counter()
    _seed_synthetic(station, total_orders, day_count)
    seed_seconds = time.perf_counter() - t0
    print(f"[perf] 夹具写入 {total_orders} 订单 / {day_count} 业务日，耗时 {seed_seconds:.3f}s")
    return station, total_orders, day_count


def test_overview_first_build_then_cache_hits(default_perf_station):
    station, total_orders, day_count = default_perf_station
    timings = _measure(station, total_orders, day_count)
    # 缓存命中必须显著快于首次全量构建。
    assert timings["cached_overview_hit"] < timings["first_overview_build"] * 0.5
    assert timings["cached_customers_page1"] < timings["first_overview_build"] * 0.5


def test_synthetic_fixture_keeps_remainder_orders(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    _seed_synthetic("remainder", 17, 5)
    with database.connect() as connection:
        assert connection.execute("SELECT COUNT(*) FROM order_records").fetchone()[0] == 17
        assert connection.execute("SELECT COUNT(*) FROM business_days").fetchone()[0] == 5


@pytest.mark.large_scale
def test_large_scale_overview_and_cache_hits():
    total_orders, day_count = _scale("ANALYTICS_PERF_LARGE", 500000, 730)
    station = f"PERF大规模-{uuid4().hex[:8]}"
    t0 = time.perf_counter()
    _seed_synthetic(station, total_orders, day_count)
    print(f"[perf] 大规模夹具写入 {total_orders} 订单 / {day_count} 业务日，耗时 {time.perf_counter() - t0:.3f}s")
    timings = _measure(station, total_orders, day_count)
    assert timings["cached_overview_hit"] < timings["first_overview_build"] * 0.5
