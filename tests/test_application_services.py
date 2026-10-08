"""Direct tests for task-5 application-service boundaries (no TestClient)."""

from __future__ import annotations

from station_client import provision_station

from hashlib import sha256
from datetime import date
from io import BytesIO
from pathlib import Path
from uuid import uuid4

import pandas as pd
import pytest

from petrol_station_app import analytics_cache, database, paths
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.business_day_application_service import (
    BusinessDayApplicationService,
    BusinessDayNotFoundError,
)
from petrol_station_app.customer_application_service import CustomerApplicationService
from petrol_station_app.manual_supplement_service import (
    ManualSupplementService,
    SupplementValidationError,
)
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_application_service import (
    ImportApplicationError,
    OrderImportApplicationService,
    StagedUpload,
)
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_application_service import (
    ReportApplicationError,
    ReportApplicationService,
)
from petrol_station_app.revision_service import RevisionConflictError, RevisionService
from petrol_station_app.shift_report_import_service import ShiftReportImportService
from petrol_station_app.shift_report_parser import load_shift_report
from petrol_station_app.smart_import_workflow_service import (
    SmartImportUpload,
    SmartImportWorkflowError,
    SmartImportWorkflowService,
)


@pytest.fixture(autouse=True)
def isolated_runtime(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(paths, "runtime_dir", lambda: tmp_path / "runtime")
    # All dated fixtures fit June 25–July 24, including both ends of the real
    # rolling window. Keep the policy itself active at each write boundary.
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 7, 24))),
    )
    analytics_cache.clear_cache()
    database.ensure_runtime_dirs()


def _workbook(day: str, customer_id: str = "客户A") -> OrderWorkbook:
    fuel = pd.DataFrame(
        [
            {
                "订单号": f"F-{day}-{customer_id}",
                "支付时间": f"{day} 10:00:00",
                "支付方式": "微信",
                "应付金额": 100,
                "实付金额": 100,
                "订单状态": "已支付",
                "油号": "92#",
                "油量(升)": 10,
                "客户子编号": customer_id,
                "手机号": "13800000001" if customer_id == "客户A" else "13800000002",
            }
        ]
    )
    return OrderWorkbook(
        path=f"{day}.xlsx",
        fuel=fuel,
        recharge=pd.DataFrame(),
        store=pd.DataFrame(),
        sheet_names=[],
    )


def _record_order(station: str, day: str, customer_id: str = "客户A") -> None:
    OrderImportWorkflowService().record(
        f"{day}.xlsx",
        f"hash-{station}-{day}-{uuid4().hex}",
        paths.uploads_dir() / f"{day}.xlsx",
        {day: _workbook(day, customer_id)},
        station,
        replacement_reason="追加同业务日的客户交易夹具",
        expected_revisions={day: RevisionService().object_revision(station, day, "orders")},
    )


def _order_upload(
    path: Path, day: str, *, invalid_row: bool = False, paid_amount: int = 10
) -> SmartImportUpload:
    rows = [
        {
            "订单号": "F-valid",
            "支付时间": f"{day} 10:00:00",
            "支付方式": "微信",
            "应付金额": 10,
            "实付金额": paid_amount,
            "订单状态": "已支付",
            "枪号": 1,
            "油号": "92#",
            "油量(升)": 2,
        }
    ]
    if invalid_row:
        rows.append({**rows[0], "订单号": "F-invalid", "油量(升)": "wrong"})
    buffer = BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        pd.DataFrame(rows).to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(
            columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]
        ).to_excel(writer, sheet_name="加油卡充值", index=False)
    content = buffer.getvalue()
    path.write_bytes(content)
    return SmartImportUpload(path.name, path, sha256(content).hexdigest(), len(content))


def test_business_day_service_assembles_order_backed_and_history_only_views():
    station = f"业务日服务-{uuid4().hex}"
    provision_station(station)
    _record_order(station, "2026-07-01")
    service = BusinessDayApplicationService()
    payload = service.detail(station, "2026-07-01", include_analytics=False)
    assert payload["summary"]["total_fuel_orders"] == 1
    assert payload["analytics"] is None
    assert payload["payment_preview"]["by_payment_method"]
    with pytest.raises(BusinessDayNotFoundError):
        service.detail(station, "2026-07-02")


