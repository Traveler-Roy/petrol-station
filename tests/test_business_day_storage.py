import pytest

from datetime import date
from petrol_station_app.business_date_policy import BusinessDatePolicy

from pathlib import Path

import pandas as pd

from petrol_station_app import paths
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.business_days import split_order_workbook
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.reference_import_service import ReferenceImportService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_report_parser import load_shift_report

DEFAULT_STATION = "盈曦建北加油站"
DEFAULT_HISTORY_LIMIT = 120

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 7, 13))
        ),
    )


def _workbook() -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": "F-1", "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": "R-1", "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": "S-1", "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_order_import_persists_structured_rows_and_deduplicates_orders(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    workbook = _workbook()

    first = OrderImportWorkflowService().record(
        filename="source.xlsx",
        file_hash="hash-a",
        stored_path=Path(tmp_path) / "source.xlsx",
        business_workbooks={"2026-06-25": workbook},
        station_name=DEFAULT_STATION,
    )
    second = OrderImportWorkflowService().record(
        filename="source-copy.xlsx",
        file_hash="hash-b",
        stored_path=Path(tmp_path) / "source-copy.xlsx",
        business_workbooks={"2026-06-25": workbook},
        station_name=DEFAULT_STATION,
    )

    assert first[0]["inserted_orders"] == 3
    assert second[0]["duplicate_orders"] == 3
    restored = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert restored.recharge["订单号"].tolist() == ["R-1"]
    assert restored.store["订单号"].tolist() == ["S-1"]


def test_order_import_marks_an_identical_source_file_as_a_file_duplicate(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    workbook = _workbook()

    OrderImportWorkflowService().record("source.xlsx", "same-hash", Path(tmp_path) / "source.xlsx", {"2026-06-25": workbook}, DEFAULT_STATION)
    repeated = OrderImportWorkflowService().record("source.xlsx", "same-hash", Path(tmp_path) / "source.xlsx", {"2026-06-25": workbook}, DEFAULT_STATION)

    assert repeated[0]["file_duplicate"] is True
    assert repeated[0]["inserted_orders"] == 0


def test_business_day_picker_excludes_days_without_imported_orders(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    ReferenceImportService().record(
        "2026-07-13",
        "sales_daily.xls",
        "reference-only",
        Path(tmp_path) / "sales_daily.xls",
        {"report_type": "sales_daily", "summary": {"total_volume_liters": 1}},
        DEFAULT_STATION,
    )
    OrderImportWorkflowService().record("source.xlsx", "hash-a", Path(tmp_path) / "source.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)

    assert [row["business_date"] for row in BusinessDayQueryService().days_with_orders(DEFAULT_STATION, DEFAULT_HISTORY_LIMIT)] == ["2026-06-25"]


def test_business_day_history_metadata_aggregates_sources_and_keeps_boundary_assignment(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    monkeypatch.setattr(BusinessDatePolicy,"__init__",lambda self,today=None:setattr(self,"today",today or (lambda:date(2026,7,30))))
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
    OrderImportWorkflowService().record(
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
    OrderImportWorkflowService().record(
        "later.xlsx", "history-later", tmp_path / "later.xlsx", {"2026-07-27": later}, station,
        replacement_reason="补充核对同日订单",expected_revisions={"2026-07-27":1}
    )
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    ShiftReportImportService().record(
        "shift.xlsx",
        "history-shift",
        FIXTURES / "shift_report_2026-06-25.xlsx",
        report,
        business_date="2026-07-27",
        station_name=station,
    )
    ShiftReportImportService().confirm("2026-07-27", "", station,"核对班报",1)

    # Shift-only days remain manageable in history; reference-only days stay hidden.
    ShiftReportImportService().record(
        "shift-only.xlsx",
        "history-shift-only",
        FIXTURES / "shift_report_2026-06-25.xlsx",
        report,
        business_date="2026-07-28",
        station_name=station,
    )
    ReferenceImportService().record(
        "2026-07-29",
        "reference.xls",
        "history-reference-only",
        tmp_path / "reference.xls",
        {"report_type": "sales_daily", "summary": {}},
        station,
    )
    OrderImportWorkflowService().record(
        "other.xlsx", "history-other", tmp_path / "other.xlsx", {"2026-07-30": _workbook()}, "另一站"
    )

    rows = BusinessDayQueryService().history_metadata(station, DEFAULT_HISTORY_LIMIT)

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
    assert BusinessDayQueryService().history_metadata("另一站", DEFAULT_HISTORY_LIMIT)[0]["business_date"] == "2026-07-30"
