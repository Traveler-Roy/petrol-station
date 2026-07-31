from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app import storage
from petrol_station_app.shift_report_parser import load_shift_report


FIXTURES = Path(__file__).parent / "fixtures"
REPORT_0625 = FIXTURES / "shift_report_2026-06-25.xlsx"
REPORT_0629 = FIXTURES / "shift_report_2026-06-29.xlsx"
ORDER_DETAILS = FIXTURES / "order_details.xlsx"

client = TestClient(app)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _isolated_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(storage, "runtime_dir", lambda: Path(tmp_path) / "runtime")


def test_record_and_fetch_shift_report_by_shift_date(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)

    result = storage.record_shift_report_import("2026.6.25.xlsx", "hash-0625", REPORT_0625, report)

    assert result["business_date"] == "2026-06-25"
    assert result["shift_date"] == "2026-06-25"
    assert result["gun_count"] == 22
    assert result["file_duplicate"] is False
    assert result["replaced"] is False
    assert result["import_id"].startswith("shiftreport_")

    saved = storage.shift_report_for_business_day("2026-06-25")
    assert saved is not None
    assert saved["filename"] == "2026.6.25.xlsx"
    assert saved["report_station_name"] == "高源加油站"
    assert saved["shift_start"] == "06-25 08:00:04"
    assert len(saved["guns"]) == 22
    assert saved["gun_total"]["volume"] == pytest.approx(17124.09)
    assert [row["oil"] for row in saved["oils"]] == ["92#", "95#", "0#", "-10#"]
    assert len(saved["tanks"]) == 4
    assert saved["finance"][0]["支付类型"] == "现金"

    listed = storage.list_shift_report_imports()
    assert [item["filename"] for item in listed] == ["2026.6.25.xlsx"]
    assert listed[0]["business_date"] == "2026-06-25"
    assert listed[0]["gun_count"] == 22


def test_manual_business_date_overrides_shift_date(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)

    result = storage.record_shift_report_import("2026.6.25.xlsx", "hash-0625", REPORT_0625, report, business_date="2026-06-20")

    assert result["business_date"] == "2026-06-20"
    assert result["shift_date"] == "2026-06-25"
    assert storage.shift_report_for_business_day("2026-06-20") is not None
    assert storage.shift_report_for_business_day("2026-06-25") is None