def test_business_day_service_returns_history_detail_when_only_a_shift_report_remains():
    station = f"班报历史服务-{uuid4().hex}"
    provision_station(station)
    report_path = Path(__file__).parent / "fixtures" / "shift_report_2026-06-25.xlsx"
    ShiftReportImportService().record(
        "班报.xlsx",
        "shift-only",
        report_path,
        load_shift_report(report_path),
        None,
        station,
    )
    payload = BusinessDayApplicationService().history_detail(station, "2026-06-25")
    assert payload["summary"] is None
    assert payload["shift_report"]["shift_date"] == "2026-06-25"


def test_manual_supplement_service_normalizes_rejects_nonfinite_and_propagates_cas():
    station = f"补录服务-{uuid4().hex}"
    provision_station(station)
    service = ManualSupplementService()
    saved = service.save(
        station,
        "2026-07-01",
        "non_oil",
        {"amounts": {"现金": 10, "富友": 2}, "cash_amount": 12},
        expected_revision=0,
        reason="首次保存补录夹具",
    )
    assert saved["supplement"]["data"]["cash_amount"] == 12
    with pytest.raises(SupplementValidationError, match="非有限"):
        service.save(
            station, "2026-07-01", "recharge_adjustment", {"amount": float("nan")}
        )
    with pytest.raises(SupplementValidationError, match="不支持"):
        service.save(station, "2026-07-01", "unknown", {})
    with pytest.raises(RevisionConflictError):
        service.save(
            station, "2026-07-01", "non_oil", {"cash_amount": 1},
            expected_revision=0, reason="测试过期修订拒绝",
        )


def test_manual_supplement_service_generates_price_basis_signature_from_order_facts():
    station = f"快报依据服务-{uuid4().hex}"
    provision_station(station)
    _record_order(station, "2026-07-01")
    saved = ManualSupplementService().save(
        station,
        "2026-07-01",
        "price_detail",
        {
            "rows": [
                {
                    "oil": "92#",
                    "unit_price": 7.1,
                    "today_volume": 10,
                    "traffic_count": 2,
                }
            ]
        },
        expected_revision=0,
        reason="确认人工快报夹具",
    )
    assert saved["supplement"]["data"]["basis_signature"]


def test_smart_import_service_requires_row_confirmation_and_request_station_match(
    tmp_path,
):
    station = f"智能服务-{uuid4().hex}"
    provision_station(station)
    service = SmartImportWorkflowService()
    preview = service.preview(
        station,
        None,
        [_order_upload(tmp_path / "partial.xlsx", "2026-07-21", invalid_row=True)],
    )
    item = preview["files"][0]
    assert item["status"] == "needs_row_exclusion"
    request = {
        "preview_id": preview["preview_id"],
        "expected_revisions": preview["expected_revisions"],
        "shift_report_revisions": preview["shift_report_revisions"],
        "selections": [{"file_id": item["id"], "selected": True}],
    }
    with pytest.raises(SmartImportWorkflowError) as blocked:
        service.commit(request, None)
    assert blocked.value.status_code == 422
    with pytest.raises(SmartImportWorkflowError) as mismatch:
        service.commit(
            {
                **request,
                "selections": [
                    {
                        "file_id": item["id"],
                        "selected": True,
                        "confirm_exclude_invalid_rows": True,
                    }
                ],
            },
            "other-station",
        )
    assert mismatch.value.status_code == 409
    committed = service.commit(
        {
            **request,
            "selections": [
                {
                    "file_id": item["id"],
                    "selected": True,
                    "confirm_exclude_invalid_rows": True,
                }
            ],
        },
        station,
    )
    assert committed["imported_count"] == 1
    assert committed["files"][0]["imports"][0]["excluded_rows"] == 1


def test_order_import_application_service_keeps_per_file_results_and_conflict_semantics(
    tmp_path,
):
    station = f"普通导入服务-{uuid4().hex}"
    provision_station(station)
    upload_path = tmp_path / "orders.xlsx"
    smart_upload = _order_upload(upload_path, "2026-07-23")
    upload = StagedUpload(
        smart_upload.filename,
        smart_upload.path,
        smart_upload.file_hash,
        smart_upload.byte_count,
    )
    service = OrderImportApplicationService()
    first = service.import_orders(station, [upload])
    assert first["files"][0]["status"] == "imported"
    changed_path = tmp_path / "changed.xlsx"
    changed = _order_upload(changed_path, "2026-07-23", paid_amount=12)
    changed_upload = StagedUpload(
        changed.filename, changed.path, changed.file_hash, changed.byte_count
    )
    with pytest.raises(ImportApplicationError) as conflicted:
        service.import_orders(station, [changed_upload])
    assert conflicted.value.status_code == 409
    invalid_path = tmp_path / "invalid.xlsx"
    invalid_path.write_bytes(b"not an excel workbook")
    invalid = StagedUpload(
        "invalid.xlsx",
        invalid_path,
        sha256(invalid_path.read_bytes()).hexdigest(),
        invalid_path.stat().st_size,
    )
    with pytest.raises(ImportApplicationError) as rejected:
        service.import_orders(station, [invalid])
    assert rejected.value.status_code == 400


