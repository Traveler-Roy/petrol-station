from pathlib import Path
import json

from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.build_info import BUILD_ID
from petrol_station_app.storage import (
    database_path,
    load_business_day_workbook,
    manual_supplements_for_business_day,
    reports_dir,
    save_manual_supplement,
    save_station_settings,
    station_settings,
    upload_record_for_date,
    uploads_dir,
)


FIXTURES = Path(__file__).parent / "fixtures"
client = TestClient(app)


def test_business_day_payload_exposes_latest_generated_report_batch():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        imported = client.post(
            "/api/orders/import",
            files=[(
                "files",
                ("workflow-report-source.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"),
            )],
        )
    assert imported.status_code == 200

    generated = client.post(
        "/api/reports/generate",
        json={"business_date": "2026-06-25", "mode": "preview"},
    )
    assert generated.status_code == 200

    payload = client.get("/api/business-days/2026-06-25").json()
    latest = payload["latest_report"]
    assert latest["business_date"] == "2026-06-25"
    assert latest["generated"] is True
    assert set(latest["files"]) == {"sales_daily", "payment_detail", "shift_handover"}
    assert all(item["download_url"].startswith("/api/reports/file/") for item in latest["files"].values())


def test_health_endpoint_reports_local_status():
    response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json()["status"] == "local-running"
    assert response.json()["build_id"] == BUILD_ID
    assert BUILD_ID.startswith("win7-x86-"), "BUILD_ID 必须保持 win7-x86 交付命名规范"


def test_station_settings_api_persists_business_day_boundary():
    original = station_settings()
    try:
        response = client.put(
            "/api/settings/station",
            json={"settings": {"business_day_boundary": "07:30"}},
        )

        assert response.status_code == 200
        assert response.json()["settings"]["business_day_boundary"] == "07:30"
        fetched = client.get("/api/settings/station")
        assert fetched.status_code == 200
        assert fetched.json()["settings"]["business_day_boundary"] == "07:30"
    finally:
        save_station_settings(original)


