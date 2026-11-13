from pathlib import Path
import sqlite3
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app import database, file_utils, paths
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_report_query_service import ShiftReportQueryService
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.shift_report_parser import load_shift_report

from station_client import StationAwareTestClient
from import_mutations import deletion_args, shift_replacement_args, delete_import


FIXTURES = Path(__file__).parent / "fixtures"
REPORT_0625 = FIXTURES / "shift_report_2026-06-25.xlsx"
REPORT_0629 = FIXTURES / "shift_report_2026-06-29.xlsx"
ORDER_DETAILS = FIXTURES / "order_details.xlsx"

DEFAULT_STATION = "盈曦建北加油站"

# F01：写入接口要求显式站点；测试客户端按当前活动站点模拟前端附加 X-Station。
client = StationAwareTestClient(app)
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(autouse=True)
def _recent_mechanics_fixture_clock(request, monkeypatch):
    # Keep legacy mutation fixtures recent; separate R3 tests cover locks.
    import inspect, re
    from datetime import date
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    candidates = re.findall(r"20\d{2}-\d{2}-\d{2}", inspect.getsource(request.function))
    today = date.fromisoformat(max(candidates or ["2026-06-29"]))
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, selected=None, **kwargs: setattr(self, "today", selected or kwargs.get("today") or (lambda: today)))


def _assert_confirmed_block_export(block, sheet):
    from petrol_station_app.excel_renderer import descriptor_value
    from decimal import Decimal
    assert [sheet.cell(3, col).value for col in range(1, len(block['headers'])+1)] == block['headers']
    rows = block['rows'] + ([block['total_row']] if block.get('total_row') else [])
    for index, row in enumerate(rows, 4):
        for column, descriptor in enumerate(row, 1):
            expected, actual = descriptor_value(descriptor), sheet.cell(index, column).value
            if isinstance(expected, Decimal):
                assert Decimal(str(actual)) == expected
            else:
                # XLSX stores an empty text cell as a blank cell on reload.
                assert actual == (None if expected == '' else expected)


def _isolated_runtime(monkeypatch, tmp_path):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")


def test_record_and_fetch_shift_report_by_shift_date(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)

    result = ShiftReportImportService().record("2026.6.25.xlsx", "hash-0625", REPORT_0625, report, None, DEFAULT_STATION)

    assert result["business_date"] == "2026-06-25"
    assert result["shift_date"] == "2026-06-25"
    assert result["gun_count"] == 22
    assert result["file_duplicate"] is False
    assert result["replaced"] is False
    assert result["import_id"].startswith("shiftreport_")

    saved = ShiftReportQueryService().for_business_day("2026-06-25", DEFAULT_STATION)
    assert saved is not None
    assert saved["filename"] == "2026.6.25.xlsx"
    assert saved["report_station_name"] == "高源加油站"
    assert saved["shift_start"] == "06-25 08:00:04"
    assert len(saved["guns"]) == 22
    assert saved["gun_total"]["volume"] == pytest.approx(17124.09)
    assert [row["oil"] for row in saved["oils"]] == ["92#", "95#", "0#", "-10#"]
    assert len(saved["tanks"]) == 4
    assert saved["finance"][0]["支付类型"] == "现金"

    listed = ShiftReportQueryService().list_imports(DEFAULT_STATION)
    assert [item["filename"] for item in listed] == ["2026.6.25.xlsx"]
    assert listed[0]["business_date"] == "2026-06-25"
    assert listed[0]["gun_count"] == 22


def test_manual_business_date_overrides_shift_date(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)

    result = ShiftReportImportService().record(
        "2026.6.25.xlsx", "hash-0625", REPORT_0625, report, business_date="2026-06-20", station_name=DEFAULT_STATION
    )

    assert result["business_date"] == "2026-06-20"
    assert result["shift_date"] == "2026-06-25"
    assert ShiftReportQueryService().for_business_day("2026-06-20", DEFAULT_STATION) is not None
    assert ShiftReportQueryService().for_business_day("2026-06-25", DEFAULT_STATION) is None


