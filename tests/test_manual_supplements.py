"""Manual supplement persistence: business-day scoped facts and classified caliber."""

from pathlib import Path

import pytest

from petrol_station_app import paths
from petrol_station_app.manual_supplement_query_service import (
    ManualSupplementQueryService,
    ManualSupplementWriteService,
)
from petrol_station_app.manual_supplement_service import (
    ManualSupplementService,
    SupplementValidationError,
)

DEFAULT_STATION = "盈曦建北加油站"


@pytest.fixture(autouse=True)
def recent_supplement_fixtures(monkeypatch):
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    monkeypatch.setattr(BusinessDatePolicy, '__init__', lambda self, today=None: setattr(
        self, 'today', today or (lambda: date(2026, 6, 25))))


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


def test_report_signatures_save_trimmed_names_and_explicit_blank(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    saved = ManualSupplementService().save(
        DEFAULT_STATION, "2026-06-25", "report_signatures",
        {"handover_leader": "  张三  ", "bookkeeper": ""},
        recorded_by="报表录入", reason="核对签字栏",
    )["supplement"]
    assert saved["data"] == {"handover_leader": "张三", "bookkeeper": ""}
    restored = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, "2026-06-25")
    assert restored["report_signatures"]["data"] == saved["data"]


@pytest.mark.parametrize("invalid", [
    {"unknown": "张三"}, {"cashier": 123}, {"cashier": "a" * 51},
    {"cashier": "张三\n李四"}, {},
])
def test_report_signatures_reject_invalid_names(invalid):
    with pytest.raises(SupplementValidationError, match="报表签字人员"):
        ManualSupplementService().save(DEFAULT_STATION, "2026-06-25", "report_signatures", invalid)


def test_classified_sales_walk_volume_is_primary_manual_input(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = ManualSupplementService().save(
        DEFAULT_STATION,
        "2026-06-25",
        "classified_sales",
        {"rows": [{"oil": "92#", "unit_price": 6.03, "walk_volume": 1507.88, "returned": 707.53, "cash": 800.35}]},
        recorded_by="客户",
        reason="按客户实际表整表填写",
    )

    row = saved["supplement"]["data"]["rows"][0]
    assert row["walk_volume"] == 1507.88
    assert row["net_volume"] == 800.35  # 净销量=总走字数-回罐，随保存持久化
    restored = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, "2026-06-25")
    restored_row = restored["classified_sales"]["data"]["rows"][0]
    assert restored_row["walk_volume"] == 1507.88
    assert restored_row["net_volume"] == 800.35


def test_classified_sales_legacy_net_volume_still_derives_walk(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")

    saved = ManualSupplementService().save(
        DEFAULT_STATION,
        "2026-06-25",
        "classified_sales",
        {"rows": [{"oil": "92#", "unit_price": 6.03, "net_volume": 800.35, "returned": 707.53, "cash": 800.35}]},
        recorded_by="客户",
    )

    row = saved["supplement"]["data"]["rows"][0]
    assert row["net_volume"] == 800.35
    assert row["walk_volume"] == 1507.88  # 旧格式按 回罐+净销量 推导，数值口径不变


def test_classified_sales_rejects_returned_above_walk_and_missing_volumes(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    service = ManualSupplementService()

    with pytest.raises(SupplementValidationError, match="回罐不能大于总走字数"):
        service.save(
            DEFAULT_STATION,
            "2026-06-25",
            "classified_sales",
            {"rows": [{"oil": "92#", "unit_price": 6.03, "walk_volume": 10, "returned": 20}]},
        )
    with pytest.raises(SupplementValidationError, match="需填写总走字数或净销量"):
        service.save(
            DEFAULT_STATION,
            "2026-06-25",
            "classified_sales",
            {"rows": [{"oil": "92#", "unit_price": 6.03}]},
        )
