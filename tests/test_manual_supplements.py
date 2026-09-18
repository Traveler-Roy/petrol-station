from pathlib import Path

from petrol_station_app import paths
from petrol_station_app.manual_supplement_query_service import (
    ManualSupplementQueryService,
    ManualSupplementWriteService,
)

DEFAULT_STATION = "盈曦建北加油站"


def test_manual_supplements_are_saved_by_business_day_and_category(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = ManualSupplementWriteService().save(
        "2026-06-25",
        "non_oil",
        {"cash_amount": 891.7, "payment_method": "现金"},
        recorded_by="财务A",
        reason="便利店 POS 班结",
        station_name=DEFAULT_STATION,
        expected_revision=None,
    )

    assert saved["category"] == "non_oil"
    assert saved["data"]["cash_amount"] == 891.7
    restored = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, "2026-06-25")
    assert restored["non_oil"]["recorded_by"] == "财务A"
    assert restored["non_oil"]["reason"] == "便利店 POS 班结"


def test_return_oil_supplement_is_saved_by_oil_rows(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = ManualSupplementWriteService().save(
        "2026-06-25",
        "return_oil",
        {"rows": [{"oil": "92#", "liters": 12.5}, {"oil": "0#", "liters": 3}], "cash_actual": 5000, "note": "回罐补录"},
        recorded_by="站长",
        reason="回罐记录单",
        station_name=DEFAULT_STATION,
        expected_revision=None,
    )

    assert saved["category"] == "return_oil"
    assert saved["data"]["rows"] == [{"oil": "92#", "liters": 12.5}, {"oil": "0#", "liters": 3}]
    assert saved["data"]["cash_actual"] == 5000
    restored = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, "2026-06-25")
    assert restored["return_oil"]["recorded_by"] == "站长"
