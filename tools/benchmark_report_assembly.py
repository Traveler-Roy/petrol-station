"""Reproducible timings for report assembly history reads, never mutating live data.

测量销售日报三条路径（报表预览 / 保存人工快报 / 正式出报）在装配阶段读取
本站全部油品订单历史的成本，并拆解 fuel_price_tier_history / sales_history /
assemble_report_input 三段耗时。两种夹具：

  --fixture real      复制 runtime/data/petrol_station.db 到临时目录后测量（真实规模）；
  --fixture synthetic 合成 47 列、约 740B/条的真实形状油品订单，按业务日批量写入。

用法示例：
    .venv-check/bin/python tools/benchmark_report_assembly.py --fixture real --output build/history-perf-benchmark/report-assembly-real.json
    .venv-check/bin/python tools/benchmark_report_assembly.py --fixture synthetic --days 365 --orders-per-day 500 --output build/history-perf-benchmark/report-assembly-365d.json
"""

from __future__ import annotations

import argparse
from datetime import date, datetime, timedelta, timezone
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
from typing import Any

ROOT = Path(__file__).resolve().parents[1]

FUEL_PAYLOAD_KEYS = [
    "订单号",
    "支付时间",
    "支付方式",
    "应付金额",
    "优惠金额",
    "实付金额",
    "积分抵扣",
    "订单状态",
    "订单油站",
    "订单车牌号",
    "发票状态",
    "订单来源",
    "退款时间",
    "退款原因",
    "退款订单号",
    "客户子编号",
    "手机号",
    "客户姓名",
    "客户性别",
    "客户车牌号",
    "会员等级",
    "身份认证",
    "加油员",
    "是否混合支付订单",
    "枪号",
    "油号",
    "油量(升)",
    "Unnamed: 27",
    "挂牌价(元/升)",
    "单升优惠",
    "本次优惠价(元/升)",
    "价立减优惠",
    "优惠券优惠",
    "会员等级优惠",
    "满减优惠",
    "锁价卡优惠",
    "能链云支付券优惠",
    "线下优惠",
    "充值消费立减",
    "加油卡号",
    "实体卡号",
    "卡名称/客户主体",
    "消单状态",
    "分销员",
    "分销员手机号",
    "分佣",
    "消费备注",
]


def arguments():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--fixture", choices=("real", "synthetic"), default="synthetic")
    parser.add_argument("--days", type=int, default=8, help="synthetic 业务日数量")
    parser.add_argument(
        "--orders-per-day", type=int, default=500, help="synthetic 每日油品订单数"
    )
    parser.add_argument(
        "--station", default=None, help="real 夹具的站点名（默认取库内主站）"
    )
    parser.add_argument(
        "--business-date",
        default=None,
        help="real 夹具的业务日（默认取最近 confirmed 且含订单日）",
    )
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.fixture == "synthetic" and (
        args.days < 1 or args.orders_per_day < 1 or args.repeats < 1
    ):
        parser.error("Require positive days/orders-per-day/repeats")
    return args


def source_identity():
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=ROOT, text=True).strip()

    digest = hashlib.sha256()
    for path in sorted((ROOT / "src/petrol_station_app").glob("*.py")):
        digest.update(path.name.encode())
        digest.update(path.read_bytes())
    return {
        "commit": git("rev-parse", "HEAD"),
        "worktree_status": git("status", "--porcelain"),
        "python_source_sha256": digest.hexdigest(),
    }