def test_same_day_reimport_replaces_and_logs(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    first = storage.record_shift_report_import("2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625))

    second = storage.record_shift_report_import(
        "2026.6.29.xlsx", "hash-0629", REPORT_0629, load_shift_report(REPORT_0629), business_date="2026-06-25"
    )

    assert second["replaced"] is True
    assert second["import_id"] != first["import_id"]
    listed = storage.list_shift_report_imports()
    assert [item["filename"] for item in listed] == ["2026.6.29.xlsx"]
    saved = storage.shift_report_for_business_day("2026-06-25")
    assert saved is not None
    assert saved["shift_date"] == "2026-06-29"
    assert saved["gun_total"]["volume"] == pytest.approx(15198.03)
    assert storage.delete_shift_report_import(first["import_id"]) is None
    replacement = next(item for item in storage.operation_history() if item["action"] == "shift_report_import_replaced")
    assert replacement["level"] == "warning"
    assert "2026.6.29.xlsx" in replacement["detail"]


def test_file_hash_dedup_is_scoped_per_station(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)
    storage.record_shift_report_import("a.xlsx", "same-hash", REPORT_0625, report, station_name="站点甲")

    repeat = storage.record_shift_report_import("a.xlsx", "same-hash", REPORT_0625, report, station_name="站点甲")
    other = storage.record_shift_report_import("a.xlsx", "same-hash", REPORT_0625, report, station_name="站点乙")

    assert repeat["file_duplicate"] is True
    assert other["file_duplicate"] is False
    assert len(storage.list_shift_report_imports("站点甲")) == 1
    assert len(storage.list_shift_report_imports("站点乙")) == 1


def test_delete_shift_report_import(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    result = storage.record_shift_report_import("2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625))

    deleted = storage.delete_shift_report_import(result["import_id"])

    assert deleted is not None
    assert deleted["filename"] == "2026.6.25.xlsx"
    assert deleted["business_date"] == "2026-06-25"
    assert deleted["reports_invalidated"] == 0
    assert storage.shift_report_for_business_day("2026-06-25") is None
    assert storage.list_shift_report_imports() == []
    assert storage.delete_shift_report_import(result["import_id"]) is None
    deletion = next(item for item in storage.operation_history() if item["action"] == "shift_report_import_deleted")
    assert deletion["level"] == "warning"


def test_shift_report_station_isolation(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    storage.record_shift_report_import("a.xlsx", "hash-a", REPORT_0625, load_shift_report(REPORT_0625), station_name="站点甲")

    assert storage.shift_report_for_business_day("2026-06-25", "站点甲") is not None
    assert storage.shift_report_for_business_day("2026-06-25", "站点乙") is None
    assert storage.shift_report_for_business_day("2026-06-25") is None
    assert storage.list_shift_report_imports("站点乙") == []
    assert storage.delete_shift_report_import(
        storage.list_shift_report_imports("站点甲")[0]["id"], "站点乙"
    ) is None



def test_delete_shift_report_invalidates_only_new_current_station_reports(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)
    imported = storage.record_shift_report_import("a.xlsx", "hash-a", REPORT_0625, report, station_name="站点甲")
    storage.record_shift_report_import("b.xlsx", "hash-b", REPORT_0625, report, station_name="站点乙")
    reports = {"sales_daily": Path(tmp_path) / "report.xlsx"}
    old_batch = storage.record_business_day_report_batch("2026-06-25", reports, "站点甲")
    new_batch = storage.record_business_day_report_batch("2026-06-25", reports, "站点甲")
    other_station_batch = storage.record_business_day_report_batch("2026-06-25", reports, "站点乙")
    with storage.connect() as connection:
        connection.execute("UPDATE report_batches SET needs_regeneration = 1 WHERE id = ?", (old_batch,))

    deleted = storage.delete_shift_report_import(imported["import_id"], "站点甲")

    assert deleted is not None
    assert deleted["reports_invalidated"] == 1
    assert storage.business_day_state("2026-06-25", "站点甲") == {"status": "open", "shift_report_mode": "pending"}
    with storage.connect() as connection:
        rows = connection.execute(
            "SELECT id, needs_regeneration FROM report_batches WHERE id IN (?, ?, ?) ORDER BY id",
            (old_batch, new_batch, other_station_batch),
        ).fetchall()
    assert {int(row["id"]): int(row["needs_regeneration"]) for row in rows} == {
        old_batch: 1,
        new_batch: 1,
        other_station_batch: 0,
    }


def test_confirm_shift_report_marks_business_day_confirmed(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    storage.record_shift_report_import("2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625))

    confirmed = storage.confirm_shift_report("2026-06-25", confirmed_by="张三")

    assert confirmed["business_day_status"] == "confirmed"
    assert confirmed["confirmed_by"] == "张三"
    assert confirmed["shift_report"]["gun_total"]["volume"] == pytest.approx(17124.09)
    with storage.connect() as connection:
        row = connection.execute(
            "SELECT status FROM business_days WHERE station_name = ? AND business_date = ?",
            ("盈曦建北加油站", "2026-06-25"),
        ).fetchone()
    assert row["status"] == "confirmed"
    log = next(item for item in storage.operation_history() if item["action"] == "shift_report_confirmed")
    assert "张三" in log["detail"]

    with pytest.raises(ValueError):
        storage.confirm_shift_report("2026-06-26")


def _activate_station(station: str) -> dict:
    original = storage.station_settings()
    settings = storage.station_settings()
    settings["stations"] = [*settings["stations"], station]
    settings["active_station"] = station
    assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200
    return original


def test_shift_report_api_import_list_confirm_and_delete():
    station = f"班报站-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with REPORT_0625.open("rb") as file:
            response = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, XLSX_MIME))],
            )
        assert response.status_code == 200
        imported = response.json()["files"][0]["import"]
        assert imported["business_date"] == "2026-06-25"
        assert imported["gun_count"] == 22
        assert imported["import_id"].startswith("shiftreport_")

        with ORDER_DETAILS.open("rb") as file:
            orders = client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            )
        assert orders.status_code == 200

        imports = client.get("/api/imports")
        assert imports.status_code == 200
        batches = imports.json()["batches"]
        kinds = {batch["id"]: batch["kind"] for batch in batches}
        assert kinds[imported["import_id"]] == "shift_report"
        assert any(kind == "order" for kind in kinds.values())
        created_times = [batch["created_at"] for batch in batches]
        assert created_times == sorted(created_times, reverse=True)
        shift_batch = next(batch for batch in batches if batch["kind"] == "shift_report")
        assert shift_batch["business_dates"] == ["2026-06-25"]
        assert shift_batch["gun_count"] == 22

        day = client.get("/api/business-days/2026-06-25")
        assert day.status_code == 200
        source_batches = day.json()["source_batches"]
        source_kinds = {batch["id"]: batch["kind"] for batch in source_batches}
        assert source_kinds[imported["import_id"]] == "shift_report"
        assert any(kind == "order" for kind in source_kinds.values())
        shift_source = next(batch for batch in source_batches if batch["kind"] == "shift_report")
        assert shift_source["gun_count"] == 22
        assert shift_source["shift_date"] == "2026-06-25"
        shift_report = day.json()["shift_report"]
        assert shift_report["shift_date"] == "2026-06-25"
        assert len(shift_report["guns"]) == 22
        assert shift_report["missed_volume_guns"] == []
        assert shift_report["meter_gross_volume"] == pytest.approx(17124.09)
        order_volume = day.json()["summary"]["total_volume_liters"]
        assert shift_report["comparison"]["delta_liters"] == pytest.approx(round(17124.09 - order_volume, 2))

        confirmed = client.post("/api/business-days/2026-06-25/confirm-shift-report", json={"confirmed_by": "李四"})
        assert confirmed.status_code == 200
        assert confirmed.json()["business_day_status"] == "confirmed"
        assert confirmed.json()["confirmed_by"] == "李四"
        assert client.get("/api/business-days/2026-06-25").json()["business_day_status"] == "confirmed"

        deleted = client.delete(f"/api/imports/{imported['import_id']}")
        assert deleted.status_code == 200
        assert deleted.json()["kind"] == "shift_report"
        remaining = client.get("/api/imports").json()["batches"]
        assert imported["import_id"] not in {batch["id"] for batch in remaining}
        assert storage.shift_report_for_business_day("2026-06-25", station) is None
    finally:
        storage.save_station_settings(original)


def test_shift_report_import_rejects_order_details_file():
    station = f"班报拒绝-{uuid4().hex[:8]}"
    with ORDER_DETAILS.open("rb") as file:
        response = client.post(
            "/api/shift-reports/import",
            data={"station": station},
            files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
        )

    assert response.status_code == 400


def test_confirm_shift_report_without_report_returns_409():
    station = f"班报空-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        response = client.post("/api/business-days/2026-06-25/confirm-shift-report", json={})
        assert response.status_code == 409
    finally:
        storage.save_station_settings(original)


def test_formal_report_generation_after_shift_report_confirm():
    station = f"班报正式-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            orders = client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            )
        assert orders.status_code == 200
        with REPORT_0625.open("rb") as file:
            imported = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, XLSX_MIME))],
            )
        assert imported.status_code == 200
        import_id = imported.json()["files"][0]["import"]["import_id"]

        blocked = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
        assert blocked.status_code == 409

        confirmed = client.post(f"/api/business-days/2026-06-25/confirm-shift-report", json={"confirmed_by": "站长"})
        assert confirmed.status_code == 200

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
        assert generated.status_code == 200

        from openpyxl import load_workbook

        files = {item["type"]: item["path"] for item in generated.json()["files"]}
        shift = load_workbook(files["shift_handover"])["油交接班表"]
        assert [shift.cell(6, col).value for col in range(1, 7)] == ["92#", 1, 7.93, 191707.65, 192014.43, 306.78]
        detail = load_workbook(files["sales_daily"])["快报明细"]
        assert detail["A4"].value == "92#"
        assert detail["B4"].value == 7.93
        sales = load_workbook(files["sales_daily"])["销售快报"]
        assert sales["B23"].value == 17124.09

        before_delete = client.get("/api/business-days/2026-06-25").json()
        assert before_delete["latest_report"]["needs_regeneration"] is False

        deleted = client.delete(f"/api/imports/{import_id}")
        assert deleted.status_code == 200
        assert deleted.json()["reports_invalidated"] >= 1

        after_delete = client.get("/api/business-days/2026-06-25").json()
        assert after_delete["shift_report"] is None
        assert after_delete["business_day_status"] == "open"
        assert after_delete["shift_report_mode"] == "pending"
        assert after_delete["latest_report"]["needs_regeneration"] is True
        # workflow-state.js maps an order day with no shift report back to step 2.
        assert after_delete["summary"]
    finally:
        storage.save_station_settings(original)


