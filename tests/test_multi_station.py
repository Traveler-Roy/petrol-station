from __future__ import annotations

import io
from datetime import date

from pathlib import Path
import sqlite3
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import database, paths
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.app import app
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_query_service import OrderImportQueryService
from petrol_station_app.order_import_workflow_service import OrderConflictError, OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.station_data_query_service import StationDataQueryService
from petrol_station_app.station_settings_service import StationSettingsService

from station_client import StationAwareTestClient


FIXTURES = Path(__file__).parent / "fixtures"
# F01：写入接口要求显式站点；测试客户端按当前活动站点模拟前端附加 X-Station。
client = StationAwareTestClient(app)

DEFAULT_STATION = "盈曦建北加油站"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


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


def _unique_order_file_bytes(tag: str) -> tuple[str, bytes]:
    from openpyxl import load_workbook

    order_no = f"MS-{tag}-{uuid4().hex[:12]}"
    workbook = load_workbook(FIXTURES / "order_details.xlsx")
    workbook["油品"]["A2"] = order_no
    buffer = io.BytesIO()
    workbook.save(buffer)
    return order_no, buffer.getvalue()


def test_file_hash_dedup_is_scoped_per_station(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = OrderImportWorkflowService().record("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    second = OrderImportWorkflowService().record("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点乙")
    repeat = OrderImportWorkflowService().record("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点甲")

    assert first[0]["inserted_orders"] == 3
    assert second[0]["file_duplicate"] is False
    assert second[0]["inserted_orders"] == 3
    assert repeat[0]["file_duplicate"] is True
    assert repeat[0]["inserted_orders"] == 0
    assert [row["business_date"] for row in BusinessDayQueryService().days_with_orders("站点甲", 120)] == ["2026-06-25"]
    assert [row["business_date"] for row in BusinessDayQueryService().days_with_orders("站点乙", 120)] == ["2026-06-25"]
    assert len(OrderImportQueryService().list_batches("站点甲")) == 1
    assert len(OrderImportQueryService().list_batches("站点乙")) == 1


def test_two_stations_same_business_day_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    OrderImportWorkflowService().record(
        "b.xlsx",
        "hash-b",
        tmp_path / "b.xlsx",
        {"2026-06-25": _workbook("F-9", "R-9", "S-9")},
        "站点乙",
    )

    workbook_a = OrderRecordQueryService().load_business_day_workbook("站点甲", "2026-06-25")
    workbook_b = OrderRecordQueryService().load_business_day_workbook("站点乙", "2026-06-25")
    assert workbook_a is not None and workbook_a.fuel["订单号"].tolist() == ["F-1"]
    assert workbook_b is not None and workbook_b.fuel["订单号"].tolist() == ["F-9"]
    assert OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25") is None
    assert [batch["filename"] for batch in OrderImportQueryService().list_batches("站点甲")] == ["a.xlsx"]
    assert [batch["filename"] for batch in OrderImportQueryService().list_batches("站点乙")] == ["b.xlsx"]


def test_source_batches_for_business_day_aggregates_per_batch(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    OrderImportWorkflowService().record(
        "b.xlsx",
        "hash-b",
        tmp_path / "b.xlsx",
        {"2026-06-25": _workbook("F-2", "R-2", "S-2")},
        DEFAULT_STATION,
        replacement_reason="补充来源批次",expected_revisions={"2026-06-25":1},
    )

    batches = OrderImportQueryService().source_batches("2026-06-25", DEFAULT_STATION)

    assert [batch["filename"] for batch in batches] == ["a.xlsx", "b.xlsx"]
    for batch in batches:
        assert batch["kind"] == "order"
        assert batch["id"]
        assert batch["created_at"]
        assert batch["order_counts"] == {"fuel": 1, "recharge": 1, "store": 1, "total": 3}
    assert OrderImportQueryService().source_batches("2026-06-25", "站点乙") == []
    assert OrderImportQueryService().source_batches("2026-06-26", DEFAULT_STATION) == []


def test_source_batches_include_shift_report_imports(monkeypatch, tmp_path):
    from petrol_station_app.shift_report_parser import load_shift_report

    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, DEFAULT_STATION)
    shift = ShiftReportImportService().record("2026.6.25.xlsx", "hash-shift", FIXTURES / "shift_report_2026-06-25.xlsx", report, None, DEFAULT_STATION)

    batches = OrderImportQueryService().source_batches("2026-06-25", DEFAULT_STATION)

    by_kind = {batch["kind"]: batch for batch in batches}
    assert set(by_kind) == {"order", "shift_report"}
    order_batch = by_kind["order"]
    assert order_batch["filename"] == "a.xlsx"
    assert order_batch["order_counts"] == {"fuel": 1, "recharge": 1, "store": 1, "total": 3}
    shift_batch = by_kind["shift_report"]
    assert shift_batch["id"] == shift["import_id"]
    assert shift_batch["id"].startswith("shiftreport_")
    assert shift_batch["filename"] == "2026.6.25.xlsx"
    assert shift_batch["shift_date"] == "2026-06-25"
    assert shift_batch["gun_count"] == 22
    assert shift_batch["created_at"]
    # 站点隔离：其他站点同日没有来源记录
    assert OrderImportQueryService().source_batches("2026-06-25", "站点乙") == []


def test_source_batches_return_shift_report_without_orders(monkeypatch, tmp_path):
    from petrol_station_app.shift_report_parser import load_shift_report

    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    shift = ShiftReportImportService().record(
        "2026.6.25.xlsx", "hash-shift-only", FIXTURES / "shift_report_2026-06-25.xlsx", report, None, DEFAULT_STATION
    )

    batches = OrderImportQueryService().source_batches("2026-06-25", DEFAULT_STATION)

    assert [batch["kind"] for batch in batches] == ["shift_report"]
    assert batches[0]["id"] == shift["import_id"]
    assert batches[0]["gun_count"] == 22


def test_station_settings_validation_and_station_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    saved = StationSettingsService().save(
        {**StationSettingsService().get(), "stations": [DEFAULT_STATION, "站点甲", "站点甲", "  "], "active_station": "站点甲"}
    )
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    assert saved["stations"] == [DEFAULT_STATION, "站点甲"]
    assert saved["active_station"] == "站点甲"

    with pytest.raises(ValueError):
        StationSettingsService().save({**StationSettingsService().get(), "stations": []})
        OperationLogService().add("station_settings_saved", "站点配置已保存")
    with pytest.raises(ValueError):
        StationSettingsService().save(
            {**StationSettingsService().get(), "stations": [DEFAULT_STATION], "active_station": "站点甲"}
        )
        OperationLogService().add("station_settings_saved", "站点配置已保存")

    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    counts = {item["station_name"]: item for item in StationDataQueryService().stations_with_counts()}
    assert counts[DEFAULT_STATION]["business_day_count"] == 0
    assert counts[DEFAULT_STATION]["active"] is False
    assert counts["站点甲"]["business_day_count"] == 1
    assert counts["站点甲"]["active"] is True


def test_legacy_database_migration_adds_station_columns_and_rescopes_dedup(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    source = tmp_path / "runtime/uploads/legacy.xlsx"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"original legacy workbook")
    data_dir = Path(tmp_path) / "runtime" / "data"
    data_dir.mkdir(parents=True)
    legacy = sqlite3.connect(data_dir / "petrol_station.db")
    legacy.executescript(
        """
        CREATE TABLE business_days (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            station_name TEXT NOT NULL,
            business_date TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'open',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(station_name, business_date)
        );
        CREATE TABLE order_import_batches (
            id TEXT PRIMARY KEY,
            filename TEXT NOT NULL,
            file_hash TEXT NOT NULL,
            stored_path TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE order_records (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_day_id INTEGER NOT NULL,
            import_batch_id TEXT NOT NULL,
            order_type TEXT NOT NULL,
            order_no TEXT NOT NULL,
            payment_time TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(order_type, order_no)
        );
        CREATE TABLE report_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            upload_id TEXT NOT NULL,
            filename TEXT NOT NULL,
            business_date TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)
        VALUES ('盈曦建北加油站', '2026-06-25', 'open', '2026-06-25 09:00:00', '2026-06-25 09:00:00');
        INSERT INTO order_import_batches(id, filename, file_hash, stored_path, created_at)
        VALUES ('import_legacy', 'legacy.xlsx', 'hash-legacy', 'runtime/uploads/legacy.xlsx', '2026-06-25 09:00:00');
        INSERT INTO order_records(business_day_id, import_batch_id, order_type, order_no, payment_time, payload_json, created_at)
        VALUES (1, 'import_legacy', 'fuel', 'L-1', '2026-06-25 08:10:00', '{"订单号": "L-1"}', '2026-06-25 09:00:00');
        INSERT INTO report_batches(upload_id, filename, business_date, created_at)
        VALUES ('business-day:2026-06-25:legacy', '业务日订单-2026-06-25', '2026-06-25', '2026-06-25 10:00:00');
        """
    )
    legacy.commit()
    legacy.close()

    database.init_database()

    recovery = next((tmp_path / "runtime/backups/full").glob("pre_upgrade_*"))
    assert (recovery / "runtime/uploads/legacy.xlsx").read_bytes() == source.read_bytes()

    with database.connect() as connection:
        batch_columns = {row["name"] for row in connection.execute("PRAGMA table_info(order_import_batches)").fetchall()}
        report_columns = {row["name"] for row in connection.execute("PRAGMA table_info(report_batches)").fetchall()}
        assert "station_name" in batch_columns
        assert "station_name" in report_columns
        row = connection.execute("SELECT station_name FROM order_import_batches WHERE id = 'import_legacy'").fetchone()
        assert row["station_name"] == DEFAULT_STATION
        row = connection.execute("SELECT station_name FROM report_batches WHERE filename = '业务日订单-2026-06-25'").fetchone()
        assert row["station_name"] == DEFAULT_STATION
        unique_columns = []
        for index in connection.execute("PRAGMA index_list(order_records)").fetchall():
            if index["unique"]:
                unique_columns = [item["name"] for item in connection.execute(f"PRAGMA index_info({index['name']})").fetchall()]
        assert unique_columns == ["business_day_id", "order_type", "order_no"]
        assert connection.execute("SELECT COUNT(*) AS count FROM order_records").fetchone()["count"] == 1

    restored = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["L-1"]

    # The legacy order number can now be imported into a second station.
    other_station = OrderImportWorkflowService().record(
        "new.xlsx", "hash-new", tmp_path / "new.xlsx", {"2026-06-25": _workbook("L-1", "L-2", "L-3")}, "站点乙"
    )
    assert other_station[0]["inserted_orders"] == 3
    # F05：极旧记录只有订单号，而新记录带时间/油量等不同内容；不能再把
    # “无法证明相同”静默当作普通重复，原站导入应明确冲突且保持旧值。
    with pytest.raises(OrderConflictError):
        OrderImportWorkflowService().record(
            "copy.xlsx", "hash-copy", tmp_path / "copy.xlsx", {"2026-06-25": _workbook("L-1", "L-2", "L-3")},
            DEFAULT_STATION,
        )


def test_import_with_station_form_field_lands_on_that_station():
    station = f"多站导入-{uuid4().hex[:8]}"
    StationSettingsService().ensure_station(station)
    order_no, content = _unique_order_file_bytes("form")

    response = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("station-import.xlsx", content, XLSX_MIME))],
    )

    assert response.status_code == 200
    assert any(day["business_date"] == "2026-06-25" for day in response.json()["business_days"])
    workbook = OrderRecordQueryService().load_business_day_workbook(station, "2026-06-25")
    assert workbook is not None
    assert order_no in workbook.fuel["订单号"].tolist()
    default_workbook = OrderRecordQueryService().load_business_day_workbook(DEFAULT_STATION, "2026-06-25")
    if default_workbook is not None:
        assert order_no not in default_workbook.fuel["订单号"].tolist()


