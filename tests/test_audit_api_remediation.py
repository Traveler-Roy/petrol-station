"""Behavior regressions for API lifecycle remediation, using isolated data."""
from importlib import import_module
from pathlib import Path
from datetime import date

import pytest
from station_client import StationAwareTestClient as TestClient

from petrol_station_app import paths, report_service
from petrol_station_app import file_utils
from petrol_station_app.analytics_query_service import AnalyticsQueryService
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService, ManualSupplementWriteService
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.routers.context import active_station
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.financial_fact_service import FinancialFactService

api = import_module("petrol_station_app.app")
from petrol_station_app.business_day_application_service import BusinessDayApplicationService
FIXTURES = Path(__file__).parent / "fixtures"


def _save_station_settings(payload):
    normalized = StationSettingsService().save(payload)
    OperationLogService().add("station_settings_saved", "站点配置已保存")
    return normalized


@pytest.fixture
def client(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path))
    monkeypatch.setattr(AnalyticsQueryService, "warm_v2", lambda *_: None)
    # These synthetic June fixtures exercise writes inside a real 30-day
    # window. Historical/future write restrictions have separate regressions.
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None:
                        setattr(self, "today", today or (lambda: date(2026, 6, 30))))
    with TestClient(api.app) as value:
        yield value


def import_orders(client):
    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        response = client.post("/api/orders/import", files={"files": ("orders.xlsx", stream)})
    assert response.status_code == 200


def classified(**extra):
    return {"rows": [{"oil": "92#", "unit_price": 8.06, "returned": 1007.53,
                      "net_volume": 16116.56, "cash": 16000}], **extra}


def put_supplement(client, category, data, reason, business_date="2026-06-25"):
    revision = RevisionService().object_revision(active_station(), business_date, f"supplement:{category}")
    return client.put(f"/api/business-days/{business_date}/supplements/{category}",
                      json={"data": data, "reason": reason, "expected_revision": revision})


def confirm_financial_fixture(client):
    """Independent synthetic pump/price/receipt facts, never inferred orders."""
    channel = next(item["channel_id"] for item in FinancialFactService().channels(active_station())["channels"]
                   if item["label"] == "现金")
    facts = {"confirmed": True, "source": "隔离合成泵码、挂牌记录和收款凭证",
             "pumps": [{"oil": "92#", "gross_liters": "60", "returned_liters": "10"},
                       {"oil": "95#", "gross_liters": "60", "returned_liters": "5"},
                       {"oil": "0#", "gross_liters": "382", "returned_liters": "1"}],
             "price_tiers": [{"oil": "92#", "unit_price": "7.93", "net_liters": "50"},
                             {"oil": "95#", "unit_price": "8.38", "net_liters": "55"},
                             {"oil": "0#", "unit_price": "7.61", "net_liters": "381"}],
             "settlements": [{"channel_id": channel, "fuel_sales": "1100", "non_oil_sales": "0",
                              "recharge_principal": "0", "recharge_bonus": "0"}],
             "discount_amount": "0", "discount_source": "独立合成凭证明确无优惠"}
    response = client.put("/api/business-days/2026-06-25/financial-facts", json={
        "data": facts, "reason": "核对隔离泵码及财务凭证", "expected_revision": 0})
    assert response.status_code == 200, response.text


def test_classified_draft_and_explicit_imbalance_confirmation(client):
    url = "/api/business-days/2026-06-25/supplements/classified_sales"
    response = put_supplement(client, "classified_sales", classified(confirmed=False), "暂存隔离分类核对草稿")
    assert response.status_code == 200
    assert response.json()["supplement"]["data"]["status"] == "draft"
    rejected = put_supplement(client, "classified_sales", classified(confirmed=True), "申请确认分类核对")
    assert rejected.status_code == 400
    assert "差异原因" in rejected.json()["detail"]
    assert ManualSupplementQueryService().supplements_for_business_day("盈曦建北加油站", "2026-06-25")["classified_sales"]["data"]["status"] == "draft"
    accepted = put_supplement(client, "classified_sales", classified(confirmed=True, imbalance_note="跨班结算"), "补齐跨班结算差异原因后确认")
    assert accepted.status_code == 200
    assert accepted.json()["supplement"]["data"]["imbalance_note"] == "跨班结算"


@pytest.mark.parametrize("data", [{"cash_amount": 0}, {"amounts": {"现金": 0}}])
def test_non_oil_zero_needs_explicit_confirmation(client, data):
    url = "/api/business-days/2026-06-25/supplements/non_oil"
    assert put_supplement(client, "non_oil", data, "核对非油品零值").status_code == 400
    assert put_supplement(client, "non_oil", {**data, "manual_confirmed": True}, "明确确认本日无非油品销售").status_code == 200


