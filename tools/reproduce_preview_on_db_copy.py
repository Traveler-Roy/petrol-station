"""Read and save a report preview against an isolated SQLite backup.

Usage: python tools/reproduce_preview_on_db_copy.py /path/to/petrol_station.db
The source database is opened read-only; all API writes target a temporary copy.
"""
from __future__ import annotations

import asyncio
import os
from pathlib import Path
import sqlite3
import sys
from tempfile import TemporaryDirectory
from urllib.parse import quote

import httpx


async def verify_copy(app, days) -> None:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://isolated.test") as client:
        health = await client.get("/api/health")
        print(f"Isolated health={health.status_code}", flush=True)
        for station, date in days:
            print(f"Checking isolated preview date={date}", flush=True)
            url = f"/api/business-days/{quote(date, safe='')}/report-preview"
            headers = {"X-Station": quote(station, safe="")}
            before = await client.get(url, headers=headers)
            if before.status_code != 200:
                continue
            payload = before.json()
            block = payload.get("handover", {}).get("classified_block") or {}
            rows = block.get("rows") or []
            if not rows:
                continue
            normalized = []
            for row in rows:
                values = [item.get("value") for item in row]
                if len(values) < 10 or not values[0] or not values[1]:
                    break
                normalized.append(dict(
                    oil=values[0], unit_price=values[1], walk_volume=values[2],
                    returned=values[3], cash=values[5], ic_card=values[6],
                    bank_card=values[7], third_party=values[8], other=values[9],
                ))
            if len(normalized) != len(rows):
                continue
            revision = (payload.get("supplements", {}).get("classified_sales") or {}).get("revision") or 0
            save = await client.put(
                f"/api/business-days/{quote(date, safe='')}/supplements/classified_sales",
                headers=headers,
                json={
                    "data": {"rows": normalized, "confirmed": False, "status": "draft", "imbalance_note": "", "note": "", "revision_reason": ""},
                    "recorded_by": "隔离复现", "reason": "报表预览副本验收", "expected_revision": revision,
                },
            )
            after = await client.get(url, headers=headers)
            print(f"copy_only date={date} get_before={before.status_code} put={save.status_code} get_after={after.status_code}")
            if save.status_code != 200:
                print(f"save_detail={save.json().get('detail')}")
            if save.status_code != 200 or after.status_code != 200:
                raise SystemExit(1)
            return
    raise RuntimeError("No business day in the copy had a complete classified preview row")


def main(source: Path) -> None:
    if not source.is_file():
        raise FileNotFoundError(source)
    with TemporaryDirectory(prefix="petrol-preview-copy-") as isolated:
        target = Path(isolated) / "runtime" / "data" / "petrol_station.db"
        target.parent.mkdir(parents=True)
        print("Copying source database through SQLite backup", flush=True)
        original = sqlite3.connect(f"file:{source.as_posix()}?mode=ro", uri=True)
        copy = sqlite3.connect(target)
        try:
            original.backup(copy)
        finally:
            copy.close()
            original.close()
        print("Database copy ready; starting isolated API", flush=True)

        os.environ["PETROL_STATION_HOME"] = isolated
        from petrol_station_app.app import app
        from petrol_station_app.database import ensure_runtime_dirs

        print("Initializing database copy", flush=True)
        ensure_runtime_dirs()
        print("Database copy initialized", flush=True)

        connection = sqlite3.connect(target)
        days = connection.execute(
            "SELECT station_name, business_date FROM business_days ORDER BY business_date DESC"
        ).fetchall()
        connection.close()
        asyncio.run(verify_copy(app, days))


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