def test_order_import_boundary_change_only_affects_future_imports():
    """07:59 belongs to yesterday, while 08:00 starts a new business day.

    Updating the boundary must not migrate records that were already archived.
    """
    import io
    from uuid import uuid4

    import pandas as pd

    original = station_settings()
    station_name = f"业务日边界回归-{uuid4().hex}"

    def workbook_bytes(rows: list[dict]) -> bytes:
        fuel = pd.DataFrame(rows)
        recharge = pd.DataFrame([
            {
                "订单号": f"R-{row['订单号']}",
                "支付时间": row["支付时间"],
                "支付方式": "现金",
                "应付金额": 1.0,
                "实付金额": 1.0,
            }
            for row in rows
        ])
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            fuel.to_excel(writer, sheet_name="油品", index=False)
            recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
        return buffer.getvalue()

    def fuel_row(order_no: str, paid_at: str) -> dict:
        return {
            "订单号": order_no,
            "支付时间": paid_at,
            "支付方式": "微信",
            "应付金额": 100.0,
            "实付金额": 100.0,
            "订单状态": "已支付",
            "枪号": 1,
            "油号": "92#",
            "油量(升)": 10.0,
        }

    try:
        assert client.put(
            "/api/settings/station",
            json={"settings": {**original, "business_day_boundary": "08:00"}},
        ).status_code == 200

        first = client.post(
            "/api/orders/import",
            data={"station": station_name},
            files=[("files", ("boundary-first.xlsx", workbook_bytes([
                fuel_row("F-0759", "2026-07-02 07:59:00"),
                fuel_row("F-0800", "2026-07-02 08:00:00"),
                fuel_row("F-0900", "2026-07-02 09:00:00"),
            ]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
        assert first.status_code == 200
        assert {item["business_date"] for item in first.json()["business_days"]} == {"2026-07-02"}

        assert client.put(
            "/api/settings/station",
            json={"settings": {**original, "business_day_boundary": "06:00"}},
        ).status_code == 200
        later = client.post(
            "/api/orders/import",
            data={"station": station_name},
            files=[("files", ("boundary-later.xlsx", workbook_bytes([
                fuel_row("F-0630", "2026-07-03 06:30:00"),
            ]), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
        assert later.status_code == 200
        assert [item["business_date"] for item in later.json()["business_days"]] == ["2026-07-03"]

        # Earlier records stay in the business days assigned at their import time.
        assert load_business_day_workbook("2026-07-01", station_name) is None
        assert load_business_day_workbook("2026-07-02", station_name) is not None
    finally:
        save_station_settings(original)


def test_rebuild_order_business_days_moves_only_orders_after_explicit_confirmation():
    """Reanalysis uses the saved boundary and leaves non-order records in place."""
    import io
    from uuid import uuid4

    import pandas as pd

    original = station_settings()
    station_name = f"订单重算回归-{uuid4().hex}"
    fuel = pd.DataFrame([{
        "订单号": f"F-{uuid4().hex}",
        "支付时间": "2026-07-24 07:59:43",
        "支付方式": "微信",
        "应付金额": 100.0,
        "实付金额": 100.0,
        "订单状态": "已支付",
        "枪号": 1,
        "油号": "92#",
        "油量(升)": 10.0,
    }])
    recharge = pd.DataFrame([
        {
            "订单号": f"R-{uuid4().hex}",
            "支付时间": "2026-07-24 08:02:00",
            "支付方式": "现金",
            "应付金额": 1.0,
            "实付金额": 1.0,
        },
        {
            "订单号": f"R-{uuid4().hex}",
            "支付时间": "2026-07-24 08:03:00",
            "支付方式": "现金",
            "应付金额": 1.0,
            "实付金额": 1.0,
        },
    ])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    try:
        initial_settings = {
            **original,
            "stations": [*original["stations"], station_name],
            "active_station": station_name,
            "business_day_boundary": "09:00",
        }
        assert client.put("/api/settings/station", json={"settings": initial_settings}).status_code == 200
        imported = client.post(
            "/api/orders/import",
            data={"station": station_name},
            files=[("files", ("rebuild.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
        assert imported.status_code == 200
        assert [item["business_date"] for item in imported.json()["business_days"]] == ["2026-07-23"]
        save_manual_supplement("2026-07-23", "non_oil", {"amount": 1}, station_name=station_name)

        rejected = client.post("/api/settings/rebuild-order-business-days", json={"confirm": False})
        assert rejected.status_code == 422
        assert [item["business_date"] for item in client.get("/api/business-days").json()["days"]] == ["2026-07-23"]

        saved = {**initial_settings, "business_day_boundary": "08:00"}
        assert client.put("/api/settings/station", json={"settings": saved}).status_code == 200
        rebuilt = client.post("/api/settings/rebuild-order-business-days", json={"confirm": True})

        assert rebuilt.status_code == 200
        payload = rebuilt.json()
        assert payload["boundary"] == "08:00"
        assert payload["moved_orders"] == 3
        assert payload["unchanged_orders"] == 0
        assert payload["moves"] == [{"from": "2026-07-23", "to": "2026-07-24", "orders": 3}]
        assert payload["non_order_data"]["manual_supplements"] == {"2026-07-23": 1}
        assert any("不会自动迁移" in warning for warning in payload["warnings"])
        assert [item["business_date"] for item in client.get("/api/business-days").json()["days"]] == ["2026-07-24"]
        assert manual_supplements_for_business_day("2026-07-23", station_name)["non_oil"]["data"] == {"amount": 1}
    finally:
        save_station_settings(original)


def test_legacy_report_keeps_archived_business_date_after_boundary_changes():
    """A legacy upload's report date is fixed when the order is archived."""
    import io
    from uuid import uuid4

    import pandas as pd
    from openpyxl import load_workbook

    original = station_settings()
    order_no = uuid4().hex
    fuel = pd.DataFrame([{
        "订单号": f"F-{order_no}",
        "支付时间": "2025-01-02 07:59:00",
        "支付方式": "微信",
        "应付金额": 100.0,
        "实付金额": 100.0,
        "订单状态": "已支付",
        "枪号": 1,
        "油号": "92#",
        "油量(升)": 10.0,
    }])
    recharge = pd.DataFrame([{
        "订单号": f"R-{order_no}",
        "支付时间": "2025-01-02 07:59:00",
        "支付方式": "现金",
        "应付金额": 1.0,
        "实付金额": 1.0,
    }])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)

    try:
        assert client.put(
            "/api/settings/station",
            json={"settings": {**original, "business_day_boundary": "08:00"}},
        ).status_code == 200
        upload = client.post(
            "/api/orders/validate",
            files={"file": ("archived-boundary.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )
        assert upload.status_code == 200
        assert upload.json()["upload_id"]
        assert upload_record_for_date("2025-01-01")["upload_id"] == upload.json()["upload_id"]

        assert client.put(
            "/api/settings/station",
            json={"settings": {**original, "business_day_boundary": "06:00"}},
        ).status_code == 200
        reports = client.post(
            "/api/reports/generate",
            json={
                "upload_id": upload.json()["upload_id"],
                # A client-supplied date must never override the archived date.
                "shift_input": {"business_date": "2030-12-31"},
            },
        )
        assert reports.status_code == 200
        assert "2025-01-01" in reports.json()["reports"]["sales_daily"]
        title = load_workbook(reports.json()["report_paths"]["sales_daily"])["销售快报"]["A1"].value
        assert "2025年1月1日" in title
    finally:
        save_station_settings(original)


def test_validate_order_upload_returns_dashboard():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        response = client.post(
            "/api/orders/validate",
            files={"file": ("order_details.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["validation"]["ok"] is True
    assert payload["summary"]["raw_fuel_orders"] == 520
    assert payload["summary"]["total_fuel_orders"] == 517
    assert payload["summary"]["excluded_fuel_orders"] == 3
    assert payload["upload_id"]


def test_batch_order_import_returns_business_day_records():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        response = client.post(
            "/api/orders/import",
            files=[("files", ("order_details.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["files"][0]["validation"]["ok"] is True
    assert any(day["business_date"] == "2026-06-25" for day in payload["business_days"])
    day = client.get("/api/business-days/2026-06-25")
    assert day.status_code == 200
    assert day.json()["summary"]["total_fuel_orders"] == 517


def test_one_order_file_is_never_split_across_multiple_business_days():
    import io
    from uuid import uuid4

    import pandas as pd

    fuel = pd.DataFrame([
        {
            "订单号": "F-D1",
            "支付时间": "2026-07-01 10:00:00",
            "支付方式": "微信",
            "应付金额": 100.0,
            "实付金额": 100.0,
            "订单状态": "已支付",
            "枪号": 1,
            "油号": "92#",
            "油量(升)": 10.0,
        },
        {
            "订单号": "F-D2",
            "支付时间": "2026-07-02 10:00:00",
            "支付方式": "微信",
            "应付金额": 200.0,
            "实付金额": 200.0,
            "订单状态": "已支付",
            "枪号": 1,
            "油号": "92#",
            "油量(升)": 20.0,
        },
    ])
    recharge = pd.DataFrame([
        {
            "订单号": "R-D1",
            "支付时间": "2026-07-01 11:00:00",
            "支付方式": "现金",
            "应付金额": 50.0,
            "实付金额": 50.0,
        },
        {
            "订单号": "R-D2",
            "支付时间": "2026-07-02 11:00:00",
            "支付方式": "现金",
            "应付金额": 60.0,
            "实付金额": 60.0,
        },
    ])
    store = pd.DataFrame([{
        "订单号": "S-D1",
        "支付时间": "2026-07-01 12:00:00",
        "支付方式": "支付宝",
        "商品名称": "纸抽",
        "数量": 1,
        "实付金额": 10.0,
    }])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
        store.to_excel(writer, sheet_name="便利店", index=False)

    response = client.post(
        "/api/orders/import",
        data={"station": f"跨日空便利店-{uuid4().hex}"},
        files=[("files", ("two-days.xlsx", buffer.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )

    assert response.status_code == 200
    days = {day["business_date"]: day for day in response.json()["business_days"]}
    assert set(days) == {"2026-07-01"}
    assert days["2026-07-01"]["summary"]["store_orders"] == 1
    assert days["2026-07-01"]["summary"]["store_amount"] == 10.0
    assert days["2026-07-01"]["summary"]["total_fuel_orders"] == 2
    assert days["2026-07-01"]["summary"]["recharge_orders"] == 2


def test_order_import_persists_when_diagnostic_environment_collection_fails(monkeypatch):
    from uuid import uuid4

    station_name = f"诊断失败不阻断-{uuid4().hex}"

    def fail_platform_collection():
        raise RuntimeError("simulated platform failure")

    monkeypatch.setattr(
        "petrol_station_app.diagnostics.platform.platform",
        fail_platform_collection,
    )

    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        response = client.post(
            "/api/orders/import",
            data={"station": station_name},
            files=[
                (
                    "files",
                    (
                        "private-original-name.xlsx",
                        file,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ),
                )
            ],
        )

    assert response.status_code == 200
    assert load_business_day_workbook("2026-06-25", station_name) is not None


def test_reports_generate_preview_for_a_business_day():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        client.post(
            "/api/orders/import",
            files=[("files", ("preview.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    response = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})

    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "preview"
    assert len(payload["files"]) == 3
    assert Path(payload["manifest_path"]).exists()
    manifest = json.loads(Path(payload["manifest_path"]).read_text(encoding="utf-8"))
    assert manifest["business_date"] == "2026-06-25"
    assert Path(manifest["database_backup"]).exists()


def test_shift_return_endpoint_preserves_the_reading_and_reason():
    business_date = "2026-12-31"
    handover = client.put(
        f"/api/shifts/{business_date}/handover",
        json={"payload": {
            "handover_leader": "交班人",
            "handover_employee_id": "E-1",
            "gun_rows": [{"oil": "92#", "gun_no": 1, "start_meter": 100, "end_meter": 150}],
        }},
    )
    assert handover.status_code == 200

    returned = client.post(
        f"/api/shifts/{business_date}/return",
        json={"payload": {
            "takeover_leader": "接班人",
            "takeover_employee_id": "E-2",
            "gun_numbers": [1],
            "return_reason": "油机读数与交班字码不一致",
        }},
    )

    assert returned.status_code == 200
    payload = returned.json()
    row = next(item for item in payload["gun_rows"] if item["gun_no"] == 1)
    assert payload["status"] == "draft"
    assert payload["return_reason"] == "油机读数与交班字码不一致"
    assert row["handover_status"] == "draft"
    assert row["end_meter"] == 150


def test_formal_report_uses_confirmed_shift_rows_not_request_overrides():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        client.post(
            "/api/orders/import",
            files=[("files", ("formal-source.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    handover = client.put(
        "/api/shifts/2026-06-25/handover",
        json={
            "payload": {
                "shift_start": "2026-06-25T08:00",
                "shift_end": "2026-06-26T08:00",
                "handover_leader": "交班员",
                "handover_employee_id": "E-01",
                "gun_rows": [
                    {"gun_no": 1, "oil": "92#", "start_meter": 100, "end_meter": 160, "returned_liters": 10},
                    {"gun_no": 13, "oil": "95#", "start_meter": 200, "end_meter": 260, "returned_liters": 5},
                ],
            }
        },
    )
    assert handover.status_code == 200
    takeover = client.post(
        "/api/shifts/2026-06-25/takeover",
        json={"payload": {"gun_numbers": [1, 13], "takeover_leader": "接班员", "takeover_employee_id": "E-02"}},
    )
    assert takeover.status_code == 200
    assert takeover.json()["status"] == "confirmed"

    client.put(
        "/api/business-days/2026-06-25/supplements/payment_review",
        json={"data": {"confirmed_without_changes": True}, "recorded_by": "财务"},
    )
    generated = client.post(
        "/api/reports/generate",
        json={
            "business_date": "2026-06-25",
            "mode": "formal",
            "shift_input": {"gun_rows": [{"gun_no": 1, "oil": "92#", "start_meter": 1, "end_meter": 9999}]},
        },
    )

    assert generated.status_code == 200
    from openpyxl import load_workbook

    sales_path = next(item["path"] for item in generated.json()["files"] if item["type"] == "sales_daily")
    sales = load_workbook(sales_path)["销售快报"]
    assert sales["A3"].value == "订单销量(L)"
    assert sales["B9"].value == 10053.66
    assert sales["B10"].value == 5680.5
    assert sales["A18"].value is None

    shift_path = next(item["path"] for item in generated.json()["files"] if item["type"] == "shift_handover")
    shift = load_workbook(shift_path)["油交接班表"]
    assert [shift.cell(6, col).value for col in range(1, 6)] == ["92#", 1, 100, 160, 60]
    assert [shift.cell(7, col).value for col in range(1, 6)] == ["95#", 13, 200, 260, 60]


def test_shift_draft_api_returns_configured_template_and_saved_values():
    response = client.put(
        "/api/shifts/2026-07-09/draft",
        json={
            "payload": {
                "gun_rows": [{"gun_no": 1, "oil": "92#", "start_meter": 100, "end_meter": None}],
                "tank_rows": [{"tank_no": 2, "oil": "92#", "opening_liters": 16461, "closing_liters": None}],
            }
        },
    )

    assert response.status_code == 200
    payload = response.json()
    guns = {item["gun_no"]: item for item in payload["gun_rows"]}
    assert len(guns) == 22
    assert guns[1]["start_meter"] == 100
    assert guns[1]["end_meter"] is None
    assert guns[1]["handover_status"] == "draft"
    assert any(item["tank_no"] == 2 and item["oil"] == "92#" for item in payload["tank_rows"])


def test_business_day_report_generation_is_listed_in_report_history():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        client.post(
            "/api/orders/import",
            files=[("files", ("history-source.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
    assert generated.status_code == 200

    history = client.get("/api/reports/history")
    assert history.status_code == 200
    archive_dir = generated.json()["archive"]["absolute_dir"]
    item = next(row for row in history.json()["reports"] if row["folder"] == archive_dir)
    assert set(item["reports"]) == {"sales_daily", "payment_detail", "shift_handover"}
    assert "/盈曦建北加油站/2026-06-25/" in item["folder"].replace("\\", "/")


def test_customer_reference_import_is_available_on_business_day():
    with (FIXTURES / "sales_daily.xls").open("rb") as file:
        response = client.post(
            "/api/references/import",
            data={"business_date": "2026-06-25"},
            files=[("files", ("sales_daily.xls", file, "application/vnd.ms-excel"))],
        )

    assert response.status_code == 200
    day = client.get("/api/business-days/2026-06-25")
    assert day.status_code == 200
    assert day.json()["references"]["sales_daily"]["read_only"] is True
    assert any(item["key"] == "oil_volume" for item in day.json()["reconciliation"])


def test_manual_supplement_endpoint_keeps_business_day_data_auditable():
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"cash_amount": 891.7, "payment_method": "现金"}, "recorded_by": "财务A", "reason": "POS 班结"},
    )

    assert response.status_code == 200
    assert response.json()["supplement"]["data"]["cash_amount"] == 891.7
    day = client.get("/api/business-days/2026-06-25")
    assert day.json()["supplements"]["non_oil"]["recorded_by"] == "财务A"


def test_manual_supplement_delete_restores_unrecorded_state():
    saved = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"cash_amount": 891.7, "payment_method": "现金"}, "recorded_by": "财务A", "reason": "POS 班结"},
    )
    assert saved.status_code == 200
    assert "non_oil" in client.get("/api/business-days/2026-06-25").json()["supplements"]

    deleted = client.delete("/api/business-days/2026-06-25/supplements/non_oil")
    assert deleted.status_code == 200
    assert deleted.json() == {"business_date": "2026-06-25", "deleted": "non_oil"}
    assert "non_oil" not in client.get("/api/business-days/2026-06-25").json()["supplements"]

    # 已删除的记录再次删除返回 404，避免前端误判
    again = client.delete("/api/business-days/2026-06-25/supplements/non_oil")
    assert again.status_code == 404

    # 未删除记录仍保留
    keep = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"cash_amount": 500.0, "payment_method": "现金"}, "recorded_by": "财务A"},
    )
    assert keep.status_code == 200


def test_business_day_reports_use_saved_non_oil_supplement():
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"cash_amount": 891.7, "payment_method": "现金"}, "recorded_by": "财务A", "reason": "POS 班结"},
    )
    assert response.status_code == 200

    generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
    assert generated.status_code == 200
    payment_path = next(item["path"] for item in generated.json()["files"] if item["type"] == "payment_detail")

    from openpyxl import load_workbook

    payment = load_workbook(payment_path)["收款明细"]
    assert payment["E11"].value == 891.7


def test_business_day_reports_use_saved_price_detail_supplement():
    response = client.put(
        "/api/business-days/2026-06-25/supplements/price_detail",
        json={
            "data": {"rows": [{"oil": "92#", "unit_price": 5.83, "today_volume": 1450.12, "previous_volume": 0, "traffic_count": 346, "cumulative_tons": 249.87}]},
            "recorded_by": "财务A",
            "reason": "客户快报核对",
        },
    )
    assert response.status_code == 200

    generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
    assert generated.status_code == 200
    sales_path = next(item["path"] for item in generated.json()["files"] if item["type"] == "sales_daily")

    from openpyxl import load_workbook

    detail = load_workbook(sales_path)["快报明细"]
    assert detail["A4"].value == "92#"
    assert detail["B4"].value == 5.83


def test_validate_order_upload_rejects_sales_daily_template():
    with (FIXTURES / "sales_daily.xls").open("rb") as file:
        response = client.post(
            "/api/orders/validate",
            files={"file": ("sales_daily.xls", file, "application/vnd.ms-excel")},
        )

    assert response.status_code == 400
    assert "销售日报" in response.json()["detail"][0]


def test_generate_reports_returns_download_links():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        upload = client.post(
            "/api/orders/validate",
            files={"file": ("order_details.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).json()
    station_name = f"测试站{upload['upload_id'][:6]}"

    response = client.post(
        "/api/reports/generate",
        json={"upload_id": upload["upload_id"], "shift_input": {"station_name": station_name}},
    )

    assert response.status_code == 200
    payload = response.json()
    reports = payload["reports"]
    assert set(reports) == {"sales_daily", "payment_detail", "shift_handover"}
    assert reports["sales_daily"].endswith(f"/销售日报_{station_name}_2026-06-25.xlsx")
    archive_dir = payload["archive"]["relative_dir"].replace("\\", "/")
    assert f"runtime/reports/{station_name}/2026-06-25/" in archive_dir
    assert Path(archive_dir).name.startswith("20260625_")
    assert payload["archive"]["absolute_dir"]


def test_report_history_and_operation_logs_are_persisted():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        upload = client.post(
            "/api/orders/validate",
            files={"file": ("order_details.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).json()
    station_name = f"测试站{upload['upload_id'][:6]}"

    generated = client.post(
        "/api/reports/generate",
        json={"upload_id": upload["upload_id"], "shift_input": {"station_name": station_name}},
    )
    generated_again = client.post(
        "/api/reports/generate",
        json={"upload_id": upload["upload_id"], "shift_input": {"station_name": station_name}},
    )
    assert generated.status_code == 200
    assert generated_again.status_code == 200
    assert database_path().exists()
    assert list((uploads_dir() / "orders").glob(f"**/{upload['upload_id']}_*"))
    station_report_dir = reports_dir() / station_name / "2026-06-25"
    assert len([path for path in station_report_dir.iterdir() if path.is_dir()]) >= 2

    history = client.get("/api/reports/history")
    assert history.status_code == 200
    history_item = next(item for item in history.json()["reports"] if item["upload_id"] == upload["upload_id"])
    assert history_item["folder"] == generated_again.json()["archive"]["absolute_dir"]
    sales_filename = f"销售日报_{station_name}_2026-06-25.xlsx"
    assert history_item["report_paths"]["sales_daily"].endswith(sales_filename)
    download = client.get(f"/api/reports/download/{upload['upload_id']}/{sales_filename}")
    assert download.status_code == 200

    logs = client.get("/api/logs")
    assert logs.status_code == 200
    actions = [item["action"] for item in logs.json()["operations"]]
    assert "order_upload_validated" in actions
    assert "reports_generated" in actions


def test_dashboard_current_and_day_history_survive_refresh():
    with (FIXTURES / "order_details.xlsx").open("rb") as file:
        upload = client.post(
            "/api/orders/validate",
            files={"file": ("order_details.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
        ).json()

    current = client.get("/api/dashboard/current")
    assert current.status_code == 200
    payload = current.json()
    assert payload["upload_id"] == upload["upload_id"]
    assert payload["business_date"] == "2026-06-25"
    assert payload["summary"]["total_fuel_orders"] == 517
    assert "analytics" in payload
    assert set(payload["analytics"]) == {"forecast", "rfm", "high_value_members"}

    days = client.get("/api/dashboard/days")
    assert days.status_code == 200
    assert any(day["business_date"] == "2026-06-25" for day in days.json()["days"])

    selected = client.get("/api/dashboard/day/2026-06-25")
    assert selected.status_code == 200
    assert selected.json()["upload_id"] == upload["upload_id"]


def test_import_batches_api_lists_and_deletes_a_batch(tmp_path):
    from uuid import uuid4

    from openpyxl import load_workbook

    workbook = load_workbook(FIXTURES / "order_details.xlsx")
    workbook["油品"]["A2"] = f"API-IMPORTS-{uuid4().hex[:12]}"
    target = tmp_path / "imports-api.xlsx"
    workbook.save(target)
    with target.open("rb") as file:
        imported = client.post(
            "/api/orders/import",
            files=[("files", ("imports-api.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
    assert imported.status_code == 200
    inserted = imported.json()["files"][0]["imports"][0]["inserted_orders"]
    assert inserted > 0

    listing = client.get("/api/imports")
    assert listing.status_code == 200
    batch = next(item for item in listing.json()["batches"] if item["filename"] == "imports-api.xlsx")
    assert batch["created_at"]
    assert "2026-06-25" in batch["business_dates"]
    assert batch["order_counts"]["total"] == inserted
    assert batch["order_counts"]["fuel"] >= 1
    assert set(batch["day_flags"]["2026-06-25"]) == {"has_shift", "has_reports"}

    deleted = client.delete(f"/api/imports/{batch['id']}")
    assert deleted.status_code == 200
    payload = deleted.json()
    assert payload["filename"] == "imports-api.xlsx"
    assert payload["deleted_orders"] == inserted
    day = next(item for item in payload["business_dates"] if item["business_date"] == "2026-06-25")
    assert {"business_date", "deleted_orders", "remaining_orders", "has_shift", "has_reports"} <= set(day)
    assert payload["remaining_days"] == [item["business_date"] for item in payload["business_dates"] if item["remaining_orders"] > 0]

    remaining = client.get("/api/imports")
    assert all(item["id"] != batch["id"] for item in remaining.json()["batches"])


def test_delete_import_batch_api_returns_404_for_unknown_id():
    response = client.delete("/api/imports/import_missing_batch")

    assert response.status_code == 404


def test_business_day_payload_exposes_previous_day_summary_for_delta_badges(tmp_path):
    import io
    from uuid import uuid4

    import pandas as pd

    from petrol_station_app.storage import save_station_settings, station_settings

    def order_file_bytes(tag: str, payment_time: str, fuel_paid: float, volume: float) -> bytes:
        fuel = pd.DataFrame([{
            "订单号": f"F-{tag}", "支付时间": payment_time, "支付方式": "微信",
            "应付金额": fuel_paid, "实付金额": fuel_paid, "订单状态": "已支付",
            "枪号": 1, "油号": "92#", "油量(升)": volume,
        }])
        recharge = pd.DataFrame([{
            "订单号": f"R-{tag}", "支付时间": payment_time, "支付方式": "微信",
            "应付金额": 100.0, "实付金额": 100.0,
        }])
        store = pd.DataFrame([{
            "订单号": f"S-{tag}", "支付时间": payment_time, "支付方式": "微信",
            "商品名称": "纸抽", "数量": 1, "实付金额": 10.0,
        }])
        buffer = io.BytesIO()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            fuel.to_excel(writer, sheet_name="油品", index=False)
            recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
            store.to_excel(writer, sheet_name="便利店", index=False)
        return buffer.getvalue()

    station = f"环比站-{uuid4().hex[:6]}"
    for tag, payment_time, fuel_paid, volume in [
        ("d1", "2026-06-25 10:00:00", 200.0, 20.0),
        ("d2", "2026-06-26 10:00:00", 400.0, 40.0),
    ]:
        imported = client.post(
            "/api/orders/import",
            data={"station": station},
            files=[("files", (f"delta-{tag}.xlsx", order_file_bytes(tag, payment_time, fuel_paid, volume),
                              "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
        assert imported.status_code == 200

    original = station_settings()
    settings = {**original, "stations": [*original["stations"], station], "active_station": station}
    try:
        assert client.put("/api/settings/station", json={"settings": settings}).status_code == 200

        first_day = client.get("/api/business-days/2026-06-25")
        assert first_day.status_code == 200
        assert first_day.json()["previous_summary"] is None

        second_day = client.get("/api/business-days/2026-06-26")
        assert second_day.status_code == 200
        payload = second_day.json()
        assert payload["summary"]["paid_amount"] == 510.0
        assert payload["previous_summary"]["paid_amount"] == 310.0
        assert payload["previous_summary"]["total_volume_liters"] == 20.0
    finally:
        save_station_settings(original)


def test_imports_api_includes_day_flags_for_delete_warnings(tmp_path):
    from uuid import uuid4

    from openpyxl import load_workbook

    workbook = load_workbook(FIXTURES / "order_details.xlsx")
    workbook["油品"]["A2"] = f"API-FLAGS-{uuid4().hex[:12]}"
    target = tmp_path / "imports-flags.xlsx"
    workbook.save(target)
    with target.open("rb") as file:
        imported = client.post(
            "/api/orders/import",
            files=[("files", ("imports-flags.xlsx", file, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )
    assert imported.status_code == 200

    listing = client.get("/api/imports")
    assert listing.status_code == 200
    batch = next(item for item in listing.json()["batches"] if item["filename"] == "imports-flags.xlsx")
    assert sorted(batch["day_flags"]) == batch["business_dates"]
    assert all(set(flags) == {"has_shift", "has_reports"} for flags in batch["day_flags"].values())


def _history_test_workbook(tag: str, payment_time: str, amount: float = 100.0):
    import pandas as pd

    from petrol_station_app.models import OrderWorkbook

    return OrderWorkbook(
        path=f"{tag}.xlsx",
        fuel=pd.DataFrame([{
            "订单号": f"F-{tag}",
            "支付时间": payment_time,
            "支付方式": "微信",
            "应付金额": amount,
            "实付金额": amount,
            "订单状态": "已支付",
            "消单状态": "已消单",
            "枪号": 1,
            "油号": "92#",
            "油量(升)": amount / 10,
        }]),
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def test_business_day_history_api_is_single_pass_and_skips_operational_analytics(monkeypatch, tmp_path):
    import importlib
    from uuid import uuid4

    from petrol_station_app import storage

    app_module = importlib.import_module("petrol_station_app.app")
    station = f"历史接口站-{uuid4().hex}"
    original = station_settings()
    try:
        for index, business_date in enumerate(["2026-07-27", "2026-07-28"]):
            workbook = _history_test_workbook(
                f"history-{index}-{uuid4().hex}", f"{business_date} 10:00:00", 100 + index * 50
            )
            storage.record_order_import(
                f"history-{index}.xlsx",
                f"history-hash-{uuid4().hex}",
                tmp_path / f"history-{index}.xlsx",
                {business_date: workbook},
                station,
            )
        save_station_settings({
            **original,
            "stations": list(dict.fromkeys([*original["stations"], station])),
            "active_station": station,
            "business_day_boundary": "08:00",
        })

        real_load = app_module.load_business_day_workbook
        real_history = app_module.report_history
        load_counts = {}
        report_history_calls = 0

        def counted_load(business_date, station_name):
            load_counts[business_date] = load_counts.get(business_date, 0) + 1
            return real_load(business_date, station_name)

        def counted_report_history(station_name):
            nonlocal report_history_calls
            report_history_calls += 1
            return real_history(station_name)

        def forbidden_analytics(*args, **kwargs):
            raise AssertionError("history API must not build operational analytics")

        monkeypatch.setattr(app_module, "load_business_day_workbook", counted_load)
        monkeypatch.setattr(app_module, "report_history", counted_report_history)
        monkeypatch.setattr(app_module, "build_operational_analytics", forbidden_analytics)

        response = client.get("/api/business-day-history")

        assert response.status_code == 200
        payload = response.json()
        assert payload["boundary"] == "08:00"
        assert [row["business_date"] for row in payload["days"]] == ["2026-07-28", "2026-07-27"]
        assert all({
            "business_date", "status", "shift_report_mode", "updated_at", "order_count",
            "first_payment_time", "last_payment_time", "has_shift_report", "source_count",
            "summary", "latest_report",
        } <= set(row) for row in payload["days"])
        assert all(set(row["latest_report"]) == {
            "generated", "report_basis", "needs_regeneration"
        } for row in payload["days"])
        assert load_counts == {"2026-07-28": 1, "2026-07-27": 1}
        assert report_history_calls == 1
    finally:
        save_station_settings(original)


def test_business_day_detail_light_mode_preserves_fields_without_loading_history_analytics(monkeypatch, tmp_path):
    import importlib
    from uuid import uuid4

    from petrol_station_app import storage

    app_module = importlib.import_module("petrol_station_app.app")
    station = f"轻量详情站-{uuid4().hex}"
    original = station_settings()
    try:
        for index, business_date in enumerate(["2026-07-27", "2026-07-28"]):
            storage.record_order_import(
                f"detail-{index}.xlsx",
                f"detail-hash-{uuid4().hex}",
                tmp_path / f"detail-{index}.xlsx",
                {business_date: _history_test_workbook(
                    f"detail-{index}-{uuid4().hex}", f"{business_date} 10:00:00", 100 + index * 50
                )},
                station,
            )
        save_station_settings({
            **original,
            "stations": list(dict.fromkeys([*original["stations"], station])),
            "active_station": station,
        })

        real_load = app_module.load_business_day_workbook
        load_counts = {}

        def counted_load(business_date, station_name):
            load_counts[business_date] = load_counts.get(business_date, 0) + 1
            return real_load(business_date, station_name)

        def forbidden_analytics(*args, **kwargs):
            raise AssertionError("light detail must not build operational analytics")

        monkeypatch.setattr(app_module, "load_business_day_workbook", counted_load)
        monkeypatch.setattr(app_module, "build_operational_analytics", forbidden_analytics)

        light = client.get("/api/business-days/2026-07-28?include_analytics=false")

        assert light.status_code == 200
        light_payload = light.json()
        assert light_payload["analytics"] is None
        assert light_payload["previous_summary"] is None
        assert {
            "summary", "references", "supplements", "shift_report", "source_batches",
            "latest_report", "reconciliation",
        } <= set(light_payload)
        assert load_counts == {"2026-07-28": 1}

        load_counts.clear()
        analytics_calls = 0

        def fake_analytics(*args, **kwargs):
            nonlocal analytics_calls
            analytics_calls += 1
            return {"forecast": {}, "rfm": {}, "high_value_members": []}

        monkeypatch.setattr(app_module, "build_operational_analytics", fake_analytics)
        full = client.get("/api/business-days/2026-07-28")

        assert full.status_code == 200
        full_payload = full.json()
        assert full_payload["previous_summary"]["paid_amount"] == 100.0
        assert set(full_payload["analytics"]) == {"forecast", "rfm", "high_value_members"}
        assert analytics_calls == 1
        assert load_counts == {"2026-07-28": 1, "2026-07-27": 1}
    finally:
        save_station_settings(original)