def synthetic_payload(sequence: int, day: str, station: str) -> dict[str, Any]:
    """构造与真实导出同列集合、相近字节大小的合成油品订单。"""
    price = 6.19 + (sequence % 5) * 0.4
    volume = round(15 + sequence % 70 + (sequence % 9) / 9, 2)
    amount = round(volume * price, 2)
    values = {
        "订单号": f"PERF-NO-{sequence}",
        "支付时间": f"{day} {8 + sequence % 13:02d}:{sequence % 60:02d}:00",
        "支付方式": "微信" if sequence % 2 else "支付宝",
        "应付金额": amount,
        "优惠金额": 0,
        "实付金额": amount,
        "积分抵扣": 0,
        "订单状态": "已支付",
        "订单油站": station,
        "订单车牌号": "-",
        "发票状态": "待开票",
        "订单来源": "POS机",
        "退款时间": "-",
        "退款原因": "-",
        "退款订单号": "-",
        "客户子编号": f"PERF-C{sequence % 5000:06d}",
        "手机号": f"139{sequence % 100000000:08d}",
        "客户姓名": "合成客户",
        "客户性别": "未知",
        "客户车牌号": "-",
        "会员等级": "其他",
        "身份认证": "-",
        "加油员": "其他",
        "是否混合支付订单": "否",
        "枪号": f"{sequence % 8 + 1}号油枪",
        "油号": "92#车用汽油" if sequence % 3 else "95#车用汽油",
        "油量(升)": volume,
        "Unnamed: 27": "",
        "挂牌价(元/升)": round(price + 1.5, 2),
        "单升优惠": round(price + 1.5 - price, 2),
        "本次优惠价(元/升)": price,
        "价立减优惠": 0,
        "优惠券优惠": 0,
        "会员等级优惠": 0,
        "满减优惠": 0,
        "锁价卡优惠": 0,
        "能链云支付券优惠": 0,
        "线下优惠": 0,
        "充值消费立减": 0,
        "加油卡号": "-",
        "实体卡号": "-",
        "卡名称/客户主体": "-",
        "消单状态": "已消单",
        "分销员": "-",
        "分销员手机号": "-",
        "分佣": 0,
        "消费备注": "",
    }
    assert set(values) == set(FUEL_PAYLOAD_KEYS)
    return values


def seed_synthetic(station: str, days: int, orders_per_day: int) -> str:
    from petrol_station_app import database

    database.ensure_runtime_dirs()
    batch_id = f"report-perf-batch-{station}"
    created = "2026-01-01 00:00:00"
    start = date(2026, 1, 1)
    records = []
    sequence = 0
    with database.connect() as connection:
        connection.execute(
            "INSERT INTO order_import_batches(id, filename, file_hash, station_name, stored_path, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (
                batch_id,
                "perf.xlsx",
                f"perf-hash-{station}",
                station,
                "perf.xlsx",
                created,
            ),
        )
        for day_index in range(days):
            day = (start + timedelta(days=day_index)).isoformat()
            connection.execute(
                "INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)"
                " VALUES (?, ?, 'confirmed', ?, ?)",
                (station, day, created, created),
            )
            day_id = int(
                connection.execute(
                    "SELECT id FROM business_days WHERE station_name = ? AND business_date = ?",
                    (station, day),
                ).fetchone()["id"]
            )
            for order_index in range(orders_per_day):
                sequence += 1
                payload = synthetic_payload(sequence, day, station)
                records.append(
                    (
                        day_id,
                        batch_id,
                        "fuel",
                        payload["订单号"],
                        payload["支付时间"],
                        json.dumps(payload, ensure_ascii=False),
                        created,
                    )
                )
        connection.executemany(
            "INSERT OR IGNORE INTO order_records("
            "business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?)",
            records,
        )
    return (start + timedelta(days=days - 1)).isoformat()


def pick_real_business_day(station: str, requested: str | None) -> str:
    from petrol_station_app import database

    if requested:
        return requested
    with database.connect() as connection:
        row = connection.execute(
            """
            SELECT MAX(d.business_date) FROM business_days d
            WHERE d.station_name = ? AND d.status = 'confirmed'
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id AND r.order_type = 'fuel')
            """,
            (station,),
        ).fetchone()
    if not row or not row[0]:
        raise RuntimeError(f"站点 {station} 没有 confirmed 且含油品订单的业务日")
    return str(row[0])


def median(samples: list[float]) -> float:
    return statistics.median(samples) if samples else float("nan")