@pytest.mark.parametrize("state,expected", [({"confirmed": False}, 5), ({"status": "draft"}, 5), ({}, 1007.53), ({"confirmed": True}, 1007.53)])
def test_classified_returns_resolved_before_guns(client, monkeypatch, state, expected):
    monkeypatch.setattr(report_service, "sales_history", lambda *_: {})
    supplements = {
        "classified_sales": {"data": classified(**state)},
        "return_oil": {"data": {"rows": [{"oil": "92#", "liters": 5}]}},
    }
    result = report_service.assemble_report_input(
        "2026-06-25", active_station(), "preview", None, None,
        {"guns": [{"gun_no": 1, "oil": "92#", "start_volume": 0, "end_volume": 17124.09},
                  {"gun_no": 2, "oil": "92#", "start_volume": 0, "end_volume": 0}]},
        supplements, [],
    )
    assert sum(float(row.get("returned_liters") or 0) for row in result["gun_rows"]) == expected
    assert result["return_oil_supplement"]["rows"][0]["liters"] == expected
    if expected == 5:
        assert result["classified_sales_supplement"] == {}


def test_formal_gate_uses_exact_date_not_capped_list(client, monkeypatch):
    import_orders(client)
    monkeypatch.setattr(BusinessDayQueryService, "days_with_orders", lambda *_: [])
    monkeypatch.setattr(BusinessDayQueryService, "state", lambda *_, **__: {"status": "confirmed", "shift_report_mode": "uploaded"})
    confirm_financial_fixture(client)
    response = client.post("/api/reports/generate", json={"business_date": "2026-06-25", "mode": "formal"})
    assert response.status_code == 200, response.text


def test_cumulative_history_reads_beyond_list_limit(client, monkeypatch):
    from datetime import date, timedelta
    from types import SimpleNamespace

    dates = [(date(2025, 1, 1) + timedelta(days=i)).isoformat() for i in range(130)]
    monkeypatch.setattr(BusinessDayQueryService, "days_with_orders", lambda *_: [])
    monkeypatch.setattr(BusinessDayQueryService, "analytics_days", lambda *_, **__: [{"business_date": day} for day in dates])
    monkeypatch.setattr(OrderRecordQueryService, "load_business_day_workbook", lambda *_: object())
    monkeypatch.setattr(report_service, "build_dashboard_summary", lambda *_: SimpleNamespace(oil_breakdown=[{"name": "92#", "volume": 1000}]))
    result = report_service.sales_history("2025-05-11", active_station())
    assert result["previous_by_oil"] == {"92#": 1000}
    assert result["previous_cumulative_tons_by_oil"]["92#"] == pytest.approx(130 * StationSettingsService().get()["density"]["92#"])


def test_report_lookup_beyond_history_cap(client):
    station = active_station()
    old = file_utils.report_output_dir("2025-01-01", station) / "old.xlsx"
    old.parent.mkdir(parents=True, exist_ok=True)
    old.write_bytes(b"registered")
    ReportBatchWorkflowService().record("2025-01-01", {"sales_daily": old}, station, "orders_and_shift")
    from datetime import date, timedelta
    for index in range(101):
        day = (date(2025, 1, 2) + timedelta(days=index)).isoformat()
        ReportBatchWorkflowService().record(day, {"sales_daily": old}, station, "orders_and_shift")
    assert all(row["business_date"] != "2025-01-01" for row in ReportBatchQueryService().history(station))
    result = BusinessDayApplicationService().latest_report(station, "2025-01-01")
    assert result["generated"] is True
    assert result["files"]["sales_daily"]["filename"] == "old.xlsx"


def test_station_manual_data_blocks_delete_but_empty_shell_does_not(client):
    original = StationSettingsService().get()
    target = "待删除测试站"
    _save_station_settings({**original, "stations": [*original["stations"], target]})
    ManualSupplementWriteService().save("2026-06-25", "non_oil", {"cash_amount": 10}, recorded_by="", reason="隔离站点非油收款", station_name=target, expected_revision=0)
    assert client.delete(f"/api/settings/stations/{target}").status_code == 409
    revision = RevisionService().object_revision(target, "2026-06-25", "supplement:non_oil")
    ManualSupplementWriteService().delete("2026-06-25", "non_oil", target, reason="撤销隔离站点收款后删除空站", expected_revision=revision)
    response = client.delete(f"/api/settings/stations/{target}")
    assert response.status_code == 200, response.text


