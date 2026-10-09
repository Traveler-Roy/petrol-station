"""Read-only regression check for the customer sample files under the PRD folder."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.business_days import split_order_workbook
from petrol_station_app.parser import load_order_workbook, validate_order_workbook
from petrol_station_app.references import parse_customer_reference


EXPECTED_DAYS = {"2026-06-25", "2026-06-26", "2026-06-27", "2026-06-28", "2026-06-29"}


def sample_root(project_root: Path) -> Path:
    candidates = [path for path in project_root.iterdir() if path.is_dir() and path.name.startswith("prd")]
    if not candidates:
        raise FileNotFoundError("Could not find the customer PRD data folder.")
    return candidates[0]


def order_summaries(root: Path) -> dict[str, dict]:
    result: dict[str, dict] = {}
    for path in sorted(root.rglob("*.xlsx")):
        validation = validate_order_workbook(path)
        if not validation.ok:
            continue
        for business_date, workbook in split_order_workbook(load_order_workbook(path), "08:00").items():
            summary = build_dashboard_summary(workbook)
            result[business_date] = {
                "source": str(path.relative_to(root)),
                "fuel_orders": summary.total_fuel_orders,
                "order_liters": round(summary.total_volume_liters, 2),
                "paid_amount": round(summary.paid_amount, 2),
            }
    return result


def references(root: Path) -> dict[str, dict[str, dict]]:
    result: dict[str, dict[str, dict]] = {}
    for folder in root.iterdir():
        if not folder.is_dir() or not folder.name.startswith("2026.6."):
            continue
        business_date = datetime.strptime(folder.name, "%Y.%m.%d").date().isoformat()
        result[business_date] = {}
        for path in folder.glob("*.xls"):
            parsed = parse_customer_reference(path)
            result[business_date][parsed["report_type"]] = parsed["summary"]
    return result


def main() -> int:
    root = sample_root(Path(__file__).resolve().parents[1])
    orders = order_summaries(root)
    baselines = references(root)
    missing = sorted(EXPECTED_DAYS - set(orders))
    if missing:
        raise SystemExit(f"Missing expected order business days: {', '.join(missing)}")

    result = []
    for business_date in sorted(EXPECTED_DAYS):
        sales = baselines.get(business_date, {}).get("sales_daily", {})
        shift = baselines.get(business_date, {}).get("shift_handover", {})
        if len(shift.get("guns", [])) != 22:
            raise SystemExit(f"{business_date}: expected 22 parsed gun rows, got {len(shift.get('guns', []))}")
        result.append(
            {
                "business_date": business_date,
                **orders[business_date],
                "reference_sales_liters": sales.get("total_volume_liters"),
                "reference_shift_walk_liters": shift.get("total_net_volume_liters"),
                "order_vs_sales_delta": round(orders[business_date]["order_liters"] - float(sales.get("total_volume_liters", 0)), 2),
                "parsed_guns": len(shift["guns"]),
            }
        )
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