def test_same_file_content_is_importable_into_a_second_station_via_api():
    station_a = f"同文甲-{uuid4().hex[:6]}"
    station_b = f"同文乙-{uuid4().hex[:6]}"
    StationSettingsService().ensure_station(station_a)
    StationSettingsService().ensure_station(station_b)
    _, content = _unique_order_file_bytes("twins")

    first = client.post(
        "/api/orders/import",
        data={"station": station_a},
        files=[("files", ("twins.xlsx", content, XLSX_MIME))],
    )
    second = client.post(
        "/api/orders/import",
        data={"station": station_b},
        files=[("files", ("twins.xlsx", content, XLSX_MIME))],
    )
    repeat = client.post(
        "/api/orders/import",
        data={"station": station_a},
        files=[("files", ("twins.xlsx", content, XLSX_MIME))],
    )

    assert first.status_code == 200
    assert first.json()["files"][0]["imports"][0]["file_duplicate"] is False
    assert second.status_code == 200
    second_import = second.json()["files"][0]["imports"][0]
    assert second_import["file_duplicate"] is False
    assert second_import["inserted_orders"] > 0
    assert repeat.status_code == 200
    repeat_import = repeat.json()["files"][0]["imports"][0]
    assert repeat_import["file_duplicate"] is True
    assert repeat_import["inserted_orders"] == 0


