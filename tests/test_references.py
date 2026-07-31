from pathlib import Path

import pandas as pd

from petrol_station_app.references import _shift_handover
from petrol_station_app.references import parse_customer_reference
from petrol_station_app import storage


FIXTURES = Path(__file__).parent / "fixtures"


def test_sales_daily_reference_extracts_customer_totals():
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    assert reference["report_type"] == "sales_daily"
    assert reference["summary"]["total_volume_liters"] == 16116.56
    assert reference["summary"]["traffic_count"] == 517
    assert reference["summary"]["oil_breakdown"]["92#"]["volume_liters"] == 10054.44


def test_customer_references_are_saved_as_read_only_business_day_baselines(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    storage.record_reference_import(
        "2026-06-25",
        "sales_daily.xls",
        "sha256-sales",
        FIXTURES / "sales_daily.xls",
        reference,
    )

    saved = storage.references_for_business_day("2026-06-25")
    assert saved["sales_daily"]["summary"]["total_volume_liters"] == 16116.56
    assert saved["sales_daily"]["read_only"] is True


def test_reference_import_normalizes_non_padded_business_dates(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    storage.record_reference_import(
        "2026-6-25",
        "sales_daily.xls",
        "sha256-non-padded",
        FIXTURES / "sales_daily.xls",
        reference,
    )

    assert "sales_daily" in storage.references_for_business_day("2026-06-25")
    assert storage.references_for_business_day("2026-07-13") == {}


def test_reference_reimport_refreshes_parsed_summary_without_changing_source_file(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = parse_customer_reference(FIXTURES / "sales_daily.xls")
    storage.record_reference_import("2026-06-25", "sales_daily.xls", "same-file", FIXTURES / "sales_daily.xls", original)

    refreshed = {
        **original,
        "summary": {**original["summary"], "total_volume_liters": 16117.0},
    }
    storage.record_reference_import("2026-06-25", "sales_daily.xls", "same-file", FIXTURES / "sales_daily.xls", refreshed)

    saved = storage.references_for_business_day("2026-06-25")["sales_daily"]
    assert saved["summary"]["total_volume_liters"] == 16117.0
    assert saved["stored_path"].endswith("sales_daily.xls")
    assert saved["read_only"] is True


def test_shift_reference_stops_at_the_end_of_the_gun_reading_section():
    frame = pd.DataFrame(
        [
            ["油枪走字", "", "", "", "", "", "", "", "", ""],
            ["品种", "枪号", "接班字码", "交班字码", "走字数", "品种", "枪号", "接班字码", "交班字码", "走字数"],
            ["92#", 1, 100, 150, 50, "95#", 13, 200, 260, 60],
            ["品种", "走字数", "回罐", "", "", "", "", "", "", ""],
            ["92#", 999, 1, 2, 999, "", "", "", "", ""],
        ]
    )

    summary = _shift_handover(frame)

    assert [item["gun_no"] for item in summary["guns"]] == [1, 13]
    assert summary["total_net_volume_liters"] == 110