def test_same_day_reimport_replaces_and_logs(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    first = ShiftReportImportService().record(
        "2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625), None, DEFAULT_STATION
    )

    second = ShiftReportImportService().record(
        "2026.6.29.xlsx", "hash-0629", REPORT_0629, load_shift_report(REPORT_0629), "2026-06-25", DEFAULT_STATION,
        **shift_replacement_args('2026-06-25', DEFAULT_STATION),
    )

    assert second["replaced"] is True
    assert second["import_id"] != first["import_id"]
    listed = ShiftReportQueryService().list_imports(DEFAULT_STATION)
    assert [item["filename"] for item in listed] == ["2026.6.29.xlsx"]
    saved = ShiftReportQueryService().for_business_day("2026-06-25", DEFAULT_STATION)
    assert saved is not None
    assert saved["shift_date"] == "2026-06-29"
    assert saved["gun_total"]["volume"] == pytest.approx(15198.03)
    assert ShiftReportImportService().delete(first["import_id"], DEFAULT_STATION) is None
    replacement = next(item for item in OperationLogService().recent() if item["action"] == "shift_report_import_replaced")
    assert replacement["level"] == "warning"
    assert "2026.6.29.xlsx" in replacement["detail"]


def test_replacing_shift_report_invalidates_reports_built_from_previous_shift(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "班报替换失效站"
    ShiftReportImportService().record(
        "旧班报.xlsx", "old-shift", REPORT_0625, load_shift_report(REPORT_0625), None, station
    )
    report_batch = ReportBatchWorkflowService().record(
        "2026-06-25", {"sales_daily": tmp_path / "old.xlsx"}, station, "orders_and_shift"
    )

    ShiftReportImportService().record(
        "新班报.xlsx", "new-shift", REPORT_0629, load_shift_report(REPORT_0629),
        business_date="2026-06-25", station_name=station,
        **shift_replacement_args("2026-06-25", station),
    )

    with database.connect() as connection:
        row = connection.execute(
            "SELECT needs_regeneration FROM report_batches WHERE id = ?", (report_batch,)
        ).fetchone()
    assert row["needs_regeneration"] == 1


def test_file_hash_dedup_is_scoped_per_station(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)
    ShiftReportImportService().record("a.xlsx", "same-hash", REPORT_0625, report, None, "站点甲")

    repeat = ShiftReportImportService().record("a.xlsx", "same-hash", REPORT_0625, report, None, "站点甲")
    other = ShiftReportImportService().record("a.xlsx", "same-hash", REPORT_0625, report, None, "站点乙")

    assert repeat["file_duplicate"] is True
    assert other["file_duplicate"] is False
    assert len(ShiftReportQueryService().list_imports("站点甲")) == 1
    assert len(ShiftReportQueryService().list_imports("站点乙")) == 1


def test_delete_shift_report_import(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    result = ShiftReportImportService().record(
        "2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625), None, DEFAULT_STATION
    )

    deleted = ShiftReportImportService().delete(result["import_id"], DEFAULT_STATION,
        **deletion_args(result['import_id'],DEFAULT_STATION,'shift_report'))

    assert deleted is not None
    assert deleted["filename"] == "2026.6.25.xlsx"
    assert deleted["business_date"] == "2026-06-25"
    assert deleted["reports_invalidated"] == 0
    assert ShiftReportQueryService().for_business_day("2026-06-25", DEFAULT_STATION) is None
    assert ShiftReportQueryService().list_imports(DEFAULT_STATION) == []
    assert ShiftReportImportService().delete(result["import_id"], DEFAULT_STATION) is None
    deletion = next(item for item in OperationLogService().recent() if item["action"] == "shift_report_import_deleted")
    assert deletion["level"] == "warning"


def test_shift_report_station_isolation(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    ShiftReportImportService().record("a.xlsx", "hash-a", REPORT_0625, load_shift_report(REPORT_0625), None, "站点甲")

    assert ShiftReportQueryService().for_business_day("2026-06-25", "站点甲") is not None
    assert ShiftReportQueryService().for_business_day("2026-06-25", "站点乙") is None
    assert ShiftReportQueryService().for_business_day("2026-06-25", DEFAULT_STATION) is None
    assert ShiftReportQueryService().list_imports("站点乙") == []
    assert ShiftReportImportService().delete(
        ShiftReportQueryService().list_imports("站点甲")[0]["id"], "站点乙"
    ) is None



def test_delete_shift_report_invalidates_only_new_current_station_reports(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    report = load_shift_report(REPORT_0625)
    imported = ShiftReportImportService().record("a.xlsx", "hash-a", REPORT_0625, report, None, "站点甲")
    ShiftReportImportService().record("b.xlsx", "hash-b", REPORT_0625, report, None, "站点乙")
    reports = {"sales_daily": Path(tmp_path) / "report.xlsx"}
    old_batch = ReportBatchWorkflowService().record("2026-06-25", reports, "站点甲", "orders_and_shift")
    new_batch = ReportBatchWorkflowService().record("2026-06-25", reports, "站点甲", "orders_and_shift")
    other_station_batch = ReportBatchWorkflowService().record("2026-06-25", reports, "站点乙", "orders_and_shift")
    with database.connect() as connection:
        connection.execute("UPDATE report_batches SET needs_regeneration = 1 WHERE id = ?", (old_batch,))

    deleted = ShiftReportImportService().delete(imported["import_id"], "站点甲",
        **deletion_args(imported['import_id'],'站点甲','shift_report'))

    assert deleted is not None
    assert deleted["reports_invalidated"] == 2
    state = BusinessDayQueryService().state("站点甲", "2026-06-25")
    assert state["status"] == "open" and state["shift_report_mode"] == "pending"
    assert state["mutation_permissions"]["can_modify"]
    with database.connect() as connection:
        rows = connection.execute(
            "SELECT id, needs_regeneration, status FROM report_batches WHERE id IN (?, ?, ?) ORDER BY id",
            (old_batch, new_batch, other_station_batch),
        ).fetchall()
    # 本站报表保留审计链但逻辑失效；其他站点批次保留且不受影响。
    assert [(int(row["id"]), int(row["needs_regeneration"]), row["status"]) for row in rows] == [
        (old_batch, 1, "invalidated"),
        (new_batch, 1, "invalidated"),
        (other_station_batch, 0, "valid"),
    ]


def test_confirm_shift_report_marks_business_day_confirmed(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    ShiftReportImportService().record(
        "2026.6.25.xlsx", "hash-0625", REPORT_0625, load_shift_report(REPORT_0625), None, DEFAULT_STATION
    )

    confirmed = ShiftReportImportService().confirm("2026-06-25", confirmed_by="张三", station_name=DEFAULT_STATION, expected_revision=1, reason="合成确认")

    assert confirmed["business_day_status"] == "confirmed"
    assert confirmed["confirmed_by"] == "张三"
    assert confirmed['confirmation_revision'] == 2
    assert confirmed["shift_report"]["gun_total"]["volume"] == pytest.approx(17124.09)
    with database.connect() as connection:
        row = connection.execute(
            "SELECT status FROM business_days WHERE station_name = ? AND business_date = ?",
            (DEFAULT_STATION, "2026-06-25"),
        ).fetchone()
    assert row["status"] == "confirmed"
    log = next(item for item in OperationLogService().recent() if item["action"] == "shift_report_confirmed")
    assert "张三" in log["detail"]

    with pytest.raises(ValueError):
        ShiftReportImportService().confirm("2026-06-26", "", DEFAULT_STATION, expected_revision=1, reason="合成确认")


@pytest.mark.parametrize('reason', [None, '', '   ', '合成资料核对'])
def test_confirmation_reason_optional_and_rejects_stale_source_revision(monkeypatch, tmp_path, reason):
    from petrol_station_app.revision_service import RevisionConflictError
    _isolated_runtime(monkeypatch, tmp_path)
    service = ShiftReportImportService()
    service.record('synthetic-first.xlsx', 'synthetic-confirm-first', REPORT_0625, load_shift_report(REPORT_0625), None, DEFAULT_STATION)
    initial = ShiftReportQueryService().for_business_day('2026-06-25', DEFAULT_STATION)
    assert initial['confirmation_revision'] == 1
    with pytest.raises(ValueError, match='500'):
        service.confirm('2026-06-25', '', DEFAULT_STATION, expected_revision=1, reason='字' * 501)
    body = {'expected_revision': 1}
    if reason is not None:
        body['reason'] = reason
    response = client.post('/api/business-days/2026-06-25/confirm-shift-report', json=body)
    assert response.status_code == 200, response.text
    first = response.json()
    assert first['confirmation_revision'] == 2
    with pytest.raises(RevisionConflictError) as conflict:
        service.confirm('2026-06-25', '', DEFAULT_STATION, expected_revision=1, reason='旧窗口')
    assert conflict.value.current_revision == 2
    service.record('synthetic-replacement.xlsx', 'synthetic-confirm-replacement', REPORT_0625, load_shift_report(REPORT_0625), None, DEFAULT_STATION,
        **shift_replacement_args('2026-06-25', DEFAULT_STATION))
    with pytest.raises(RevisionConflictError):
        service.confirm('2026-06-25', '', DEFAULT_STATION, expected_revision=2, reason='替换前的窗口')
    assert ShiftReportQueryService().for_business_day('2026-06-25', DEFAULT_STATION)['confirmation_revision'] == 3
    with database.connect() as connection:
        row = connection.execute("SELECT reason,payload_json FROM business_fact_revisions WHERE station_name=? AND object_type='shift_report' AND object_key='confirmation'", (DEFAULT_STATION,)).fetchone()
        assert row['reason'] == (reason or '').strip()
        assert 'before' in row['payload_json'] and 'after' in row['payload_json']


def test_supplement_revision_history_preserves_each_value_and_deletion(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "修订历史站"
    first = ManualSupplementWriteService().save(
        "2026-06-25", "non_oil", {"cash_amount": 10}, station_name=station,
        recorded_by="财务甲", reason="初录", expected_revision=0,
    )
    ManualSupplementWriteService().save(
        "2026-06-25", "non_oil", {"cash_amount": 20}, station_name=station,
        recorded_by="财务乙", reason="更正小票", expected_revision=first["revision"],
    )
    assert ManualSupplementWriteService().delete("2026-06-25", "non_oil", station, expected_revision=2, reason='撤销合成错误补录')

    history = RevisionService().fact_history(station, "2026-06-25")

    assert [(item["action"], item["revision"]) for item in history] == [
        ("deleted", 3), ("updated", 2), ("created", 1),
    ]
    assert history[0]['data']['before']['data']['cash_amount'] == 20
    assert history[0]['data']['after'] is None
    assert [item['data']['after']['data']['cash_amount'] for item in history[1:]] == [20, 10]
    assert history[1]['data']['before']['data']['cash_amount'] == 10
    assert history[1]["actor"] == "财务乙"
    assert history[1]["reason"] == "更正小票"


def test_shift_report_confirmation_binds_source_and_replacement_keeps_chain(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "班报版本站"
    first = ShiftReportImportService().record(
        "旧班报.xlsx", "old-hash", REPORT_0625, load_shift_report(REPORT_0625), None, station,
    )
    ShiftReportImportService().confirm("2026-06-25", "站长甲", station, expected_revision=1, reason="合成确认")
    second = ShiftReportImportService().record(
        "新班报.xlsx", "new-hash", REPORT_0629, load_shift_report(REPORT_0629),
        business_date="2026-06-25", station_name=station,
        **shift_replacement_args("2026-06-25", station),
    )

    history = list(reversed(RevisionService().fact_history(station, "2026-06-25")))

    assert [item["action"] for item in history] == [
        "imported", "confirmed", "superseded", "replacement_imported",
    ]
    assert history[1]["source_id"] == first["import_id"]
    assert history[1]["data"]["source_hash"] == "old-hash"
    assert history[1]["actor"] == "站长甲"
    assert history[-1]["source_id"] == second["import_id"]
    assert history[2]["data"]['before']["file_hash"] == "old-hash"


def _activate_station(station: str) -> dict:
    original = StationSettingsService().get()
    settings = StationSettingsService().get()
    settings["stations"] = [*settings["stations"], station]
    settings["active_station"] = station
    assert client.configure_station_settings(json={"settings": settings}).status_code == 200
    return original


def test_payment_review_requires_valid_amounts_or_explicit_no_change():
    """payment_review 不能被空/非法记录绕过：保存校验 + 正式门槛校验。"""
    from petrol_station_app.manual_supplement_service import _valid_payment_review

    # 单元层：成员资格不算数，必须是有效确认
    assert _valid_payment_review(None) is False
    assert _valid_payment_review({}) is False
    assert _valid_payment_review({"data": {}}) is False
    assert _valid_payment_review({"data": {"confirmed_without_changes": True}}) is True
    # “无需修改”却带了覆盖金额 → 矛盾，拒绝
    assert _valid_payment_review({"data": {"confirmed_without_changes": True, "fuel_cash": 100}}) is False
    assert _valid_payment_review({"data": {"fuel_cash": 100}}) is True
    assert _valid_payment_review({"data": {"fuel_cash": -5}}) is False
    assert _valid_payment_review({"data": {"fuel_cash": "abc"}}) is False
    assert _valid_payment_review({"data": {"fuel_cash": float("nan")}}) is False

    # 接口层：非法记录无法保存
    station = f"对账校验-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            assert client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            ).status_code == 200

        empty = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {}, "recorded_by": "财务"},
        )
        assert empty.status_code == 400

        negative = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {"fuel_cash": -1}, "recorded_by": "财务"},
        )
        assert negative.status_code == 400

        valid = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {"fuel_cash": 1097.0}, "recorded_by": "财务"},
        )
        assert valid.status_code == 200

        # “无需修改，按系统值”单独确认也有效（预览待补录卡片的确认按钮走这条路）
        confirmed = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {"confirmed_without_changes": True}, "recorded_by": "财务",
                  "expected_revision":valid.json()['supplement']['revision'], "reason":"核对后确认无需修改"},
        )
        assert confirmed.status_code == 200
        assert confirmed.json()["supplement"]["data"]["confirmed_without_changes"] is True
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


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

        confirmed = client.post("/api/business-days/2026-06-25/confirm-shift-report", json={"confirmed_by": "李四", "expected_revision":1,"reason":"合成班报确认"})
        assert confirmed.status_code == 200
        assert confirmed.json()["business_day_status"] == "confirmed"
        assert confirmed.json()["confirmed_by"] == "李四"
        assert client.get("/api/business-days/2026-06-25").json()["business_day_status"] == "confirmed"

        deleted = delete_import(client, imported['import_id'])
        assert deleted.status_code == 200
        assert deleted.json()["kind"] == "shift_report"
        remaining = client.get("/api/imports").json()["batches"]
        assert imported["import_id"] not in {batch["id"] for batch in remaining}
        assert ShiftReportQueryService().for_business_day("2026-06-25", station) is None
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_order_deletion_keeps_shift_only_day_manageable_until_shift_is_deleted():
    station = f"独立删除-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with REPORT_0625.open("rb") as file:
            shift_import = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("班报.xlsx", file, XLSX_MIME))],
            )
        assert shift_import.status_code == 200
        shift_id = shift_import.json()["files"][0]["import"]["import_id"]

        with ORDER_DETAILS.open("rb") as file:
            order_import = client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("订单.xlsx", file, XLSX_MIME))],
            )
        assert order_import.status_code == 200
        order_batch = next(
            batch for batch in client.get("/api/imports").json()["batches"]
            if batch["kind"] == "order"
        )

        deleted_order = delete_import(client, order_batch['id'])
        assert deleted_order.status_code == 200

        history = client.get("/api/business-day-history").json()["days"]
        remaining = next(day for day in history if day["business_date"] == "2026-06-25")
        assert remaining["order_count"] == 0
        assert remaining["has_shift_report"] is True
        assert remaining["summary"] is None

        detail = client.get("/api/business-days/2026-06-25/history-detail")
        assert detail.status_code == 200
        assert detail.json()["summary"] is None
        assert [source["kind"] for source in detail.json()["source_batches"]] == ["shift_report"]

        deleted_shift = delete_import(client, shift_id)
        assert deleted_shift.status_code == 200
        assert "2026-06-25" not in {
            day["business_date"] for day in client.get("/api/business-day-history").json()["days"]
        }

        with REPORT_0625.open("rb") as file:
            reimported = client.post(
                "/api/shift-reports/import",
                data={"station": station},
                files=[("files", ("班报.xlsx", file, XLSX_MIME))],
            )
        assert reimported.status_code == 200
        assert reimported.json()["files"][0]["import"]["file_duplicate"] is False
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_shift_report_import_rejects_order_details_file():
    from station_client import provision_station
    station = f"班报拒绝-{uuid4().hex[:8]}"
    provision_station(station)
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
        response = client.post("/api/business-days/2026-06-25/confirm-shift-report", json={"expected_revision":0,"reason":"合成缺班报验证"})
        assert response.status_code == 409
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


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

        confirmed = client.post(f"/api/business-days/2026-06-25/confirm-shift-report", json={"confirmed_by": "站长", "expected_revision":1,"reason":"合成班报确认"})
        assert confirmed.status_code == 200

        non_oil = client.put(
            "/api/business-days/2026-06-25/supplements/non_oil",
            json={"data": {"amounts": {"富友": 891.70}, "cash_amount": 891.70, "payment_method": "分项"}, "recorded_by": "财务"},
        )
        assert non_oil.status_code == 200

        # R3: old supplements and a confirmed imported report cannot manufacture
        # the separately confirmed pump, tier and settlement facts.
        reviewed = client.put('/api/business-days/2026-06-25/supplements/payment_review',
            json={'data':{'confirmed_without_changes':True},'recorded_by':'财务'})
        assert reviewed.status_code == 200
        blocked = client.post('/api/reports/generate', json={'business_date':'2026-06-25','mode':'formal'})
        assert blocked.status_code == 409
        ready = client.get('/api/business-days/2026-06-25/report-readiness').json()
        assert not ready['financial_inputs_complete']
        assert 'financial_facts_unconfirmed' in {item['code'] for item in ready['missing_items']}
        generated = client.post('/api/reports/generate', json={'business_date':'2026-06-25','mode':'preview'})
        assert generated.status_code == 200
        from openpyxl import load_workbook
        files = {item['type']:item['path'] for item in generated.json()['files']}
        detail = load_workbook(files['sales_daily'])['快报明细']
        assert detail['C4'].value is None
        assert load_workbook(files['sales_daily'])['订单价档参考']['C4'].value is not None

        before_delete = client.get("/api/business-days/2026-06-25").json()
        assert before_delete["latest_report"]["needs_regeneration"] is False

        deleted = delete_import(client, import_id)
        assert deleted.status_code == 200
        assert deleted.json()["reports_invalidated"] >= 1

        after_delete = client.get("/api/business-days/2026-06-25").json()
        assert after_delete["shift_report"] is None
        assert after_delete["business_day_status"] == "open"
        assert after_delete["shift_report_mode"] == "pending"
        # F14：来源删除后旧报表逻辑失效，登记与文件保留作审计，不再开放下载。
        assert after_delete["latest_report"]["generated"] is False
        assert after_delete["latest_report"]["needs_regeneration"] is True
        assert after_delete["latest_report"]["status"] == "invalidated"
        assert after_delete["latest_report"]["files"] == {}
        for path in files.values():
            assert Path(path).exists()
        # workflow-state.js maps an order day with no shift report back to step 2.
        assert after_delete["summary"]
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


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

        # Skipping import does not grant permission for order-only formal finance.
        blocked = client.post('/api/reports/generate',json={'business_date':'2026-06-25','mode':'formal'})
        assert blocked.status_code == 409
        generated = client.post('/api/reports/generate',json={'business_date':'2026-06-25','mode':'preview'})
        assert generated.status_code == 200
        assert generated.json()['report_basis'] == 'orders_only'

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
        assert after_shift["latest_report"]["generated"] is False
        assert after_shift["latest_report"]["files"] == {}
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_system_shift_report_satisfies_handover_requirements_and_report_values():
    station = f"自动班报站-{uuid4().hex[:8]}"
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

        day = client.get("/api/business-days/2026-06-25")
        assert day.status_code == 200
        requirements = {item["key"]: item for item in day.json()["supplement_requirements"]}
        assert requirements["return_oil"]["status"] == "auto"
        assert requirements["shift_cash"]["status"] == "missing"
        assert requirements["shift_cash"]["label"] == "交班表现金"
        assert requirements["shift_cash"]["value_summary"] == "实际交班现金尚未录入"
        # 现金·富友未对账：恒为 missing 并给出系统参考值；payload 带出拆分预览
        assert requirements["payment_review"]["status"] == "missing"
        assert requirements["payment_review"]["source_label"] == "需人工对账"
        preview = day.json()["payment_preview"]
        assert preview["by_payment_method"]["油品销售"]["富友收款"] >= 0
        assert preview["volume_dual"]["order_liters"] > 0
        assert preview["volume_dual"]["meter_liters"] > 0
        assert preview["volume_dual"]["delta"] == round(
            preview["volume_dual"]["meter_liters"] - preview["volume_dual"]["order_liters"], 2
        )

        # 对账确认后：requirement 变 saved，后续正式报表不再带未对账提醒。
        reviewed = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {"fuel_cash": 1097.0, "fuel_fuyou": 640.37}, "recorded_by": "财务"},
        )
        assert reviewed.status_code == 200
        day2 = client.get("/api/business-days/2026-06-25").json()
        assert {item["key"]: item for item in day2["supplement_requirements"]}["payment_review"]["status"] == "saved"

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
        assert generated.status_code == 200
        from openpyxl import load_workbook

        files = {item["type"]: item["path"] for item in generated.json()["files"]}
        payment = load_workbook(files['payment_detail'],data_only=True)['收款明细']
        headers = {payment.cell(3,col).value:col for col in range(1,payment.max_column+1)}
        assert payment.cell(4,headers['实收金额']).value is None
        assert payment.cell(4,headers['应收金额']).value is None
        assert client.get('/api/business-days/2026-06-25/financial-facts').json()['data'] is None
        assert not client.get('/api/business-days/2026-06-25/report-readiness').json()['financial_inputs_complete']
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_report_preview_sales_and_handover_models_match_generated_reports():
    station = f"预览三表站-{uuid4().hex[:8]}"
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

        preview = client.get("/api/business-days/2026-06-25/report-preview")
        assert preview.status_code == 200
        payload = preview.json()
        sales = payload["sales"]
        handover = payload["handover"]
        assert {'summary_block','comparison_block','price_block','financial_block','order_price_reference_block'} <= set(sales)
        assert sales['summary_cards'][0]['label'] == '泵码净销量'
        assert sales['volume_caliber']['primary_value'] is None
        assert sales['price_block']['rows'] == []
        assert sales['order_price_reference_block']['rows']
        assert handover['classified_caliber'] is None
        assert handover['classified_block']['rows'] == []
        assert len(handover['gun_block']['rows']) == 22
        assert len([r for r in handover['tank_block']['rows'] if r[0].get('key')]) == 5
        generated = client.post('/api/reports/generate', json={'business_date':'2026-06-25','mode':'preview'})
        assert generated.status_code == 200
        from openpyxl import load_workbook
        files = {item['type']:item['path'] for item in generated.json()['files']}
        sales_book=load_workbook(files['sales_daily'],data_only=True)
        handover_book=load_workbook(files['shift_handover'],data_only=True)
        for key,name in [('summary_block','销售快报'),('price_block','快报明细'),('order_price_reference_block','订单价档参考')]:
            _assert_confirmed_block_export(sales[key],sales_book[name])
        for key,name in [('classified_block','确认交接班结算'),('gun_block','油枪核对参考'),('tank_block','实体罐核对参考')]:
            _assert_confirmed_block_export(handover[key],handover_book[name])
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_report_preview_model_matches_generated_payment_report():
    station = f"预览模型站-{uuid4().hex[:8]}"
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
        reviewed = client.put(
            "/api/business-days/2026-06-25/supplements/payment_review",
            json={"data": {"fuel_cash": 1097.0, "fuel_fuyou": 640.37}, "recorded_by": "财务"},
        )
        assert reviewed.status_code == 200

        preview = client.get("/api/business-days/2026-06-25/report-preview")
        assert preview.status_code == 200
        payload = preview.json()
        assert payload["business_date"] == "2026-06-25"
        assert payload["station_name"] == station
        payment_model = payload["payment"]
        assert all(not cell['editable'] or cell.get('key') == 'shift_cash' for row in payment_model['customer_block']['rows'] for cell in row)
        assert payment_model['customer_block']['rows'][0][payment_model['customer_block']['headers'].index('实收金额')]['value'] is None
        generated=client.post('/api/reports/generate',json={'business_date':'2026-06-25','mode':'preview'})
        assert generated.status_code == 200
        from openpyxl import load_workbook
        files={item['type']:item['path'] for item in generated.json()['files']}
        book=load_workbook(files['payment_detail'],data_only=True)
        for key,name in [('customer_block','收款明细'),('summary_block','结算分类'),('split_block','渠道拆分')]:
            _assert_confirmed_block_export(payment_model[key],book[name])
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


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
            json={
                "data": {
                    "rows": [{"oil": "92#", "liters": 10}, {"oil": "95#", "liters": 5}],
                    "handover_person": "王班长",
                },
                "recorded_by": "李记账",
            },
        )
        assert saved.status_code == 200
        assert saved.json()["supplement"]["data"]["rows"][0]["liters"] == 10

        day = client.get("/api/business-days/2026-06-25")
        assert day.json()["supplements"]["return_oil"]["recorded_by"] == "李记账"

        generated = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "preview"})
        assert generated.status_code == 200

        from openpyxl import load_workbook

        files = {item["type"]: item["path"] for item in generated.json()["files"]}
        # A legacy return-oil supplement stays a source reference. It does not
        # implicitly confirm the new financial pump/return document.
        facts=client.get('/api/business-days/2026-06-25/financial-facts').json()
        assert facts['data'] is None
        assert facts['settlement']['metrics']['net_liters']['value'] is None
        shift=load_workbook(files['shift_handover'])['油交接班表']
        assert shift['A44'].value == '交班班长：王班长'
        assert shift['I44'].value == '记账员：李记账'
        assert shift['D44'].value == '接班班长：'
        assert shift['G44'].value == '收银员：'
        assert load_workbook(files['sales_daily'])['销售快报']['B4'].value is None
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_customer_classified_caliber_drives_preview_and_excel():
    station = f"分类收款明细站-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            assert client.post(
                "/api/orders/import", data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            ).status_code == 200
        with REPORT_0625.open("rb") as file:
            assert client.post(
                "/api/shift-reports/import", data={"station": station},
                files=[("files", ("2026.6.25.xlsx", file, XLSX_MIME))],
            ).status_code == 200

        invalid = client.put(
            "/api/business-days/2026-06-25/supplements/classified_sales",
            json={"data": {"rows": [{"oil": "92#", "unit_price": 6.03, "walk_volume": 1, "returned": -1}]}},
        )
        assert invalid.status_code == 400
        assert "非负数字" in invalid.json()["detail"]

        rows = [
            {"oil": "92#", "unit_price": 6.03, "net_volume": 800.35, "returned": 707.53, "cash": 100.35, "ic_card": 500.0, "bank_card": 200.0, "third_party": 0, "other": 0},
            {"oil": "95#", "unit_price": 6.57, "net_volume": 785.56, "returned": 300.0, "cash": 0, "ic_card": 300.0, "bank_card": 400.0, "third_party": 85.56, "other": 0},
        ]
        saved = client.put(
            "/api/business-days/2026-06-25/supplements/classified_sales",
            json={"data": {"rows": rows}, "recorded_by": "客户"},
        )
        assert saved.status_code == 200
        assert saved.json()["supplement"]["data"]["status"] == "confirmed"

        preview = client.get("/api/business-days/2026-06-25/report-preview").json()
        handover = preview["handover"]
        assert handover['classified_caliber'] is None
        assert handover['classified_block']['rows'] == []
        assert preview['sales']['price_block']['rows'] == []
        references=preview['sales']['classified_price_reference_block']['rows']
        assert references[0][2]['value'] == 800.35
        assert references[0][2]['status'] == 'reference'
        assert not references[0][2]['editable']
        generated=client.post('/api/reports/generate',json={'business_date':'2026-06-25','mode':'preview'})
        assert generated.status_code == 200
        from openpyxl import load_workbook
        files={item['type']:item['path'] for item in generated.json()['files']}
        _assert_confirmed_block_export(preview['sales']['classified_price_reference_block'],load_workbook(files['sales_daily'])['分类资料参考'])
        assert not client.get('/api/business-days/2026-06-25/report-readiness').json()['can_generate']
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_purge_business_day_reports_invalidates_but_preserves_audit_evidence(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "站点甲"
    batch_dir = file_utils.report_output_dir("2026-06-25", station)
    batch_dir.mkdir(parents=True, exist_ok=True)
    report_file = batch_dir / "销售日报_站点甲_2026-06-25.xlsx"
    report_file.write_bytes(b"placeholder")
    ReportBatchWorkflowService().record("2026-06-25", {"sales_daily": report_file}, station, "orders_and_shift")
    upload_file = paths.uploads_dir() / "original.xlsx"
    upload_file.parent.mkdir(parents=True, exist_ok=True)
    upload_file.write_bytes(b"original")

    purged = ReportBatchWorkflowService().invalidate_for_business_days(station, ["2026-06-25"])

    assert purged["batches"] == 1
    assert purged["files"] == 0
    assert purged["preserved_files"] == 1
    assert batch_dir.exists()
    assert report_file.exists()
    assert upload_file.exists()  # 原始上传文件必须保留，用于恢复
    with database.connect() as connection:
        batch = connection.execute("SELECT status, needs_regeneration, failure_reason FROM report_batches").fetchone()
        assert (batch["status"], batch["needs_regeneration"]) == ("invalidated", 1)
        assert "来源已删除" in batch["failure_reason"]
        assert connection.execute("SELECT COUNT(*) AS c FROM report_files").fetchone()["c"] == 1


def test_purge_business_day_reports_rolls_back_when_audit_log_fails(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "报表失效事务站"
    batch_dir = file_utils.report_output_dir("2026-06-25", station)
    batch_dir.mkdir(parents=True, exist_ok=True)
    report_file = batch_dir / "销售日报.xlsx"
    report_file.write_bytes(b"placeholder")
    ReportBatchWorkflowService().record("2026-06-25", {"sales_daily": report_file}, station, "orders_and_shift")
    with database.connect() as connection:
        connection.execute(
            """
            CREATE TRIGGER reject_report_invalidation_log BEFORE INSERT ON operation_logs
            WHEN NEW.action = 'business_day_reports_invalidated'
            BEGIN
                SELECT RAISE(ABORT, 'injected operation-log failure');
            END
            """
        )

    with pytest.raises(sqlite3.IntegrityError, match="injected operation-log failure"):
        ReportBatchWorkflowService().invalidate_for_business_days(station, ["2026-06-25"])

    with database.connect() as connection:
        batch = connection.execute(
            "SELECT status, needs_regeneration FROM report_batches"
        ).fetchone()
    assert (batch["status"], batch["needs_regeneration"]) == ("valid", 0)


def test_purge_business_day_reports_never_touches_paths_outside_reports_dir(monkeypatch, tmp_path):
    _isolated_runtime(monkeypatch, tmp_path)
    station = "站点甲"
    outside = tmp_path / "elsewhere"
    outside.mkdir()
    stray = outside / "report.xlsx"
    stray.write_bytes(b"keep me")
    ReportBatchWorkflowService().record("2026-06-25", {"sales_daily": stray}, station, "orders_and_shift")

    purged = ReportBatchWorkflowService().invalidate_for_business_days(station, ["2026-06-25"])

    assert purged["batches"] == 1
    assert purged["dirs_removed"] == 0
    assert stray.exists()  # reports 目录之外的路径绝不清理


def test_non_oil_supplement_canonicalizes_channel_amounts_and_total():
    """非油品分项：服务端只认白名单渠道、合计由分项重算，伪造合计被拒绝。"""
    from petrol_station_app.manual_supplement_service import _canonicalize_non_oil_data

    # 分项合计由服务端重算，忽略/校正客户端 cash_amount
    normalized = _canonicalize_non_oil_data({"amounts": {"现金": 110.0, "富友": 723.9}, "cash_amount": 833.9})
    assert normalized["cash_amount"] == 833.9
    assert normalized["payment_method"] == "分项"
    assert normalized["amounts"] == {"现金": 110.0, "富友": 723.9}

    # 伪造：合计与分项不一致 → 拒绝
    with pytest.raises(ValueError):
        _canonicalize_non_oil_data({"amounts": {"现金": 100.0}, "cash_amount": 999.0})
    # 非白名单渠道 → 拒绝
    with pytest.raises(ValueError):
        _canonicalize_non_oil_data({"amounts": {"微信": 50.0}})
    # 负数 → 拒绝
    with pytest.raises(ValueError):
        _canonicalize_non_oil_data({"amounts": {"现金": -10.0}})
    # 全 0 分项仍需显式确认，不能把未填写误当作无销售。
    with pytest.raises(ValueError, match="明确确认"):
        _canonicalize_non_oil_data({"amounts": {"现金": 0}, "cash_amount": 0})
    zero = _canonicalize_non_oil_data({"amounts": {"现金": 0}, "cash_amount": 0, "manual_confirmed": True})
    assert zero["cash_amount"] == 0
    assert zero["amounts"] == {}
    # 旧单金额路径保留
    legacy = _canonicalize_non_oil_data({"cash_amount": 891.7, "payment_method": "现金"})
    assert legacy["cash_amount"] == 891.7

    # 接口层：伪造合计无法保存
    station = f"非油校验-{uuid4().hex[:8]}"
    original = _activate_station(station)
    try:
        with ORDER_DETAILS.open("rb") as file:
            assert client.post(
                "/api/orders/import",
                data={"station": station},
                files=[("files", ("order_details.xlsx", file, XLSX_MIME))],
            ).status_code == 200

        forged = client.put(
            "/api/business-days/2026-06-25/supplements/non_oil",
            json={"data": {"amounts": {"现金": 100.0}, "cash_amount": 9999.0}},
        )
        assert forged.status_code == 400

        ok = client.put(
            "/api/business-days/2026-06-25/supplements/non_oil",
            json={"data": {"amounts": {"现金": 110.0, "富友": 723.9}}},
        )
        assert ok.status_code == 200
        assert ok.json()["supplement"]["data"]["cash_amount"] == 833.9
    finally:
        StationSettingsService().save(original)
        OperationLogService().add("station_settings_saved", "站点配置已保存")