def test_order_only_report_requires_explicit_skip_and_is_invalidated_by_later_shift_import():
    station = f"订单版-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            orders = client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            )
        assert orders.status_code == 200

        blocked = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
        assert blocked.status_code == 409

        skipped = client.post("/api/business-days/2026-06-25/skip-shift-report")
        assert skipped.status_code == 200
        assert skipped.json()["shift_report_mode"] == "skipped"

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
        assert generated.status_code == 200
        assert generated.json()["report_basis"] == "orders_only"

        before_shift = client.get("/api/business-days/2026-06-25").json()
        assert before_shift["shift_report_mode"] == "skipped"
        assert before_shift["latest_report"]["report_basis"] == "orders_only"
        assert before_shift["latest_report"]["needs_regeneration"] is False

        with REPORT_0625.open("rb") as file:
            imported = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, XLSX_MIME))],
            )
        assert imported.status_code == 200

        after_shift = client.get("/api/business-days/2026-06-25").json()
        assert after_shift["shift_report_mode"] == "available"
        assert after_shift["latest_report"]["needs_regeneration"] is True
    finally:
        storage.save_station_settings(original)


def test_return_oil_supplement_deducts_net_volume_in_generated_report():
    station = f"回罐站-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            orders = client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            )
        assert orders.status_code == 200
        with REPORT_0625.open("rb") as file:
            imported = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, XLSX_MIME))],
            )
        assert imported.status_code == 200

        saved = client.put(
            "/api/business-days/2026-06-25/supplements/return_oil",
            json={"data": {"rows": [{"oil": "92#", "liters": 10}, {"oil": "95#", "liters": 5}]}, "recorded_by": "站长"},
        )
        assert saved.status_code == 200
        assert saved.json()["supplement"]["data"]["rows"][0]["liters"] == 10

        day = client.get("/api/business-days/2026-06-25")
        assert day.json()["supplements"]["return_oil"]["recorded_by"] == "站长"

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
        assert generated.status_code == 200

        from openpyxl import load_workbook

        files = {item["type"]: item["path"] for item in generated.json()["files"]}
        sales = load_workbook(files["sales_daily"])["销售快报"]
        # 按油品补录的回罐映射到该油品第一把枪，净销量 = 毛走字 - 回罐补录
        assert sales["A21"].value == "92#"
        assert sales["B21"].value == 10761.97
        assert sales["C21"].value == 10
        assert sales["D21"].value == 10751.97
        assert sales["A22"].value == "95#"
        assert sales["C22"].value == 5
        assert sales["D22"].value == round(sales["B22"].value - 5, 2)
        assert sales["B23"].value == 17124.09
        assert sales["C23"].value == 15
        assert sales["D23"].value == 17109.09
        assert sales["H21"].value == "净销量=毛走字-回罐补录"
    finally:
        storage.save_station_settings(original)