def test_active_station_switch_isolates_business_days_and_imports(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = StationSettingsService().get()
    station = f"多站切换-{uuid4().hex[:8]}"
    StationSettingsService().ensure_station(station)
    _, content = _unique_order_file_bytes("switch")
    imported = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("switch-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    inserted = imported.json()["files"][0]["imports"][0]["inserted_orders"]

    settings = StationSettingsService().get()
    settings["stations"] = [*settings["stations"], station]
    settings["active_station"] = station
    switched = client.configure_station_settings(json={"settings": settings})
    assert switched.status_code == 200

    days = client.get("/api/business-days")
    assert days.status_code == 200
    assert [day["business_date"] for day in days.json()["days"]] == ["2026-06-25"]

    detail = client.get("/api/business-days/2026-06-25")
    assert detail.status_code == 200
    batches = detail.json()["source_batches"]
    assert [batch["filename"] for batch in batches] == ["switch-source.xlsx"]
    assert batches[0]["order_counts"]["total"] == inserted

    imports = client.get("/api/imports")
    assert imports.status_code == 200
    assert {batch["filename"] for batch in imports.json()["batches"]} == {"switch-source.xlsx"}

    StationSettingsService().save({**StationSettingsService().get(), "active_station": original["active_station"]})

    imports = client.get("/api/imports")
    assert "switch-source.xlsx" not in {batch["filename"] for batch in imports.json()["batches"]}


def test_delete_station_guards_unknown_active_and_station_with_data(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    empty_station = f"空站-{uuid4().hex[:6]}"
    data_station = f"有数据站-{uuid4().hex[:6]}"
    StationSettingsService().ensure_station(data_station)
    _, content = _unique_order_file_bytes("guard")
    imported = client.post(
        "/api/orders/import",
        data={"station": data_station},
        files=[("files", ("guard-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200

    settings = StationSettingsService().get()
    settings["stations"] = [*settings["stations"], empty_station, data_station]
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200

    assert client.delete("/api/settings/stations/不存在站点").status_code == 409
    assert client.delete(f"/api/settings/stations/{settings['active_station']}").status_code == 409

    conflict = client.delete(f"/api/settings/stations/{data_station}")
    assert conflict.status_code == 409

    deleted = client.delete(f"/api/settings/stations/{empty_station}")
    assert deleted.status_code == 200
    remaining = deleted.json()["settings"]["stations"]
    assert empty_station not in remaining
    assert data_station in remaining


def test_active_station_cannot_delete_another_stations_import_batch(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    station_a = f"删除隔离甲-{uuid4().hex[:6]}"
    station_b = f"删除隔离乙-{uuid4().hex[:6]}"
    StationSettingsService().ensure_station(station_b)
    _, content = _unique_order_file_bytes("delete-isolation")
    imported = client.post(
        "/api/orders/import",
        data={"station": station_b},
        files=[("files", ("other-station.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    batch_id = imported.json()["files"][0]["imports"][0]["import_batch_id"]

    settings = StationSettingsService().get()
    settings["stations"] = list(dict.fromkeys([*settings["stations"], station_a, station_b]))
    settings["active_station"] = station_a
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200
    with database.connect() as connection:
        orders_before = connection.execute(
            "SELECT COUNT(*) FROM order_records WHERE import_batch_id = ?", (batch_id,)
        ).fetchone()[0]

    assert client.delete(f"/api/imports/{batch_id}").status_code == 404

    with database.connect() as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM order_import_batches WHERE id = ? AND station_name = ?",
            (batch_id, station_b),
        ).fetchone()[0] == 1
        assert connection.execute(
            "SELECT COUNT(*) FROM order_records WHERE import_batch_id = ?", (batch_id,)
        ).fetchone()[0] == orders_before

    settings["active_station"] = station_b
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200
    assert client.request("DELETE",f"/api/imports/{batch_id}",json={"reason":"删除测试来源",
        "expected_revisions":{"2026-06-25":RevisionService().object_revision(StationSettingsService().get()["active_station"],"2026-06-25","orders")}}).status_code == 200


def test_station_deletable_after_all_import_batches_removed(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    original = StationSettingsService().get()
    station = f"删空站-{uuid4().hex[:6]}"
    StationSettingsService().ensure_station(station)
    _, content = _unique_order_file_bytes("drain")
    imported = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("drain-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    batch_id = imported.json()["files"][0]["imports"][0]["import_batch_id"]

    settings = StationSettingsService().get()
    settings["stations"] = [*settings["stations"], station]
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200

    counts = {item["station_name"]: item["business_day_count"] for item in client.get("/api/settings/stations").json()["stations"]}
    assert counts[station] == 1
    assert client.delete(f"/api/settings/stations/{station}").status_code == 409

    settings["active_station"] = station
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200
    assert client.request("DELETE",f"/api/imports/{batch_id}",json={"reason":"删除测试来源",
        "expected_revisions":{"2026-06-25":RevisionService().object_revision(StationSettingsService().get()["active_station"],"2026-06-25","orders")}}).status_code == 200

    counts = {item["station_name"]: item["business_day_count"] for item in client.get("/api/settings/stations").json()["stations"]}
    assert counts[station] == 0

    settings["active_station"] = original["active_station"]
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200
    deleted = client.delete(f"/api/settings/stations/{station}")
    assert deleted.status_code == 200
    assert station not in deleted.json()["settings"]["stations"]
