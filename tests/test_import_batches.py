from pathlib import Path

import pandas as pd

from petrol_station_app.models import OrderWorkbook
from petrol_station_app import storage


def _workbook(fuel_no: str = "F-1", recharge_no: str = "R-1", store_no: str = "S-1") -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": fuel_no, "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": recharge_no, "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": store_no, "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_list_import_batches_reports_filename_business_days_and_order_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_order_import("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()})
    storage.record_order_import(
        "second.xlsx",
        "hash-b",
        Path(tmp_path) / "second.xlsx",
        {"2026-06-26": _workbook("F-2", "R-2", "S-2")},
    )

    batches = storage.list_import_batches()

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
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = storage.record_order_import("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()})
    second = storage.record_order_import(
        "second.xlsx",
        "hash-b",
        Path(tmp_path) / "second.xlsx",
        {"2026-06-25": _workbook("F-2", "R-2", "S-2")},
    )

    result = storage.delete_import_batch(second[0]["import_batch_id"])

    assert result is not None
    assert result["filename"] == "second.xlsx"
    assert result["deleted_orders"] == 3
    assert result["business_dates"] == [{"business_date": "2026-06-25", "deleted_orders": 3, "remaining_orders": 3}]
    assert result["remaining_days"] == ["2026-06-25"]
    restored = storage.load_business_day_workbook("2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert [batch["filename"] for batch in storage.list_import_batches()] == ["first.xlsx"]
    deletion = next(item for item in storage.operation_history() if item["action"] == "orders_import_deleted")
    assert deletion["level"] == "warning"
    assert "second.xlsx" in deletion["detail"]

    storage.delete_import_batch(first[0]["import_batch_id"])
    assert storage.business_days() == []
    assert storage.delete_import_batch(first[0]["import_batch_id"]) is None


def test_business_day_data_flags_marks_days_with_shift_sessions(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_order_import("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()})
    storage.save_shift_draft("2026-06-25", {"gun_rows": [], "tank_rows": []})

    flags = storage.business_day_data_flags(["2026-06-25", "2026-06-27"])

    assert flags["2026-06-25"] == {"has_shift": True, "has_reports": False}
    assert flags["2026-06-27"] == {"has_shift": False, "has_reports": False}


def test_delete_import_batch_keeps_earlier_batch_orders_for_duplicate_order_numbers(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_order_import("first.xlsx", "hash-a", Path(tmp_path) / "first.xlsx", {"2026-06-25": _workbook()})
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
    second = storage.record_order_import("second.xlsx", "hash-b", Path(tmp_path) / "second.xlsx", {"2026-06-25": overlapping})
    assert second[0]["inserted_orders"] == 2
    assert second[0]["duplicate_orders"] == 2

    result = storage.delete_import_batch(second[0]["import_batch_id"])

    assert result is not None
    assert result["deleted_orders"] == 2
    assert result["business_dates"][0]["remaining_orders"] == 3
    restored = storage.load_business_day_workbook("2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["F-1"]
    assert restored.recharge["订单号"].tolist() == ["R-1"]
    assert restored.store["订单号"].tolist() == ["S-1"]
