"""Read-only five-day regression for the dispenser shift reports (加油站 综合班报表).

For each business day 2026-06-25 .. 2026-06-29 this script asserts:
  * the shift report parses to exactly 22 gun rows;
  * the shift label date matches the file/business date;
  * the summed gun volumes equal the verified totals;
  * no gun reports missed (漏传) volume.

It then prints a three-way comparison per day:
  班报走字 (shift report gun total) vs 客户油交接班表走字 (customer reference guns)
  vs 订单有效油量 (orders through parser/business_days/analytics code paths).

Known, acceptable differences (do NOT fail the run):
  * 班报毛走字 - 客户销售日报净销量 = 回罐补录, per day:
      2026-06-25: 1007.53 / 2026-06-26: 12.91 / 2026-06-27: 0.00 /
      2026-06-28: 0.11 / 2026-06-29: 4.23
  * 2026-06-29 客户油交接班表的合计行写错（15193.80），逐枪加总 15198.03 才是正确值；
    references 解析按逐枪加总，因此与客户表"合计行"差 4.23 属客户表自身错误。
  * 订单有效油量与净销量存在 0.70 ~ 1.56 升口径小差异（见 PRD §3.3）。

Exit code: 0 when every assertion passes, 1 otherwise.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.business_days import split_order_workbook
from petrol_station_app.parser import load_order_workbook, validate_order_workbook
from petrol_station_app.references import parse_customer_reference
from petrol_station_app.shift_report_parser import load_shift_report

PROJECT_ROOT = Path(__file__).resolve().parents[1]

# Primary data source: the dispenser exports on the operator's machine (WSL path).
SHIFT_REPORT_DIR = Path("/mnt/c/Users/Roy/Desktop/data/加油站 综合班报表")
# Fallback: the two samples committed under tests/fixtures (only 06-25 and 06-29).
FIXTURE_DIR = PROJECT_ROOT / "tests" / "fixtures"

EXPECTED_GUN_TOTALS = {
    "2026-06-25": 17124.09,
    "2026-06-26": 15269.75,
    "2026-06-27": 23063.86,
    "2026-06-28": 16299.61,
    "2026-06-29": 15198.03,
}

# 回罐补录（班报毛走字 - 客户销售日报净销量），已知合理差异，仅展示不判失败。
KNOWN_RETURN_OIL = {
    "2026-06-25": 1007.53,
    "2026-06-26": 12.91,
    "2026-06-27": 0.0,
    "2026-06-28": 0.11,
    "2026-06-29": 4.23,
}

GUN_COUNT = 22
MATCH_TOLERANCE = 0.02


def shift_report_sources() -> tuple[dict[str, Path], str]:
    """Return {business_date: path} and a note about which source was used."""
    primary: dict[str, Path] = {}
    if SHIFT_REPORT_DIR.is_dir():
        for path in sorted(SHIFT_REPORT_DIR.glob("*.xlsx")):
            try:
                business_date = datetime.strptime(path.stem, "%Y.%m.%d").date().isoformat()
            except ValueError:
                continue
            primary[business_date] = path
    if set(primary) == set(EXPECTED_GUN_TOTALS):
        return primary, f"primary: {SHIFT_REPORT_DIR}"
    fallback = {
        datetime.strptime(path.stem.replace("shift_report_", ""), "%Y-%m-%d").date().isoformat(): path
        for path in sorted(FIXTURE_DIR.glob("shift_report_*.xlsx"))
    }
    if not fallback:
        raise SystemExit(
            f"Shift report samples not found at {SHIFT_REPORT_DIR} or {FIXTURE_DIR}."
        )
    return fallback, f"fallback: {FIXTURE_DIR} (only {len(fallback)} fixture days available)"


def sample_root() -> Path:
    candidates = [path for path in PROJECT_ROOT.iterdir() if path.is_dir() and path.name.startswith("prd")]
    if not candidates:
        raise FileNotFoundError("Could not find the customer PRD data folder.")
    return candidates[0]


def order_liters_by_day(root: Path) -> dict[str, float]:
    result: dict[str, float] = {}
    for path in sorted(root.rglob("*.xlsx")):
        validation = validate_order_workbook(path)
        if not validation.ok:
            continue
        for business_date, workbook in split_order_workbook(load_order_workbook(path), "08:00").items():
            summary = build_dashboard_summary(workbook)
            result[business_date] = round(summary.total_volume_liters, 2)
    return result


def customer_reference_by_day(root: Path) -> dict[str, dict[str, float]]:
    result: dict[str, dict[str, float]] = {}
    for folder in root.iterdir():
        if not folder.is_dir() or not folder.name.startswith("2026.6."):
            continue
        business_date = datetime.strptime(folder.name, "%Y.%m.%d").date().isoformat()
        entry: dict[str, float] = {}
        for path in folder.glob("*.xls"):
            parsed = parse_customer_reference(path)
            if parsed["report_type"] == "shift_handover":
                entry["shift_walk_liters"] = parsed["summary"]["total_net_volume_liters"]
            elif parsed["report_type"] == "sales_daily":
                entry["sales_liters"] = parsed["summary"]["total_volume_liters"]
        result[business_date] = entry
    return result


def main() -> int:
    errors: list[str] = []
    sources, source_note = shift_report_sources()

    days: dict[str, dict] = {}
    for business_date in sorted(sources):
        report = load_shift_report(sources[business_date])
        gun_sum = round(sum(float(gun.get("volume") or 0) for gun in report.guns), 2)
        missed = [gun.get("gun_no") for gun in report.guns if float(gun.get("missed_volume") or 0) > 0]

        if len(report.guns) != GUN_COUNT:
            errors.append(f"{business_date}: expected {GUN_COUNT} gun rows, got {len(report.guns)}")
        if report.shift_date != business_date:
            errors.append(f"{business_date}: shift label date {report.shift_date!r} does not match file date")
        expected = EXPECTED_GUN_TOTALS[business_date]
        if abs(gun_sum - expected) > MATCH_TOLERANCE:
            errors.append(f"{business_date}: gun volume sum {gun_sum} != expected {expected}")
        if missed:
            errors.append(f"{business_date}: missed (漏传) volume on guns {missed}")

        days[business_date] = {"shift_report_liters": gun_sum}

    root = sample_root()
    orders = order_liters_by_day(root)
    references = customer_reference_by_day(root)

    comparison = []
    for business_date in sorted(days):
        shift_liters = days[business_date]["shift_report_liters"]
        customer_walk = references.get(business_date, {}).get("shift_walk_liters")
        sales_liters = references.get(business_date, {}).get("sales_liters")
        order_liters = orders.get(business_date)

        if customer_walk is None:
            errors.append(f"{business_date}: customer 油交接班表 reference not found")
        elif abs(shift_liters - customer_walk) > MATCH_TOLERANCE:
            errors.append(
                f"{business_date}: shift report {shift_liters} != customer walk {customer_walk}"
            )
        if order_liters is None:
            errors.append(f"{business_date}: no order workbook resolved to this business day")

        comparison.append(
            {
                "business_date": business_date,
                "shift_report_liters": shift_liters,
                "customer_shift_walk_liters": customer_walk,
                "order_liters": order_liters,
                "shift_vs_customer_walk": round(shift_liters - float(customer_walk or 0), 2),
                "shift_minus_sales_liters": round(shift_liters - float(sales_liters or 0), 2)
                if sales_liters is not None
                else None,
                "known_return_oil_liters": KNOWN_RETURN_OIL.get(business_date),
                "order_vs_sales_delta": round(float(order_liters or 0) - float(sales_liters or 0), 2)
                if sales_liters is not None and order_liters is not None
                else None,
            }
        )

    print(
        json.dumps(
            {
                "data_source": source_note,
                "notes": [
                    "shift_minus_sales_liters 为回罐补录差异，与 known_return_oil_liters 一致即属正常；",
                    "2026-06-29 客户油交接班表合计行写错（15193.80），逐枪加总 15198.03 为正确值；",
                    "order_vs_sales_delta 在 0.70~1.56 升区间为已知口径小差异。",
                ],
                "days": comparison,
                "errors": errors,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
