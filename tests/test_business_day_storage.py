from pathlib import Path

import pandas as pd

from petrol_station_app.business_days import split_order_workbook
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app import storage


FIXTURES = Path(__file__).parent / "fixtures"


def _workbook() -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": "F-1", "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": "R-1", "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": "S-1", "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_order_import_persists_structured_rows_and_deduplicates_orders(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    workbook = _workbook()

    first = storage.record_order_import(
        filename="source.xlsx",
        file_hash="hash-a",
        stored_path=Path(tmp_path) / "source.xlsx",
        business_workbooks={"2026-06-25": workbook},
    )
    second = storage.record_order_import(
        filename="source-copy.xlsx",
        file_hash="hash-b",
        stored_path=Path(tmp_path) / "source-copy.xlsx",
        business_workbooks={"2026-06-25": workbook},
    )

    assert first[0]["inserted_orders"] == 3
    assert second[0]["duplicate_orders"] == 3
    restored = storage.load_business_day_workbook("2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert restored.recharge["订单号"].tolist() == ["R-1"]
    assert restored.store["订单号"].tolist() == ["S-1"]


def test_order_import_marks_an_identical_source_file_as_a_file_duplicate(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    workbook = _workbook()

    storage.record_order_import("source.xlsx", "same-hash", Path(tmp_path) / "source.xlsx", {"2026-06-25": workbook})
    repeated = storage.record_order_import("source.xlsx", "same-hash", Path(tmp_path) / "source.xlsx", {"2026-06-25": workbook})

    assert repeated[0]["file_duplicate"] is True
    assert repeated[0]["inserted_orders"] == 0


def test_business_day_picker_excludes_days_without_imported_orders(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_reference_import(
        "2026-07-13",
        "sales_daily.xls",
        "reference-only",
        Path(tmp_path) / "sales_daily.xls",
        {"report_type": "sales_daily", "summary": {"total_volume_liters": 1}},
    )
    storage.record_order_import("source.xlsx", "hash-a", Path(tmp_path) / "source.xlsx", {"2026-06-25": _workbook()})

    assert [row["business_date"] for row in storage.business_days()] == ["2026-06-25"]


def test_business_day_history_metadata_aggregates_sources_and_keeps_boundary_assignment(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    station = "历史聚合站"
    raw = OrderWorkbook(
        path="boundary.xlsx",
        fuel=pd.DataFrame([
            {
                "订单号": "F-075943",
                "支付时间": "2026-07-28 07:59:43",
                "支付方式": "微信",
                "实付金额": 80,
                "油量(升)": 10,
                "油号": "92#",
            }
        ]),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )
    split = split_order_workbook(raw, "08:00")
    assert list(split) == ["2026-07-27"]
    storage.record_order_import(
        "boundary.xlsx", "history-boundary", tmp_path / "boundary.xlsx", split, station
    )

    later = OrderWorkbook(
        path="later.xlsx",
        fuel=pd.DataFrame([
            {
                "订单号": "F-080001",
                "支付时间": "2026-07-28 08:00:01",
                "支付方式": "现金",
                "实付金额": 40,
                "油量(升)": 5,
                "油号": "92#",
            }
        ]),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )
    storage.record_order_import(
        "later.xlsx", "history-later", tmp_path / "later.xlsx", {"2026-07-27": later}, station
    )
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    storage.record_shift_report_import(
        "shift.xlsx",
        "history-shift",
        FIXTURES / "shift_report_2026-06-25.xlsx",
        report,
        business_date="2026-07-27",
        station_name=station,
    )
    storage.confirm_shift_report("2026-07-27", station_name=station)

    # Shift-only days remain manageable in history; reference-only days stay hidden.
    storage.record_shift_report_import(
        "shift-only.xlsx",
        "history-shift-only",
        FIXTURES / "shift_report_2026-06-25.xlsx",
        report,
        business_date="2026-07-28",
        station_name=station,
    )
    storage.record_reference_import(
        "2026-07-29",
        "reference.xls",
        "history-reference-only",
        tmp_path / "reference.xls",
        {"report_type": "sales_daily", "summary": {}},
        station,
    )
    storage.record_order_import(
        "other.xlsx", "history-other", tmp_path / "other.xlsx", {"2026-07-30": _workbook()}, "另一站"
    )

    rows = storage.business_day_history_metadata(station)

    assert [item["business_date"] for item in rows] == ["2026-07-28", "2026-07-27"]
    shift_only = rows[0]
    assert shift_only["order_count"] == 0
    assert shift_only["has_shift_report"] is True
    assert shift_only["source_count"] == 1
    row = rows[1]
    assert row["business_date"] == "2026-07-27"
    assert row["status"] == "confirmed"
    assert row["shift_report_mode"] == "available"
    assert row["updated_at"]
    assert row["order_count"] == 2
    assert row["first_payment_time"] == "2026-07-28 07:59:43"
    assert row["last_payment_time"] == "2026-07-28 08:00:01"
    assert row["has_shift_report"] is True
    assert row["source_count"] == 3
    assert storage.business_day_history_metadata("另一站")[0]["business_date"] == "2026-07-30"
