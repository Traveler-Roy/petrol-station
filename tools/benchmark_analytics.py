"""Reproducible API timings with the existing synthetic fixture, never live data."""
from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
import hashlib
from importlib.metadata import version
import json
import os
from pathlib import Path
import platform
import runpy
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, default=20000)
    parser.add_argument("--days", type=int, default=60)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.days < 2 or args.orders < args.days or args.repeats < 2:
        parser.error("Require orders >= days >= 2 and repeats >= 2")
    return args


def source_identity():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()
    digest = hashlib.sha256()
    for path in sorted((ROOT / "src/petrol_station_app").glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return {"commit": git("rev-parse", "HEAD"), "worktree_status": git("status", "--porcelain"),
            "python_source_sha256": digest.hexdigest()}


def worker(args):
    identity = source_identity()
    sys.path.insert(0, str(ROOT / "src"))
    from fastapi.testclient import TestClient
    from petrol_station_app import analytics_cache, database
    from petrol_station_app.app import app

    # Reuse the regression fixture without importing conftest or its shared HOME.
    fixture = runpy.run_path(str(ROOT / "tests/test_analytics_performance.py"))
    station = "PERF-ISOLATED"
    started = time.perf_counter()
    fixture["_seed_synthetic"](station, args.orders, args.days)
    seed_seconds = time.perf_counter() - started
    fixture["_activate"](station)
    with database.connect() as connection:
        actual_orders = connection.execute("SELECT COUNT(*) FROM order_records").fetchone()[0]
        actual_days = connection.execute("SELECT COUNT(*) FROM business_days").fetchone()[0]
    assert actual_orders == args.orders and actual_days == args.days

    def measure(client, endpoint):
        started = time.perf_counter()
        response = client.get(endpoint)
        elapsed = time.perf_counter() - started
        if response.status_code != 200:
            raise RuntimeError(f"{endpoint}: HTTP {response.status_code}")
        return elapsed, response.json()

    def summary(samples):
        return {"seconds": samples, "median_seconds": statistics.median(samples),
                "max_seconds": max(samples)}

    with TestClient(app) as client:
        analytics_cache.clear_cache()
        cold, _ = measure(client, "/api/analytics/overview")
        hot = [measure(client, "/api/analytics/overview")[0] for _ in range(args.repeats)]
        analytics_cache.clear_cache()
        customer_cold, page = measure(client, "/api/analytics/customers?page=1&page_size=20")
        assert len(page["items"]) <= 20 and page["total"] > 0
        customer_hot = [measure(client, "/api/analytics/customers?page=1&page_size=20")[0]
                        for _ in range(args.repeats)]
        cutoff = (date(2026, 1, 1) + timedelta(days=args.days - 2)).isoformat()
        history, _ = measure(client, f"/api/analytics/overview?cutoff={cutoff}")

    memory = {}
    if hasattr(os, "sysconf"):
        memory["host_physical_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    try:
        import resource
        memory["process_peak_rss_raw"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        memory["process_peak_rss_unit"] = "bytes" if sys.platform == "darwin" else "KiB"
    except ImportError:
        memory["process_peak_rss_raw"] = None
    return {
        "schema_version": 1, "status": "measured_not_release_acceptance",
        "measured_at": datetime.now(timezone.utc).isoformat(), "source": identity,
        "environment": {"os": platform.platform(), "machine": platform.machine(),
            "cpu": platform.processor(), "logical_cpus": os.cpu_count(), "python": sys.version,
            "sqlite": sqlite3.sqlite_version, "memory": memory,
            "dependencies": {name: version(name) for name in ("pandas", "fastapi", "httpx", "numpy")}},
        "fixture": {"orders_requested": args.orders, "orders_actual": actual_orders,
            "days_actual": actual_days, "station": station, "seed_seconds": seed_seconds},
        "metrics": {"overview_cold_app_cache_seconds": cold, "overview_hot": summary(hot),
            "customer_cold_app_cache_seconds": customer_cold, "customer_hot": summary(customer_hot),
            "customer_page_items": len(page["items"]), "history_cutoff": cutoff,
            "history_first_request_seconds": history},
        "limitations": ["API only; not browser first paint", "No OS disk-cache flush",
            "Not EXE startup or Windows 7 acceptance", "No absolute latency SLA asserted"],
    }


def main():
    args = arguments()
    if args.worker:
        result = worker(args)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return
    args.output = args.output.resolve()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="petrol-perf-") as directory:
        env = dict(os.environ, PETROL_STATION_HOME=directory)
        subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker", "--orders", str(args.orders),
                        "--days", str(args.days), "--repeats", str(args.repeats), "--output", str(args.output)],
                       env=env, cwd=ROOT, check=True, timeout=1800)
    result = json.loads(args.output.read_text(encoding="utf-8"))
    print(json.dumps({"output": str(args.output), "fixture": result["fixture"], "metrics": result["metrics"]}, indent=2))


if __name__ == "__main__":
    main()
