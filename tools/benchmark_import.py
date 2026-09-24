"""Reproducible import pipeline benchmarks with synthetic workbooks, never live data.

Measures the smart-import user flow end to end and per phase:

  upload staging -> Excel read -> format check -> business-date inference
  -> order parsing -> conflict comparison -> SQLite write -> customer metrics
  refresh -> preview/commit API totals -> post-commit page refresh requests.

Scenarios cover small/large workbooks, first/repeat imports, and empty/history
databases. History is seeded with direct SQL (same schema/triggers as real
imports) so the measured file still travels the real Excel import path.

Usage:
  python tools/benchmark_import.py --output /tmp/import-benchmark.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import sqlite3
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]

FUEL_ROWS_DEFAULT = 4000
RECHARGE_ROWS_DEFAULT = 400
STORE_ROWS_DEFAULT = 200
SMALL = {"fuel": 150, "recharge": 20, "store": 10}

FUEL_COLS = ["订单号", "支付时间", "支付方式", "应付金额", "优惠金额", "实付金额", "积分抵扣",
             "订单状态", "订单油站", "订单车牌号", "客户子编号", "手机号", "客户姓名", "客户车牌号",
             "加油员", "枪号", "油号", "油量(升)", "挂牌价(元/升)", "本次优惠价(元/升)",
             "加油卡号", "卡名称/客户主体", "消单状态", "分佣", "消费备注"]
RECHARGE_COLS = ["订单号", "支付时间", "支付方式", "应付金额", "优惠金额", "实付金额", "积分抵扣",
                 "订单状态", "订单油站", "客户子编号", "手机号", "客户姓名", "加油员",
                 "加油卡号", "开卡油站", "开卡时间", "卡类型", "卡名称"]
STORE_COLS = ["订单号", "支付时间", "支付方式", "应付金额", "优惠金额", "实付金额", "积分抵扣",
              "订单状态", "订单油站", "客户子编号", "手机号", "客户姓名", "加油员",
              "商品名称", "商品规格", "商品单价", "数量"]
FUEL_PAYLOAD_KEYS = FUEL_COLS + ["加油卡号", "卡名称/客户主体"]


def arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fuel-rows", type=int, default=FUEL_ROWS_DEFAULT)
    parser.add_argument("--recharge-rows", type=int, default=RECHARGE_ROWS_DEFAULT)
    parser.add_argument("--store-rows", type=int, default=STORE_ROWS_DEFAULT)
    parser.add_argument("--history-days", type=int, default=120)
    parser.add_argument("--history-rows-per-day", type=int, default=300)
    parser.add_argument("--cycles", type=int, default=3, help="repeat cycles per scenario for medians")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.cycles < 1:
        parser.error("Require cycles >= 1")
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


def make_workbook(path: Path, fuel_rows: int, recharge_rows: int, store_rows: int, day: str,
                  amount_offset: float = 0.0) -> None:
    """Synthetic order workbook with realistic width; timings never include customer data.

    amount_offset 生成同订单号、不同金额的变体，用于测量冲突检测路径。
    """
    import pandas as pd

    def frame(cols, n, prefix, hour_base):
        data = {}
        stamp_day = day.replace("-", "")
        for col in cols:
            if col == "订单号":
                data[col] = [f"{prefix}{stamp_day}{i:06d}" for i in range(n)]
            elif col == "支付时间":
                base = pd.Timestamp(f"{day} {hour_base}:00:00")
                data[col] = [(base + pd.Timedelta(minutes=7 * i)).strftime("%Y-%m-%d %H:%M:%S")
                             for i in range(n)]
            elif col in ("应付金额", "实付金额", "优惠金额", "积分抵扣", "挂牌价(元/升)",
                         "本次优惠价(元/升)", "商品单价"):
                data[col] = [round(100 + (i % 50) * 1.7 + amount_offset, 2) for i in range(n)]
            elif col == "油量(升)":
                data[col] = [round(10 + (i % 30) * 0.5, 2) for i in range(n)]
            elif col == "数量":
                data[col] = [(i % 3) + 1 for i in range(n)]
            elif col == "客户子编号":
                data[col] = [f"C{(i % 120):04d}" for i in range(n)]
            elif col == "手机号":
                data[col] = [f"138{i:08d}"[-11:] for i in range(n)]
            elif col == "枪号":
                data[col] = [str((i % 6) + 1) for i in range(n)]
            elif col == "油号":
                data[col] = ["92#" for i in range(n)]
            elif col == "分佣":
                data[col] = [0 for i in range(n)]
            else:
                data[col] = [f"{col}{i % 5}" for i in range(n)]
        return pd.DataFrame(data, columns=cols)

    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        frame(FUEL_COLS, fuel_rows, "F", "09").to_excel(writer, sheet_name="油品", index=False)
        frame(RECHARGE_COLS, recharge_rows, "R", "10").to_excel(writer, sheet_name="加油卡充值", index=False)
        frame(STORE_COLS, store_rows, "S", "11").to_excel(writer, sheet_name="便利店", index=False)


def seed_history_sql(connection: sqlite3.Connection, station: str, days: int, rows_per_day: int) -> None:
    """Direct SQL history seed: same tables/triggers as real imports, without Excel cost.

    历史日期远离被测目标日（2026-08-15/16），订单号用 H 前缀，避免与目标
    文件撞号造成冲突路径，保证测到的是真实导入路径。
    """
    import json as jsonlib
    from datetime import date, timedelta

    batch_id = "seed_batch_history"
    connection.execute(
        "INSERT OR IGNORE INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at)"
        " VALUES (?, 'seed.xlsx', 'seedhash00000000000000000000000000', ?, 'seed.xlsx', '2026-06-30 00:00:00')",
        (batch_id, station),
    )
    base = date(2026, 1, 1)
    for d in range(days):
        business_date = (base + timedelta(days=d)).isoformat()
        day_id = connection.execute(
            "INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)"
            " VALUES (?, ?, 'confirmed', '2026-06-30 00:00:00', '2026-06-30 00:00:00')",
            (station, business_date),
        ).lastrowid
        stamp = business_date.replace("-", "")
        records = []
        for i in range(rows_per_day):
            payload = {
                "订单号": f"H{stamp}{i:06d}", "支付时间": f"{business_date} 09:{i % 60:02d}:00",
                "支付方式": "现金", "应付金额": 150.5, "实付金额": 150.5, "订单状态": "已完成",
                "枪号": "1", "油号": "92#", "油量(升)": 25.0, "客户子编号": f"C{i % 120:04d}",
                "手机号": "13800000000", "客户车牌号": "粤B00000",
            }
            records.append((
                day_id, batch_id, "fuel", f"H{stamp}{i:06d}", payload["支付时间"],
                jsonlib.dumps(payload, ensure_ascii=False), "2026-06-30 00:00:00",
            ))
        connection.executemany(
            "INSERT OR IGNORE INTO order_records(business_day_id, import_batch_id, order_type, order_no,"
            " payment_time, payload_json, created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
            records,
        )
    connection.commit()


def log(message: str) -> None:
    print(f"[benchmark {time.strftime('%H:%M:%S')}] {message}", flush=True)


def worker(args):
    import threading
    import warnings

    warnings.filterwarnings("ignore")
    sys.path.insert(0, str(ROOT / "src"))

    import pandas as pd  # noqa: F401
    from fastapi.testclient import TestClient

    from petrol_station_app import analytics_cache, database
    from petrol_station_app.app import app
    from petrol_station_app.business_days import (
        infer_order_workbook_business_date,
        split_order_workbook,
    )
    from petrol_station_app.customer_metrics_service import CustomerMetricsService
    from petrol_station_app.order_import_workflow_service import (
        OrderImportWorkflowRepository,
        OrderImportWorkflowService,
        records_from_frame,
    )
    from petrol_station_app import parser as parser_mod
    from petrol_station_app.parser import inspect_order_workbook

    identity = source_identity()
    station = "BENCH-IMPORT"

    def fresh_home(tag: str) -> Path:
        home = Path(tempfile.mkdtemp(prefix=f"bench-import-{tag}-"))
        os.environ["PETROL_STATION_HOME"] = str(home)
        analytics_cache.clear_cache()
        return home

    def join_warm_threads():
        start = time.perf_counter()
        main = threading.current_thread()
        warm = [
            thread for thread in threading.enumerate()
            if thread is not main
            and (
                thread.name.startswith("analytics-warm")
                or thread.name.startswith("Thread-")
            )
        ]
        if warm:
            log(f"joining warm threads: {[t.name for t in warm]}")
        for thread in warm:
            thread.join(timeout=120)
        return time.perf_counter() - start

    def measure_components(home: Path, workbook_path: Path, day: str, repeat: bool) -> dict:
        """Mirror preview+commit internals with wrapped timers (no HTTP)."""
        timings: dict[str, float] = {}

        def timed(label, fn, *fn_args, **fn_kwargs):
            start = time.perf_counter()
            result = fn(*fn_args, **fn_kwargs)
            timings[label] = timings.get(label, 0.0) + time.perf_counter() - start
            return result

        staged = home / "component-staged.xlsx"
        start = time.perf_counter()
        shutil.copy2(workbook_path, staged)
        timings["staging_copy"] = time.perf_counter() - start

        validation, workbook = timed("inspect_workbook", inspect_order_workbook, staged)

        start = time.perf_counter()
        with pd.ExcelFile(staged) as excel_file:
            for label in ("油品", "加油卡充值", "便利店"):
                raw = excel_file.parse(sheet_name=label, header=None, nrows=1)
                columns = parser_mod._validated_header_columns(raw, label)
                frame = excel_file.parse(sheet_name=label, dtype=parser_mod._identity_dtypes(columns) or None)
                frame.columns = columns
                parser_mod._normalize_id_columns(frame).fillna("")
        timings["excel_read"] = time.perf_counter() - start

        original_row_check = parser_mod._row_content_errors

        def timed_row_check(sheet_label, frame):
            return timed("excel_format_check", original_row_check, sheet_label, frame)

        parser_mod._row_content_errors = timed_row_check
        try:
            timed("inspect_workbook_again", inspect_order_workbook, staged)
        finally:
            parser_mod._row_content_errors = original_row_check

        inference = timed("business_date_inference", infer_order_workbook_business_date, workbook, "08:00")
        split = timed("split_workbook", split_order_workbook, workbook, "08:00", inference.business_date)

        def parse_all():
            for business_workbook in split.values():
                records_from_frame(business_workbook.fuel)
                records_from_frame(business_workbook.recharge)
                records_from_frame(business_workbook.store)

        timed("order_parse", parse_all)

        service = OrderImportWorkflowService()
        originals = (
            OrderImportWorkflowRepository.orders_for_business_day,
            OrderImportWorkflowRepository.insert_orders,
            CustomerMetricsService.refresh_in_connection,
        )

        def wrap():
            def w_conflict(self, business_day_id):
                return timed("conflict_read", originals[0], self, business_day_id)

            def w_insert(self, records):
                return timed("sqlite_insert", originals[1], self, records)

            def w_metrics(self, connection, station_name, business_dates=None):
                return timed("metrics_refresh", originals[2], self, connection, station_name, business_dates)

            OrderImportWorkflowRepository.orders_for_business_day = w_conflict
            OrderImportWorkflowRepository.insert_orders = w_insert
            CustomerMetricsService.refresh_in_connection = w_metrics

        def unwrap():
            (OrderImportWorkflowRepository.orders_for_business_day,
             OrderImportWorkflowRepository.insert_orders,
             CustomerMetricsService.refresh_in_connection) = originals

        file_hash = hashlib.sha256(workbook_path.read_bytes()).hexdigest()
        wrap()
        try:
            log("  record(first)")
            timed("record_first", service.record, workbook_path.name, file_hash,
                  staged, split, station)
            if repeat:
                log("  record(repeat)")
                timed("record_repeat", service.record, workbook_path.name,
                      hashlib.sha256(f"repeat-{file_hash}".encode()).hexdigest(),
                      staged, split, station)
        finally:
            unwrap()
        return timings

    def measure_api(home: Path, client: TestClient, workbook_path: Path, day: str,
                    repeat: bool, cycles: int, sizes: dict) -> dict:
        """Full user flow through HTTP, plus the post-commit page refresh requests.

        repeat=True 时继续执行两类真实重复路径：
        - 相同文件哈希重复上传（预览判重、提交跳过）；
        - 同订单号改金额的新文件（预览正常、提交走冲突检测）。
        """

        def post_file(endpoint, file_path):
            with file_path.open("rb") as stream:
                response = client.post(
                    endpoint,
                    files={"files": (file_path.name, stream, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
                    data={"station": station},
                )
            return response

        def preview_commit(label, file_path):
            started = time.perf_counter()
            preview_resp = post_file("/api/smart-import/preview", file_path)
            totals.setdefault(f"{label}_preview", []).append(time.perf_counter() - started)
            assert preview_resp.status_code == 200, preview_resp.text[:400]
            preview = preview_resp.json()
            # 与前端一致：为预览中的全部文件提交选择（重复文件也带 selected），
            # 只有重复文件时提交才会走“整批跳过”而不是 422。
            selections = [
                {"file_id": item["id"], "selected": True}
                for item in preview["files"]
            ]
            started = time.perf_counter()
            commit_resp = client.post("/api/smart-import/commit", json={
                "preview_id": preview["preview_id"],
                "selections": selections,
            })
            totals.setdefault(f"{label}_commit", []).append(time.perf_counter() - started)
            assert commit_resp.status_code == 200, commit_resp.text[:400]
            return preview, commit_resp.json()

        totals: dict[str, list[float]] = {}
        detail: dict = {}
        for _ in range(cycles):
            preview, commit = preview_commit("api", workbook_path)
            detail = {"imported_count": commit.get("imported_count"),
                      "skipped_count": commit.get("skipped_count")}
            if detail["imported_count"] != 1:
                raise RuntimeError(
                    f"{workbook_path.name}: expected 1 imported file, "
                    f"got {detail} (conflict/duplicate path measured instead of real import)"
                )
            if repeat:
                # 1) 相同文件哈希重复上传：预览判重、提交跳过，不产生导入。
                _, repeat_commit = preview_commit("api_same_hash", workbook_path)
                if repeat_commit.get("imported_count") != 0:
                    raise RuntimeError(
                        f"{workbook_path.name}: same-hash re-upload should import 0, "
                        f"got {repeat_commit}"
                    )
                detail["same_hash_skipped"] = all(
                    item.get("status") != "imported" for item in repeat_commit.get("files", [])
                )
                # 2) 同订单号、不同金额的新文件：提交必须进入冲突检测。
                conflict_workbook = home / f"{workbook_path.stem}-conflict.xlsx"
                make_workbook(conflict_workbook, sizes["fuel"], sizes["recharge"],
                              sizes["store"], day, amount_offset=1.0)
                _, conflict_commit = preview_commit("api_conflict", conflict_workbook)
                if not conflict_commit.get("replacement_required"):
                    raise RuntimeError(
                        f"{conflict_workbook.name}: expected conflict detection, "
                        f"got {conflict_commit}"
                    )
                detail["conflict_detected"] = any(
                    item.get("status") == "conflict" for item in conflict_commit.get("files", [])
                )

        # Page-refresh requests fired by app.js refreshSmartImportAfterCommit.
        refresh = {}
        started = time.perf_counter()
        response = client.get("/api/business-days")
        refresh["business_days"] = time.perf_counter() - started
        assert response.status_code == 200
        started = time.perf_counter()
        response = client.get(f"/api/business-days/{day}?include_analytics=false")
        refresh["business_day_detail"] = time.perf_counter() - started
        assert response.status_code == 200
        started = time.perf_counter()
        response = client.get("/api/reports/history")
        refresh["reports_history"] = time.perf_counter() - started
        assert response.status_code == 200, response.text[:300]
        started = time.perf_counter()
        response = client.get("/api/imports")
        refresh["imports"] = time.perf_counter() - started
        assert response.status_code == 200
        detail["page_refresh"] = refresh
        detail["warm_v2_completion"] = join_warm_threads()
        detail["api_totals"] = {
            key: {"median_seconds": statistics.median(values), "samples": values}
            for key, values in totals.items()
        }
        return detail

    def run_scenario(tag, sizes, history, repeat) -> dict:
        results = {"sizes": sizes, "history": history, "repeat": repeat}

        def activate() -> None:
            from petrol_station_app.station_settings_service import StationSettingsService
            settings = StationSettingsService().get()
            StationSettingsService().save({
                **settings,
                "stations": [station],
                "active_station": station,
            })

        component_cycles = []
        api_cycles = []
        for cycle in range(args.cycles):
            log(f"{tag} cycle {cycle + 1}/{args.cycles}: init")
            home = fresh_home(f"{tag}-{cycle}")
            database.ensure_runtime_dirs()
            database.init_database()
            activate()
            if history:
                with database.connect() as connection:
                    seed_history_sql(connection, station, history["days"], history["rows_per_day"])
                with database.connect() as connection:
                    counts = connection.execute(
                        "SELECT COUNT(*) FROM order_records").fetchone()[0]
                results.setdefault("seeded_orders", counts)
            day = "2026-08-15"
            api_day = "2026-08-16"
            workbook_path = home / f"orders-{tag}.xlsx"
            make_workbook(workbook_path, sizes["fuel"], sizes["recharge"], sizes["store"], day)
            log(f"{tag} cycle {cycle + 1}: components")
            component_cycles.append(measure_components(home, workbook_path, day, repeat))
            # The API flow needs a never-imported workbook (component flow already
            # persisted `workbook_path`): same shape, different business day/hash.
            api_workbook = home / f"orders-{tag}-api.xlsx"
            make_workbook(api_workbook, sizes["fuel"], sizes["recharge"], sizes["store"], api_day)
            log(f"{tag} cycle {cycle + 1}: api")
            with TestClient(app) as client:
                api_cycles.append(
                    measure_api(home, client, api_workbook, api_day, repeat, cycles=1, sizes=sizes)
                )
            shutil.rmtree(home, ignore_errors=True)
        log(f"{tag} done")

        merged: dict[str, dict] = {}
        for cycle in component_cycles:
            for key, value in cycle.items():
                merged.setdefault(key, []).append(value)
        results["components"] = {
            key: {"median_seconds": statistics.median(values), "samples": values}
            for key, values in merged.items()
        }
        api_merged: dict[str, list] = {}
        for cycle in api_cycles:
            for key, value in cycle.get("page_refresh", {}).items():
                api_merged.setdefault(f"page_refresh.{key}", []).append(value)
            api_merged.setdefault("warm_v2_completion", []).append(cycle.get("warm_v2_completion", 0.0))
            for key, stats in cycle.get("api_totals", {}).items():
                api_merged.setdefault(key, []).append(stats["median_seconds"])
        results["api"] = {
            key: {"median_seconds": statistics.median(values), "samples": values}
            for key, values in api_merged.items()
        }
        results["imported_count"] = api_cycles[0].get("imported_count")
        results["skipped_count"] = api_cycles[0].get("skipped_count")
        for flag in ("same_hash_skipped", "conflict_detected"):
            values = [cycle[flag] for cycle in api_cycles if flag in cycle]
            if values:
                results[flag] = all(values)
        return results

    large = {"fuel": args.fuel_rows, "recharge": args.recharge_rows, "store": args.store_rows}
    history = {"days": args.history_days, "rows_per_day": args.history_rows_per_day}
    report = {
        "identity": identity,
        "python": platform.python_version(),
        "platform": platform.platform(),
        "sqlite": sqlite3.sqlite_version,
        "parameters": {
            key: (str(value) if isinstance(value, Path) else value)
            for key, value in vars(args).items()
        },
        "scenarios": {
            "small-empty-first": run_scenario("small-empty", SMALL, None, repeat=False),
            "small-empty-repeat": run_scenario("small-empty-rep", SMALL, None, repeat=True),
            "large-empty-first": run_scenario("large-empty", large, None, repeat=False),
            "large-empty-repeat": run_scenario("large-empty-rep", large, None, repeat=True),
            "small-history-first": run_scenario("small-history", SMALL, history, repeat=False),
            "large-history-first": run_scenario("large-history", large, history, repeat=False),
            "large-history-repeat": run_scenario("large-history-rep", large, history, repeat=True),
        },
    }
    return report


def main() -> None:
    args = arguments()
    if not args.worker:
        env = dict(os.environ)
        env["PYTHONWARNINGS"] = "ignore"
        completed = subprocess.run(
            [sys.executable, str(Path(__file__).resolve()), "--worker", *sys.argv[1:]],
            cwd=ROOT, env=env,
        )
        raise SystemExit(completed.returncode)
    report = worker(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"wrote {args.output}")
    for name, scenario in report["scenarios"].items():
        print(f"\n[{name}] imported={scenario.get('imported_count')}")
        for phase, stats in sorted(scenario["components"].items(),
                                    key=lambda item: -item[1]["median_seconds"]):
            print(f"  {phase:28s} {stats['median_seconds'] * 1000:9.1f} ms")
        for phase, stats in sorted(scenario.get("api", {}).items(),
                                    key=lambda item: -item[1]["median_seconds"]):
            print(f"  {phase:28s} {stats['median_seconds'] * 1000:9.1f} ms")


if __name__ == "__main__":
    main()
