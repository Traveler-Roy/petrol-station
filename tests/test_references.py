from datetime import date
from pathlib import Path

import pytest

import pandas as pd

from petrol_station_app.references import _shift_handover
from petrol_station_app.references import parse_customer_reference
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app import paths
from petrol_station_app.reference_import_service import ReferenceImportService


FIXTURES = Path(__file__).parent / "fixtures"
DEFAULT_STATION = "盈曦建北加油站"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 6, 26))))


def test_sales_daily_reference_extracts_customer_totals():
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    assert reference["report_type"] == "sales_daily"
    assert reference["summary"]["total_volume_liters"] == 16116.56
    assert reference["summary"]["traffic_count"] == 517
    assert reference["summary"]["oil_breakdown"]["92#"]["volume_liters"] == 10054.44


def test_customer_references_are_saved_as_read_only_business_day_baselines(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    ReferenceImportService().record(
        "2026-06-25",
        "sales_daily.xls",
        "sha256-sales",
        FIXTURES / "sales_daily.xls",
        reference,
        DEFAULT_STATION,
    )

    saved = ReferenceImportService().for_business_day("2026-06-25", DEFAULT_STATION)
    assert saved["sales_daily"]["summary"]["total_volume_liters"] == 16116.56
    assert saved["sales_daily"]["read_only"] is True


def test_reference_import_normalizes_non_padded_business_dates(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    reference = parse_customer_reference(FIXTURES / "sales_daily.xls")

    ReferenceImportService().record(
        "2026-6-25",
        "sales_daily.xls",
        "sha256-non-padded",
        FIXTURES / "sales_daily.xls",
        reference,
        DEFAULT_STATION,
    )

    assert "sales_daily" in ReferenceImportService().for_business_day("2026-06-25", DEFAULT_STATION)
    assert ReferenceImportService().for_business_day("2026-07-13", DEFAULT_STATION) == {}


def test_reference_reimport_refreshes_parsed_summary_without_changing_source_file(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = parse_customer_reference(FIXTURES / "sales_daily.xls")
    ReferenceImportService().record("2026-06-25", "sales_daily.xls", "same-file", FIXTURES / "sales_daily.xls", original, DEFAULT_STATION)

    refreshed = {
        **original,
        "summary": {**original["summary"], "total_volume_liters": 16117.0},
    }
    ReferenceImportService().record("2026-06-25", "sales_daily.xls", "same-file", FIXTURES / "sales_daily.xls", refreshed, DEFAULT_STATION)

    saved = ReferenceImportService().for_business_day("2026-06-25", DEFAULT_STATION)["sales_daily"]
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