def test_duplicate_import_preview_restores_persisted_date(client):
    import io
    import pandas as pd
    from hashlib import sha256
    from petrol_station_app.parser import load_order_workbook
    from petrol_station_app.business_days import split_order_workbook

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame([{"订单号": "saved-date", "支付时间": "2026-06-25 12:00:00", "支付方式": "现金",
                       "应付金额": 80, "实付金额": 80, "订单状态": "已支付", "枪号": 1,
                       "油号": "92#", "油量(升)": 10}]).to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]).to_excel(writer, sheet_name="加油卡充值", index=False)
    content = buffer.getvalue()
    source = paths.uploads_dir() / "override.xlsx"
    source.write_bytes(content)
    workbook = load_order_workbook(source)
    days = split_order_workbook(workbook, "08:00", business_date_override="2026-06-24")
    OrderImportWorkflowService().record(source.name, sha256(content).hexdigest(), source, days, active_station())
    response = client.post("/api/smart-import/preview", files={"files": (source.name, content)})
    assert response.status_code == 200, response.text
    duplicate = response.json()["files"][0]
    assert duplicate["kind"] == "duplicate"
    assert duplicate["business_dates"] == ["2026-06-24"]


def test_registered_download_scope_and_stale_conflict(client):
    import_orders(client)
    response = client.post("/api/reports/generate", json={"business_date": "2026-06-25"})
    assert response.status_code == 200, response.text
    url = response.json()["files"][0]["download_url"]
    assert client.get(url).status_code == 200
    original = StationSettingsService().get()
    other = "其他下载测试站"
    _save_station_settings({**original, "stations": [*original["stations"], other], "active_station": other})
    assert client.get(url).status_code == 404
    _save_station_settings(original)
    changed = put_supplement(client, "non_oil", {"cash_amount": 10}, "补入独立非油收款，报表须重新生成")
    assert changed.status_code == 200, changed.text
    stale = client.get(url)
    assert stale.status_code == 409
    assert "重新生成" in stale.json()["detail"]


def test_legacy_upload_report_entry_is_retired(client):
    """F02：旧 upload_id 出报入口退役，返回 410，不再登记报表。

    规则变化：该入口无法证明站点归属，会绕过站点/日期/正式条件门槛。
    """
    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        uploaded = client.post("/api/orders/validate", files={"file": ("legacy.xlsx", stream)})
    assert uploaded.status_code == 200
    generated = client.post("/api/reports/generate", json={"upload_id": uploaded.json()["upload_id"]})
    assert generated.status_code == 410, generated.text
    assert "停用" in generated.json()["detail"]


def test_price_detail_save_is_current_and_dependency_change_requires_review(client):
    import_orders(client)
    url = "/api/business-days/2026-06-25/supplements/price_detail"
    data = {"rows": [{"oil": "92#", "unit_price": 8.06, "today_volume": 10}], "basis_signature": "untrusted"}
    saved = put_supplement(client, "price_detail", data, "核对原始快报明细")
    assert saved.status_code == 200, saved.text
    signature = saved.json()["supplement"]["data"]["basis_signature"]
    assert len(signature) == 64 and signature != "untrusted"
    preview_url = "/api/business-days/2026-06-25/report-preview"
    preview = client.get(preview_url)
    assert preview.status_code == 200, preview.text
    assert preview.json()["sales"]["meta"]["price_detail_stale"] is False
    assert preview.json()["sales"]["meta"]["price_detail_basis_signature"] == signature
    changed = put_supplement(client, "classified_sales", classified(confirmed=True, imbalance_note="跨班结算", revision_reason="核对泵码"), "按泵码核对辅助分类")
    assert changed.status_code == 200, changed.text
    assert changed.json()["supplement"]["data"]["revision_reason"] == "核对泵码"
    assert client.get(preview_url).json()["sales"]["meta"]["price_detail_stale"] is True
    assert put_supplement(client, "price_detail", data, "依新增辅助分类重新核对快报").status_code == 200
    assert client.get(preview_url).json()["sales"]["meta"]["price_detail_stale"] is False


def test_unregistered_filename_cannot_download(client):
    rogue = paths.reports_dir() / "rogue" / "secret.xlsx"
    rogue.parent.mkdir(parents=True, exist_ok=True)
    rogue.write_bytes(b"not registered")
    assert client.get("/api/reports/file/rogue/secret.xlsx").status_code == 404
    assert client.get("/api/reports/download/nonexistent/secret.xlsx").status_code == 404
