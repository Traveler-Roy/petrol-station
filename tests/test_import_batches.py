from datetime import date
from petrol_station_app.business_date_policy import BusinessDatePolicy

from pathlib import Path

import pandas as pd
import pytest

from petrol_station_app import paths
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_query_service import OrderImportQueryService
from petrol_station_app.order_import_workflow_service import OrderConflictError, OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.shift_workflow_service import ShiftWorkflowService

DEFAULT_STATION = "盈曦建北加油站"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 26))
        ),
    )


def _workbook(fuel_no: str = "F-1", recharge_no: str = "R-1", store_no: str = "S-1") -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": fuel_no, "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": recharge_no, "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": store_no, "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_list_import_batches_reports_filename_business_days_and_order_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    OrderImportWorkflowService().record(
        "second.xlsx",
        "hash-b",
        Path(tmp_path) / "second.xlsx",
        {"2026-06-26": _workbook("F-2", "R-2", "S-2")},
        DEFAULT_STATION,
        replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1},
    )

    batches = OrderImportQueryService().list_batches(DEFAULT_STATION)

    assert [batch["filename"] for batch in batches] == ["second.xlsx", "first.xlsx"]
    by_name = {batch["filename"]: batch for batch in batches}
    first = by_name["first.xlsx"]
    assert first["id"]
    assert first["created_at"]
    assert first["business_dates"] == ["2026-06-25"]
    assert first["order_counts"] == {"fuel": 1, "recharge": 1, "store": 1, "total": 3}
    assert by_name["second.xlsx"]["business_dates"] == ["2026-06-26"]
    assert by_name["second.xlsx"]["order_counts"]["total"] == 3


def test_delete_import_batch_removes_orders_updates_days_and_logs_warning(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = OrderImportWorkflowService().record("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    second = OrderImportWorkflowService().record(
        "second.xlsx",
        "hash-b",
        Path(tmp_path) / "second.xlsx",
        {"2026-06-25": _workbook("F-2", "R-2", "S-2")},
        DEFAULT_STATION,
        replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1},
    )

    result = OrderImportWorkflowService().delete(second[0]["import_batch_id"], DEFAULT_STATION,"删除错录来源",{"2026-06-25":2})

    assert result is not None
    assert result["filename"] == "second.xlsx"
    assert result["deleted_orders"] == 3
    assert result["business_dates"] == [{"business_date": "2026-06-25", "deleted_orders": 3, "remaining_orders": 3}]
    assert result["remaining_days"] == ["2026-06-25"]
    restored = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert [batch["filename"] for batch in OrderImportQueryService().list_batches(DEFAULT_STATION)] == ["first.xlsx"]
    deletion = next(item for item in OperationLogService().recent() if item["action"] == "orders_import_deleted")
    assert deletion["level"] == "warning"
    assert "second.xlsx" in deletion["detail"]

    OrderImportWorkflowService().delete(first[0]["import_batch_id"], DEFAULT_STATION,"删除剩余来源",{"2026-06-25":3})
    assert BusinessDayQueryService().days_with_orders(DEFAULT_STATION, 120) == []
    assert OrderImportWorkflowService().delete(first[0]["import_batch_id"], DEFAULT_STATION) is None


def test_business_day_data_flags_marks_days_with_shift_sessions(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    ShiftWorkflowService().save_draft("2026-06-25", {"gun_rows": [], "tank_rows": []}, DEFAULT_STATION, None)

    flags = BusinessDayQueryService().data_flags(DEFAULT_STATION, ["2026-06-25", "2026-06-27"])

    assert flags["2026-06-25"] == {"has_shift": True, "has_reports": False}
    assert flags["2026-06-27"] == {"has_shift": False, "has_reports": False}


def test_delete_import_batch_keeps_earlier_batch_orders_for_duplicate_order_numbers(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    overlapping = OrderWorkbook(
        path="second.xlsx",
        fuel=pd.DataFrame(
            [
                {"订单号": "F-1", "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"},
                {"订单号": "F-2", "支付时间": "2026-06-25 09:10:00", "油量(升)": 30, "油号": "95#"},
            ]
        ),
        recharge=pd.DataFrame([{"订单号": "R-1", "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": "S-2", "支付时间": "2026-06-25 10:30:00", "商品名称": "矿泉水", "数量": 2}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )
    second = OrderImportWorkflowService().record("second.xlsx", "hash-b", Path(tmp_path) / "second.xlsx", {"2026-06-25": overlapping}, DEFAULT_STATION,replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1})
    assert second[0]["inserted_orders"] == 2
    assert second[0]["duplicate_orders"] == 2

    result = OrderImportWorkflowService().delete(second[0]["import_batch_id"], DEFAULT_STATION,"删除错录来源",{"2026-06-25":2})

    assert result is not None
    assert result["deleted_orders"] == 2
    assert result["business_dates"][0]["remaining_orders"] == 3
    restored = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert restored.recharge["订单号"].tolist() == ["R-1"]
    assert restored.store["订单号"].tolist() == ["S-1"]


def test_same_order_key_with_different_content_rejects_entire_file(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record(
        "first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx",
        {"2026-06-25": _workbook()},
        DEFAULT_STATION,
        replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1},
    )
    changed = _workbook()
    changed.fuel.loc[0, "油量(升)"] = 99

    with pytest.raises(OrderConflictError) as captured:
        OrderImportWorkflowService().record(
            "changed.xlsx", "hash-b", Path(tmp_path) / "changed.xlsx",
            {"2026-06-25": changed},
            DEFAULT_STATION,
        )

    conflict = captured.value.conflicts[0]
    assert (conflict["business_date"], conflict["order_type"], conflict["order_no"]) == (
        "2026-06-25", "fuel", "F-1",
    )
    assert {item["field"] for item in conflict["differences"]} == {"油量(升)"}
    assert conflict["differences"][0]["existing"] == 20
    assert conflict["differences"][0]["incoming"] == 99
    assert [item["filename"] for item in OrderImportQueryService().list_batches(DEFAULT_STATION)] == ["first.xlsx"]
    restored = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    assert restored.fuel.iloc[0]["油量(升)"] == 20


def test_same_order_key_with_identical_content_remains_a_normal_duplicate(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record(
        "first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx",
        {"2026-06-25": _workbook()},
        DEFAULT_STATION,
        replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1},
    )

    result = OrderImportWorkflowService().record(
        "same-content.xlsx", "hash-b", Path(tmp_path) / "same-content.xlsx",
        {"2026-06-25": _workbook()},
        DEFAULT_STATION,
        replacement_reason="补充同日来源订单",expected_revisions={"2026-06-25":1},
    )

    assert result[0]["inserted_orders"] == 0
    assert result[0]["duplicate_orders"] == 3