def worker(args) -> dict:
    identity = source_identity()
    sys.path.insert(0, str(ROOT / "src"))
    temp_home = Path(tempfile.mkdtemp(prefix="report-assembly-perf-"))
    os.environ["PETROL_STATION_HOME"] = str(temp_home)

    from petrol_station_app import report_service
    from petrol_station_app.business_day_query_service import BusinessDayQueryService
    from petrol_station_app.app import app

    sys.path.insert(0, str(ROOT / "tests"))
    from station_client import StationAwareTestClient

    seed_seconds = 0.0
    if args.fixture == "real":
        source_db = ROOT / "runtime" / "data" / "petrol_station.db"
        target_db = temp_home / "runtime" / "data" / "petrol_station.db"
        target_db.parent.mkdir(parents=True, exist_ok=True)
        started = time.perf_counter()
        # 用 SQLite 在线备份 API 拷贝一致性快照，避免直接文件拷贝撞上并发写入。
        source = sqlite3.connect(f"file:{source_db}?mode=ro", uri=True)
        target = sqlite3.connect(target_db)
        source.backup(target)
        target.close()
        source.close()
        seed_seconds = time.perf_counter() - started
        from petrol_station_app.station_settings_service import StationSettingsService
        settings = StationSettingsService().get()
        station = args.station or str(
            settings.get("active_station") or "盈曦建北加油站"
        )
    else:
        station = "REPORT-PERF"
        started = time.perf_counter()
        business_date = seed_synthetic(station, args.days, args.orders_per_day)
        seed_seconds = time.perf_counter() - started
        from petrol_station_app.station_settings_service import StationSettingsService
        settings_service = StationSettingsService()
        original = settings_service.get()
        settings_service.save(
            {
                **original,
                "stations": list(dict.fromkeys([*original["stations"], station])),
                "active_station": station,
            }
        )
    business_date = (
        pick_real_business_day(station, args.business_date)
        if args.fixture == "real"
        else business_date
    )

    with database.connect() as connection:
        stats = {
            "fuel_orders": connection.execute(
                "SELECT COUNT(*) FROM order_records r JOIN business_days d ON d.id = r.business_day_id"
                " WHERE d.station_name = ? AND r.order_type = 'fuel'",
                (station,),
            ).fetchone()[0],
            "business_days": connection.execute(
                "SELECT COUNT(*) FROM business_days WHERE station_name = ?", (station,)
            ).fetchone()[0],
            "db_bytes": connection.execute(
                "SELECT page_count * page_size FROM pragma_page_count(), pragma_page_size()"
            ).fetchone()[0],
        }

    preview_url = f"/api/business-days/{business_date}/report-preview"
    price_detail_url = f"/api/business-days/{business_date}/supplements/price_detail"
    price_detail_body = {
        "data": {"rows": [{"oil": "92#", "unit_price": 6.5, "today_volume": 1000.0}]}
    }

    def measure(client, method, url, **kwargs):
        started = time.perf_counter()
        response = client.request(method, url, **kwargs)
        return time.perf_counter() - started, response

    endpoints: dict[str, dict[str, Any]] = {}
    with StationAwareTestClient(app) as client:
        for key, method, url, kwargs in (
            ("report_preview", "GET", preview_url, {}),
            ("save_price_detail", "PUT", price_detail_url, {"json": price_detail_body}),
            (
                "generate_formal",
                "POST",
                "/api/reports/generate",
                {"json": {"business_date": business_date, "mode": "formal"}},
            ),
        ):
            cold, response = measure(client, method, url, **kwargs)
            if response.status_code != 200:
                raise RuntimeError(
                    f"{key}: HTTP {response.status_code} {response.text[:200]}"
                )
            hot = [
                measure(client, method, url, **kwargs)[0] for _ in range(args.repeats)
            ]
            endpoints[key] = {
                "cold_seconds": cold,
                "hot_median_seconds": median(hot),
                "hot_seconds": hot,
                "first_status": response.status_code,
            }

    from petrol_station_app.order_record_query_service import OrderRecordQueryService
    workbook = OrderRecordQueryService().load_business_day_workbook(station, business_date)
    from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService
    supplements = ManualSupplementQueryService().supplements_for_business_day(station, business_date)

    def assemble_once():
        return report_service.assemble_report_input(
            business_date,
            station,
            "preview",
            workbook,
            None,
            None,
            supplements,
            [],
        )

    breakdown: dict[str, Any] = {}
    for key, func in (
        (
            "fuel_price_tier_history",
            lambda: BusinessDayQueryService().fuel_price_tier_history(station),
        ),
        ("sales_history", lambda: report_service.sales_history(business_date, station)),
        ("assemble_report_input", assemble_once),
    ):
        samples = []
        for _ in range(args.repeats):
            started = time.perf_counter()
            func()
            samples.append(time.perf_counter() - started)
        breakdown[key] = {"median_seconds": median(samples), "seconds": samples}
    shift_input = assemble_once()
    breakdown["price_tier_history_rows"] = len(
        shift_input.get("price_tier_history") or []
    )
    breakdown["sales_history_days"] = len(shift_input.get("sales_history") or {})

    memory = {}
    if hasattr(os, "sysconf"):
        memory["host_physical_bytes"] = os.sysconf("SC_PHYS_PAGES") * os.sysconf(
            "SC_PAGE_SIZE"
        )
    result = {
        "schema_version": 1,
        "status": "measured_not_release_acceptance",
        "measured_at": datetime.now(timezone.utc).isoformat(),
        "source": identity,
        "environment": {
            "os": platform.platform(),
            "machine": platform.machine(),
            "logical_cpus": os.cpu_count(),
            "python": sys.version,
            "sqlite": sqlite3.sqlite_version,
            "memory": memory,
        },
        "fixture": {
            "kind": args.fixture,
            "station": station,
            "business_date": business_date,
            "seed_seconds": seed_seconds,
            "temp_home": str(temp_home),
            **(
                {"days": args.days, "orders_per_day": args.orders_per_day}
                if args.fixture == "synthetic"
                else {}
            ),
        },
        "data": stats,
        "endpoints": endpoints,
        "breakdown": breakdown,
        "limitations": [
            "TestClient 进程内测量，不含浏览器渲染与 Win7 真机差异",
            "synthetic 订单为合成数据，payload 列集合与字节大小对齐真实导出形状",
            "real 夹具为运行库拷贝，测量过程只读原库",
            "generate_formal 含数据库备份与 Excel 写出，不仅装配读取历史",
            "未做 OS 磁盘缓存冲刷，cold 为应用进程内首次调用",
        ],
    }
    shutil.rmtree(temp_home, ignore_errors=True)
    return result


def main():
    args = arguments()
    if args.worker:
        print(json.dumps(worker(args), ensure_ascii=False))
        return
    command = [sys.executable, str(Path(__file__).resolve()), "--worker", *sys.argv[1:]]
    output = subprocess.check_output(command, text=True)
    result = json.loads(output)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    data = result["data"]
    print(
        f"fixture={result['fixture']['kind']} station={result['fixture']['station']} "
        f"date={result['fixture']['business_date']} fuel_orders={data['fuel_orders']} "
        f"days={data['business_days']} db={data['db_bytes'] / 1024 / 1024:.1f}MB"
    )
    for key, metric in result["endpoints"].items():
        print(
            f"  {key:18s} cold={metric['cold_seconds'] * 1000:8.1f}ms  hot_median={metric['hot_median_seconds'] * 1000:8.1f}ms"
        )
    for key, metric in result["breakdown"].items():
        if isinstance(metric, dict) and "median_seconds" in metric:
            print(
                f"  {key:18s} median={metric['median_seconds'] * 1000:8.1f}ms  samples={[round(v * 1000, 1) for v in metric['seconds']]}"
            )
    print(f"json -> {args.output}")


if __name__ == "__main__":
    main()
