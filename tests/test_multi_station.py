from __future__ import annotations

import io
from pathlib import Path
import sqlite3
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook
from petrol_station_app import storage


FIXTURES = Path(__file__).parent / "fixtures"
client = TestClient(app)

DEFAULT_STATION = "盈曦建北加油站"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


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
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = storage.record_order_import("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    second = storage.record_order_import("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点乙")
    repeat = storage.record_order_import("orders.xlsx", "same-hash", tmp_path / "orders.xlsx", {"2026-06-25": _workbook()}, "站点甲")

    assert first[0]["inserted_orders"] == 3
    assert second[0]["file_duplicate"] is False
    assert second[0]["inserted_orders"] == 3
    assert repeat[0]["file_duplicate"] is True
    assert repeat[0]["inserted_orders"] == 0
    assert [row["business_date"] for row in storage.business_days("站点甲")] == ["2026-06-25"]
    assert [row["business_date"] for row in storage.business_days("站点乙")] == ["2026-06-25"]
    assert len(storage.list_import_batches("站点甲")) == 1
    assert len(storage.list_import_batches("站点乙")) == 1


def test_two_stations_same_business_day_are_isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_order_import("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    storage.record_order_import(
        "b.xlsx",
        "hash-b",
        tmp_path / "b.xlsx",
        {"2026-06-25": _workbook("F-9", "R-9", "S-9")},
        "站点乙",
    )

    workbook_a = storage.load_business_day_workbook("2026-06-25", "站点甲")
    workbook_b = storage.load_business_day_workbook("2026-06-25", "站点乙")
    assert workbook_a is not None and workbook_a.fuel["订单号"].tolist() == ["F-1"]
    assert workbook_b is not None and workbook_b.fuel["订单号"].tolist() == ["F-9"]
    assert storage.load_business_day_workbook("2026-06-25") is None
    assert [batch["filename"] for batch in storage.list_import_batches("站点甲")] == ["a.xlsx"]
    assert [batch["filename"] for batch in storage.list_import_batches("站点乙")] == ["b.xlsx"]


def test_source_batches_for_business_day_aggregates_per_batch(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    storage.record_order_import("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()})
    storage.record_order_import(
        "b.xlsx",
        "hash-b",
        tmp_path / "b.xlsx",
        {"2026-06-25": _workbook("F-2", "R-2", "S-2")},
    )

    batches = storage.source_batches_for_business_day("2026-06-25")

    assert [batch["filename"] for batch in batches] == ["a.xlsx", "b.xlsx"]
    for batch in batches:
        assert batch["kind"] == "order"
        assert batch["id"]
        assert batch["created_at"]
        assert batch["order_counts"] == {"fuel": 1, "recharge": 1, "store": 1, "total": 3}
    assert storage.source_batches_for_business_day("2026-06-25", "站点乙") == []
    assert storage.source_batches_for_business_day("2026-06-26") == []


def test_source_batches_include_shift_report_imports(monkeypatch, tmp_path):
    from petrol_station_app.shift_report_parser import load_shift_report

    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    storage.record_order_import("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()})
    shift = storage.record_shift_report_import("2026.6.25.xlsx", "hash-shift", FIXTURES / "shift_report_2026-06-25.xlsx", report)

    batches = storage.source_batches_for_business_day("2026-06-25")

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
    assert storage.source_batches_for_business_day("2026-06-25", "站点乙") == []


def test_source_batches_return_shift_report_without_orders(monkeypatch, tmp_path):
    from petrol_station_app.shift_report_parser import load_shift_report

    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    report = load_shift_report(FIXTURES / "shift_report_2026-06-25.xlsx")
    shift = storage.record_shift_report_import(
        "2026.6.25.xlsx", "hash-shift-only", FIXTURES / "shift_report_2026-06-25.xlsx", report
    )

    batches = storage.source_batches_for_business_day("2026-06-25")

    assert [batch["kind"] for batch in batches] == ["shift_report"]
    assert batches[0]["id"] == shift["import_id"]
    assert batches[0]["gun_count"] == 22


def test_station_settings_validation_and_station_counts(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    saved = storage.save_station_settings(
        {**storage.station_settings(), "stations": [DEFAULT_STATION, "站点甲", "站点甲", "  "], "active_station": "站点甲"}
    )
    assert saved["stations"] == [DEFAULT_STATION, "站点甲"]
    assert saved["active_station"] == "站点甲"

    with pytest.raises(ValueError):
        storage.save_station_settings({**storage.station_settings(), "stations": []})
    with pytest.raises(ValueError):
        storage.save_station_settings(
            {**storage.station_settings(), "stations": [DEFAULT_STATION], "active_station": "站点甲"}
        )

    storage.record_order_import("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook()}, "站点甲")
    counts = {item["station_name"]: item for item in storage.list_stations_with_counts()}
    assert counts[DEFAULT_STATION]["business_day_count"] == 0
    assert counts[DEFAULT_STATION]["active"] is False
    assert counts["站点甲"]["business_day_count"] == 1
    assert counts["站点甲"]["active"] is True


def test_legacy_database_migration_adds_station_columns_and_rescopes_dedup(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")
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

    storage.init_database()

    with storage.connect() as connection:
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

    restored = storage.load_business_day_workbook("2026-06-25")
    assert restored is not None
    assert restored.fuel["订单号"].tolist() == ["L-1"]

    # The legacy order number can now be imported into a second station.
    other_station = storage.record_order_import(
        "new.xlsx", "hash-new", tmp_path / "new.xlsx", {"2026-06-25": _workbook("L-1", "L-2", "L-3")}, "站点乙"
    )
    assert other_station[0]["inserted_orders"] == 3
    # Within the original station the same order number still deduplicates.
    same_station = storage.record_order_import(
        "copy.xlsx", "hash-copy", tmp_path / "copy.xlsx", {"2026-06-25": _workbook("L-1", "L-2", "L-3")}
    )
    assert same_station[0]["inserted_orders"] == 2
    assert same_station[0]["duplicate_orders"] == 1


def test_import_with_station_form_field_lands_on_that_station():
    station = f"多站导入-{uuid4().hex[:8]}"
    order_no, content = _unique_order_file_bytes("form")

    response = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("station-import.xlsx", content, XLSX_MIME))],
    )

    assert response.status_code == 200
    assert any(day["business_date"] == "2026-06-25" for day in response.json()["business_days"])
    workbook = storage.load_business_day_workbook("2026-06-25", station)
    assert workbook is not None
    assert order_no in workbook.fuel["订单号"].tolist()
    default_workbook = storage.load_business_day_workbook("2026-06-25", DEFAULT_STATION)
    if default_workbook is not None:
        assert order_no not in default_workbook.fuel["订单号"].tolist()


def test_same_file_content_is_importable_into_a_second_station_via_api():
    station_a = f"同文甲-{uuid4().hex[:6]}"
    station_b = f"同文乙-{uuid4().hex[:6]}"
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


def test_active_station_switch_isolates_business_days_and_imports():
    original = storage.station_settings()
    station = f"多站切换-{uuid4().hex[:8]}"
    _, content = _unique_order_file_bytes("switch")
    imported = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("switch-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    inserted = imported.json()["files"][0]["imports"][0]["inserted_orders"]

    settings = storage.station_settings()
    settings["stations"] = [*settings["stations"], station]
    settings["active_station"] = station
    try:
        switched = client.put("/api/settings/station", json={"settings": settings})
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
    finally:
        storage.save_station_settings(original)

    imports = client.get("/api/imports")
    assert "switch-source.xlsx" not in {batch["filename"] for batch in imports.json()["batches"]}


def test_delete_station_guards_unknown_active_and_station_with_data():
    original = storage.station_settings()
    empty_station = f"空站-{uuid4().hex[:6]}"
    data_station = f"有数据站-{uuid4().hex[:6]}"
    _, content = _unique_order_file_bytes("guard")
    imported = client.post(
        "/api/orders/import",
        data={"station": data_station},
        files=[("files", ("guard-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200

    settings = storage.station_settings()
    settings["stations"] = [*settings["stations"], empty_station, data_station]
    try:
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200

        assert client.delete("/api/settings/stations/不存在站点").status_code == 404
        assert client.delete(f"/api/settings/stations/{settings['active_station']}").status_code == 400

        conflict = client.delete(f"/api/settings/stations/{data_station}")
        assert conflict.status_code == 409

        deleted = client.delete(f"/api/settings/stations/{empty_station}")
        assert deleted.status_code == 200
        remaining = deleted.json()["settings"]["stations"]
        assert empty_station not in remaining
        assert data_station in remaining
    finally:
        storage.save_station_settings(original)


def test_active_station_cannot_delete_another_stations_import_batch():
    original = storage.station_settings()
    station_a = f"删除隔离甲-{uuid4().hex[:6]}"
    station_b = f"删除隔离乙-{uuid4().hex[:6]}"
    _, content = _unique_order_file_bytes("delete-isolation")
    imported = client.post(
        "/api/orders/import",
        data={"station": station_b},
        files=[("files", ("other-station.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    batch_id = imported.json()["files"][0]["imports"][0]["import_batch_id"]

    settings = storage.station_settings()
    settings["stations"] = list(dict.fromkeys([*settings["stations"], station_a, station_b]))
    settings["active_station"] = station_a
    try:
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200
        with storage.connect() as connection:
            orders_before = connection.execute(
                "SELECT COUNT(*) FROM order_records WHERE import_batch_id = ?", (batch_id,)
            ).fetchone()[0]

        assert client.delete(f"/api/imports/{batch_id}").status_code == 404

        with storage.connect() as connection:
            assert connection.execute(
                "SELECT COUNT(*) FROM order_import_batches WHERE id = ? AND station_name = ?",
                (batch_id, station_b),
            ).fetchone()[0] == 1
            assert connection.execute(
                "SELECT COUNT(*) FROM order_records WHERE import_batch_id = ?", (batch_id,)
            ).fetchone()[0] == orders_before

        settings["active_station"] = station_b
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200
        assert client.delete(f"/api/imports/{batch_id}").status_code == 200
    finally:
        storage.save_station_settings(original)


def test_station_deletable_after_all_import_batches_removed():
    original = storage.station_settings()
    station = f"删空站-{uuid4().hex[:6]}"
    _, content = _unique_order_file_bytes("drain")
    imported = client.post(
        "/api/orders/import",
        data={"station": station},
        files=[("files", ("drain-source.xlsx", content, XLSX_MIME))],
    )
    assert imported.status_code == 200
    batch_id = imported.json()["files"][0]["imports"][0]["import_batch_id"]

    settings = storage.station_settings()
    settings["stations"] = [*settings["stations"], station]
    try:
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200

        counts = {item["station_name"]: item["business_day_count"] for item in client.get("/api/settings/stations").json()["stations"]}
        assert counts[station] == 1
        assert client.delete(f"/api/settings/stations/{station}").status_code == 409

        settings["active_station"] = station
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200
        assert client.delete(f"/api/imports/{batch_id}").status_code == 200

        counts = {item["station_name"]: item["business_day_count"] for item in client.get("/api/settings/stations").json()["stations"]}
        assert counts[station] == 0

        settings["active_station"] = original["active_station"]
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200
        deleted = client.delete(f"/api/settings/stations/{station}")
        assert deleted.status_code == 200
        assert station not in deleted.json()["settings"]["stations"]
    finally:
        storage.save_station_settings(original)