def test_order_import_service_discards_staged_files_when_request_is_rejected(tmp_path):
    staged_path = tmp_path / "rejected-before-import.xlsx"
    staged_path.write_bytes(b"temporary upload")
    upload = StagedUpload(
        staged_path.name,
        staged_path,
        sha256(staged_path.read_bytes()).hexdigest(),
        staged_path.stat().st_size,
    )

    with pytest.raises(ImportApplicationError) as rejected:
        OrderImportApplicationService().import_orders(
            "测试站",
            [upload],
            replace_conflicts=True,
            confirm_replacement_impact=False,
            replacement_reason="",
        )

    assert rejected.value.status_code == 422
    assert not staged_path.exists()


def test_smart_import_service_requires_date_acknowledgement_before_writing(tmp_path):
    station = f"智能日期服务-{uuid4().hex}"
    provision_station(station)
    order = _order_upload(tmp_path / "orders.xlsx", "2026-07-24")
    shift_path = tmp_path / "shift.xlsx"
    shift_path.write_bytes(
        (
            Path(__file__).parent / "fixtures" / "shift_report_2026-06-25.xlsx"
        ).read_bytes()
    )
    content = shift_path.read_bytes()
    shift = SmartImportUpload(
        shift_path.name, shift_path, sha256(content).hexdigest(), len(content)
    )
    service = SmartImportWorkflowService()
    preview = service.preview(station, None, [order, shift])
    request = {
        "preview_id": preview["preview_id"],
        "expected_revisions": preview["expected_revisions"],
        "shift_report_revisions": preview["shift_report_revisions"],
        "selections": [
            {"file_id": item["id"], "selected": True} for item in preview["files"]
        ],
    }
    with pytest.raises(SmartImportWorkflowError) as blocked:
        service.commit(request, station)
    assert blocked.value.status_code == 409
    accepted = service.commit({**request, "confirm_date_mismatch": True}, station)
    assert accepted["imported_count"] == 2


def test_customer_application_service_filters_paginates_and_builds_detail():
    station = f"客户服务-{uuid4().hex}"
    provision_station(station)
    _record_order(station, "2026-07-01", "客户A")
    _record_order(station, "2026-07-02", "客户A")
    _record_order(station, "2026-07-02", "客户B")
    service = CustomerApplicationService()
    listing = service.customers(
        station,
        cutoff="2026-07-02",
        segment=None,
        tag=None,
        action=None,
        followup_state=None,
        account_type="personal",
        search="客户",
        sort_by="amount",
        sort_order="desc",
        page=1,
        page_size=1,
    )
    assert listing["total"] == 2
    assert len(listing["items"]) == 1
    assert listing["items"][0]["amount_90d"] >= 100
    detail = service.detail(station, "客户A", "2026-07-02")
    assert detail["customer_id"] == "客户A"
    assert detail["consumption_series"]


def test_report_application_service_detects_a_source_change_during_render(monkeypatch):
    import petrol_station_app.report_application_service as reports

    station = f"报表服务-{uuid4().hex}"
    provision_station(station)
    _record_order(station, "2026-07-01")
    real_generate = reports.generate_reports
    rendered = []

    def mutate_source(workbook, shift_input, output_dir):
        generated = real_generate(workbook, shift_input, output_dir)
        rendered.append(output_dir)
        ManualSupplementService().save(
            station, "2026-07-01", "recharge_adjustment", {"amount": 1},
            expected_revision=0, reason="模拟渲染期间新增来源",
        )
        return generated

    monkeypatch.setattr(reports, "generate_reports", mutate_source)
    with pytest.raises(ReportApplicationError) as changed:
        ReportApplicationService().generate(station, "2026-07-01", "preview", {}, None)
    assert changed.value.status_code == 409
    assert rendered
    assert "生成期间来源数据已发生变化" in changed.value.detail
    assert not rendered[0].exists()
