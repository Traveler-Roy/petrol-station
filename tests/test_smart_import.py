from __future__ import annotations

from station_client import provision_station

from pathlib import Path
from uuid import uuid4
import io
from datetime import date, datetime, timedelta
import inspect
import re

import pytest

import pandas as pd

from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.business_day_query_service import BusinessDayQueryService
from petrol_station_app.order_record_query_service import OrderRecordQueryService
from petrol_station_app.revision_service import RevisionService
from petrol_station_app.analytics import build_dashboard_summary
from petrol_station_app.smart_import import _cleanup_executor, cleanup_previews, load_preview, previews_dir


FIXTURES = Path(__file__).parent / "fixtures"
client = TestClient(app)


def test_multisku_line_amounts_are_blocked_at_preview_and_cannot_be_forced():
    """4/6 reproduces the review's shape; this generated file is not its original."""
    station = f"多商品金额口径-{uuid4().hex}"
    provision_station(station)
    day = '2026-10-07'
    sheets = pd.read_excel(io.BytesIO(_order_bytes(day)), sheet_name=None)
    sheets['便利店'] = pd.DataFrame([
        {'订单号': 'SYN-MULTI-SKU', '支付时间': day+' 12:00:00', '支付方式': '现金',
         '商品名称': name, '数量': 1, '实付金额': amount}
        for name, amount in [('合成商品甲', 4), ('合成商品乙', 6)]
    ])
    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine='openpyxl') as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    preview = client.post('/api/smart-import/preview', data={'station': station},
                          files=[('files', ('line-amounts-4-6.xlsx', buffer.getvalue()))])
    assert preview.status_code == 200
    payload = preview.json()
    item = payload['files'][0]
    assert item['status'] == 'conflict'
    assert any('SYN-MULTI-SKU' in message and '实付金额' in message for message in item['messages'])
    assert payload['order_business_dates'] == []
    for replace in [False, True]:
        response = client.post('/api/smart-import/commit', json={
            'preview_id': payload['preview_id'],
            'selections': [{'file_id': item['id'], 'selected': True, 'order_business_date': day}],
            'replace_order_conflicts': replace, 'confirm_replacement_impact': True,
            'replacement_reason': '不应允许强制放行',
        })
        assert response.status_code == 422
        assert '源文件存在未解决的订单冲突' in response.json()['detail']
        assert BusinessDayQueryService().days_with_orders(station, 120) == []


@pytest.fixture(autouse=True)
def _import_workflow_fixture_clock(request):
    """These tests exercise import mechanics with recent synthetic file days.

    Locked historical first-import completeness has a separate explicit test.
    An independent patch context survives the fault-injection test's undo().
    """
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    days = [date.fromisoformat(day) for day in re.findall(r'2026-\d{2}-\d{2}', inspect.getsource(request.function))]
    today = max([date(2026, 7, 24)] + days)
    with pytest.MonkeyPatch.context() as frozen:
        frozen.setattr(BusinessDatePolicy, '__init__', lambda self, today_fn=None, **kwargs: setattr(self, 'today', today_fn or kwargs.get('today') or (lambda: today)))
        yield


def _order_bytes(day: str = "2026-07-24", include_store: bool = False, paid_amount: int = 10) -> bytes:
    fuel = pd.DataFrame([{"订单号": f"F-{day}", "支付时间": f"{day} 10:00:00", "支付方式": "微信", "应付金额": 10, "实付金额": paid_amount, "订单状态": "已支付", "枪号": 1, "油号": "92#", "油量(升)": 2}])
    recharge = pd.DataFrame([{"订单号": f"R-{day}", "支付时间": f"{day} 11:00:00", "支付方式": "现金", "应付金额": 5, "实付金额": 5}])
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        recharge.to_excel(writer, sheet_name="加油卡充值", index=False)
        pd.DataFrame([{"订单号": "flash", "支付时间": f"{day} 12:00:00", "实付金额": 1}]).to_excel(writer, sheet_name="闪付", index=False)
        if include_store:
            pd.DataFrame([{"订单号": "S", "支付时间": f"{day} 12:00:00", "支付方式": "现金", "商品名称": "水", "数量": 1, "实付金额": 2}]).to_excel(writer, sheet_name="便利店", index=False)
    return out.getvalue()


def _order_bytes_with_times(times: list[str]) -> bytes:
    fuel = pd.DataFrame([
        {
            "订单号": f"F-{index}", "支付时间": payment_time, "支付方式": "微信",
            "应付金额": 10, "实付金额": 10, "订单状态": "已支付",
            "枪号": 1, "油号": "92#", "油量(升)": 2,
        }
        for index, payment_time in enumerate(times, start=1)
    ])
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]).to_excel(
            writer, sheet_name="加油卡充值", index=False
        )
    return out.getvalue()


def _order_bytes_with_invalid_row(day: str) -> bytes:
    fuel = pd.DataFrame([
        {"订单号": "F-valid", "支付时间": f"{day} 10:00:00", "支付方式": "微信", "应付金额": 10, "实付金额": 10, "订单状态": "已支付", "枪号": 1, "油号": "92#", "油量(升)": 2},
        {"订单号": "F-invalid", "支付时间": f"{day} 11:00:00", "支付方式": "微信", "应付金额": 10, "实付金额": 10, "订单状态": "已支付", "枪号": 1, "油号": "92#", "油量(升)": "wrong"},
    ])
    out = io.BytesIO()
    with pd.ExcelWriter(out, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]).to_excel(
            writer, sheet_name="加油卡充值", index=False,
        )
    return out.getvalue()


def test_smart_import_preview_recognizes_order_without_store_and_keeps_data_uncommitted():
    station = f"智能导入预览-{uuid4().hex}"
    provision_station(station)
    with (FIXTURES / "order_details.xlsx").open("rb") as source:
        response = client.post(
            "/api/smart-import/preview",
            data={"station": station},
            files=[("files", ("订单.xlsx", source, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
        )

    assert response.status_code == 200
    payload = response.json()
    assert payload["files"][0]["kind"] == "order"
    assert payload["files"][0]["status"] == "ready"
    assert BusinessDayQueryService().days_with_orders(station, 120) == []


def test_smart_import_commits_order_without_store_and_ignores_flash_sheet():
    station = f"智能导入提交-{uuid4().hex}"
    provision_station(station)
    preview = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("客户订单.xlsx", _order_bytes(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    item = preview["files"][0]
    assert item["status"] == "ready"
    assert any("便利店" in warning for warning in item["messages"])
    assert any("闪付" in warning for warning in item["messages"])

    response = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"], "selected": True}]})
    assert response.status_code == 200
    assert response.json()["imported_count"] == 1
    day = OrderRecordQueryService().load_business_day_workbook(station, "2026-07-24")
    assert day is not None
    assert build_dashboard_summary(day).store_orders == 0


def test_smart_import_discloses_invalid_rows_and_requires_exclusion_confirmation():
    station = f"异常行确认-{uuid4().hex}"
    provision_station(station)
    preview = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("部分异常.xlsx", _order_bytes_with_invalid_row("2026-07-21"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    item = preview["files"][0]
    assert item["kind"] == "order"
    assert item["status"] == "needs_row_exclusion"
    assert item["requires_row_exclusion"] is True
    assert item["invalid_rows"][0]["sheet"] == "油品"
    assert item["invalid_rows"][0]["excel_row"] == 3
    selection = [{"file_id": item["id"], "selected": True}]

    blocked = client.post(
        "/api/smart-import/commit",
        json={"preview_id": preview["preview_id"], "selections": selection},
    )
    assert blocked.status_code == 422
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-21") is None

    committed = client.post(
        "/api/smart-import/commit",
        json={"preview_id": preview["preview_id"], "selections": [
            {**selection[0], "confirm_exclude_invalid_rows": True},
        ]},
    )
    assert committed.status_code == 200
    saved = OrderRecordQueryService().load_business_day_workbook(station, "2026-07-21")
    assert saved is not None
    assert saved.fuel["订单号"].tolist() == ["F-valid"]
    imported = committed.json()["files"][0]["imports"][0]
    assert imported["excluded_rows"] == 1
    exclusion = next(
        item for item in RevisionService().fact_history(station, "2026-07-21")
        if item["action"] == "rows_excluded"
    )
    assert exclusion["source_id"] == imported["import_batch_id"]
    assert exclusion["data"]["rows"][0]["excel_row"] == 3
    assert exclusion["reason"] == "用户确认排除已展示的异常订单行"


def test_smart_import_conflict_requires_second_reasoned_confirmation_and_retains_preview(monkeypatch):
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    from datetime import date
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 7, 23))))
    station = f"受控替换-{uuid4().hex}"
    provision_station(station)
    original = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("原订单.xlsx", _order_bytes("2026-07-23"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    assert client.post(
        "/api/smart-import/commit",
        json={"preview_id": original["preview_id"], "selections": [{"file_id": original["files"][0]["id"]}]},
    ).status_code == 200

    changed = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("更正订单.xlsx", _order_bytes("2026-07-23", paid_amount=12), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    selection = [{"file_id": changed["files"][0]["id"]}]
    first = client.post(
        "/api/smart-import/commit",
        json={"preview_id": changed["preview_id"], "selections": selection},
    )
    assert first.status_code == 409
    assert first.json()["detail"]["replacement_required"] is True
    assert first.json()["detail"]["files"][0]["status"] == "conflict"
    assert (previews_dir() / changed["preview_id"]).exists()
    selection[0]['expected_replacement_revision']=first.json()['detail']['files'][0]['impact']['expected_replacement_revision']

    missing_confirmation = client.post(
        "/api/smart-import/commit",
        json={"preview_id": changed["preview_id"], "selections": selection,
              "replace_order_conflicts": True, "replacement_reason": "已核对原流水"},
    )
    assert missing_confirmation.status_code == 422
    replaced = client.post(
        "/api/smart-import/commit",
        json={"preview_id": changed["preview_id"], "selections": selection,
              "replace_order_conflicts": True, "confirm_replacement_impact": True,
              "replacement_reason": "已核对原流水"},
    )
    assert replaced.status_code == 200
    assert replaced.json()["replacement_required"] is False
    assert replaced.json()["files"][0]["imports"][0]["replaced_orders"] == 1
    assert not (previews_dir() / changed["preview_id"] / "manifest.json").exists()
    summary = build_dashboard_summary(OrderRecordQueryService().load_business_day_workbook(station, "2026-07-23"))
    assert summary.paid_amount == 12
    assert summary.recharge_orders == 0
    assert any('缺少订单状态' in warning for warning in summary.warnings)
    assert any('缺少订单状态' in message for message in changed['files'][0]['messages'])


def test_smart_import_assigns_boundary_outlier_to_majority_day():
    station = f"多数业务日-{uuid4().hex}"
    provision_station(station)
    preview = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[(
            "files",
            (
                "7月28日订单.xlsx",
                _order_bytes_with_times([
                    "2026-07-28 07:59:43",
                    "2026-07-28 10:00:00",
                    "2026-07-28 20:00:00",
                ]),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        )],
    ).json()
    item = preview["files"][0]

    assert item["status"] == "ready"
    assert item["business_dates"] == ["2026-07-28"]
    assert item["business_date_counts"] == {"2026-07-27": 1, "2026-07-28": 2}
    assert any("1 条跨界时间记录" in message for message in item["messages"])

    response = client.post(
        "/api/smart-import/commit",
        json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]}]},
    )

    assert response.status_code == 200
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-27") is None
    workbook = OrderRecordQueryService().load_business_day_workbook(station, "2026-07-28")
    assert workbook is not None
    assert len(workbook.fuel) == 3


def test_smart_import_tie_requires_and_accepts_explicit_order_business_date():
    station = f"并列业务日-{uuid4().hex}"
    provision_station(station)
    content = _order_bytes_with_times(["2026-07-28 07:59:43", "2026-07-28 10:00:00"])
    preview = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("并列.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    item = preview["files"][0]

    assert item["status"] == "needs_business_date"
    assert item["business_dates"] == ["2026-07-27", "2026-07-28"]
    missing = client.post(
        "/api/smart-import/commit",
        json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]}]},
    )
    assert missing.status_code == 422

    accepted = client.post(
        "/api/smart-import/commit",
        json={
            "preview_id": preview["preview_id"],
            "selections": [{"file_id": item["id"], "order_business_date": "2026-07-28"}],
        },
    )
    assert accepted.status_code == 200
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-27") is None
    assert len(OrderRecordQueryService().load_business_day_workbook(station, "2026-07-28").fuel) == 2


def test_successful_commit_survives_locked_preview_cleanup(monkeypatch):
    import importlib

    app_module = importlib.import_module("petrol_station_app.smart_import_workflow_service")
    station = f"清理锁-{uuid4().hex}"
    provision_station(station)
    preview = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[(
            "files",
            (
                "订单.xlsx",
                _order_bytes("2026-07-30"),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ),
        )],
    ).json()
    item = preview["files"][0]

    from threading import Event
    from petrol_station_app import smart_import
    attempted = Event()
    real_remove = smart_import.shutil.rmtree
    root = previews_dir() / preview["preview_id"]

    def locked(path, *args, **kwargs):
        if path == root:
            attempted.set()
            raise PermissionError(32, "另一个程序正在使用此文件")
        return real_remove(path, *args, **kwargs)

    monkeypatch.setattr(smart_import.shutil, "rmtree", locked)

    def unavailable(*args, **kwargs):
        raise RuntimeError('后台任务无法启动')

    monkeypatch.setattr(app_module.AnalyticsQueryService, 'warm_v2', unavailable)

    response = client.post(
        "/api/smart-import/commit",
        json={
            "preview_id": preview["preview_id"],
            "selections": [{"file_id": item["id"], "selected": True}],
        },
    )

    assert attempted.wait(5)
    assert (root / "consumed.json").is_file()
    replay = client.post("/api/smart-import/commit", json={
        "preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]}],
    })
    assert replay.status_code == 200 and replay.json() == response.json()
    changed = client.post("/api/smart-import/commit", json={
        "preview_id": preview["preview_id"], "selections": [{"file_id": item["id"], "selected": False}],
    })
    assert changed.status_code == 409
    assert response.status_code == 200
    assert response.json()["imported_count"] == 1
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-30") is not None


def test_confirmation_can_retry_after_database_commit_failure(monkeypatch):
    from contextlib import contextmanager
    from petrol_station_app import smart_import_workflow_service as workflow

    station = f"提交回滚-{uuid4().hex}"
    provision_station(station)
    preview = client.post("/api/smart-import/preview", data={"station": station},
                          files={"files": ("订单.xlsx", _order_bytes("2026-07-30"))}).json()
    request = {"preview_id": preview["preview_id"], "selections": [{"file_id": preview["files"][0]["id"]}]}
    root = previews_dir() / preview["preview_id"]
    transaction = workflow.atomic_write_scope

    @contextmanager
    def fail_before_commit(**kwargs):
        with transaction(**kwargs) as connection:
            yield connection
            assert (root / "consumed.json").exists()
            raise OSError("模拟数据库提交失败")

    with monkeypatch.context() as patch:
        patch.setattr(workflow, "atomic_write_scope", fail_before_commit)
        assert client.post("/api/smart-import/commit", json=request).status_code == 409
    assert (root / "manifest.json").exists()
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-30") is None
    assert client.post("/api/smart-import/commit", json=request).json()["imported_count"] == 1


def test_smart_import_preview_skips_unknown_and_batch_duplicate_without_blocking_order():
    station = f"智能导入混批-{uuid4().hex}"
    provision_station(station)
    content = _order_bytes("2026-07-26")
    response = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[
            ("files", ("有效.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("重复.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("不是表.txt", b"hello", "text/plain")),
        ],
    )
    assert response.status_code == 200
    items = response.json()["files"]
    assert [item["status"] for item in items] == ["ready", "skipped", "skipped"]
    assert [item["kind"] for item in items] == ["order", "duplicate", "unknown"]


def test_smart_import_reference_requires_selected_existing_business_day(monkeypatch):
    from petrol_station_app.business_date_policy import BusinessDatePolicy
    from datetime import date
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(self, "today", today or (lambda: date(2026, 7, 22))))
    station = f"智能导入参考-{uuid4().hex}"
    provision_station(station)
    order = client.post(
        "/api/smart-import/preview", data={"station": station}, files=[("files", ("订单.xlsx", _order_bytes("2026-07-22"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]).json()
    item = order["files"][0]
    assert client.post("/api/smart-import/commit", json={"preview_id": order["preview_id"], "selections": [{"file_id": item["id"]}]}).status_code == 200
    with (FIXTURES / "sales_daily.xls").open("rb") as source:
        preview = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("销售日报.xls", source, "application/vnd.ms-excel"))]).json()
    reference = preview["files"][0]
    assert reference["kind"] == "reference"
    invalid = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": reference["id"]}]})
    assert invalid.status_code == 422
    valid = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": reference["id"], "reference_business_date": "2026-07-22"}]})
    assert valid.status_code == 200
    assert valid.json()["files"][0]["read_only"] is True


def test_smart_import_requires_explicit_acknowledgement_for_mismatched_order_and_shift_dates():
    station = f"智能导入错日-{uuid4().hex}"
    provision_station(station)
    with (FIXTURES / "shift_report_2026-06-25.xlsx").open("rb") as shift:
        preview_response = client.post(
            "/api/smart-import/preview", data={"station": station},
            files=[
                ("files", ("订单.xlsx", _order_bytes("2026-07-24"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("班报.xlsx", shift, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ],
        )
    assert preview_response.status_code == 200
    preview = preview_response.json()
    assert preview["requires_date_acknowledgement"] is True
    blocked = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]} for item in preview["files"]]})
    assert blocked.status_code == 409
    accepted = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "confirm_date_mismatch": True, "selections": [{"file_id": item["id"]} for item in preview["files"]]})
    assert accepted.status_code == 200
    assert accepted.json()["imported_count"] == 2


def test_shift_preview_requires_confirmation_when_report_differs_from_current_business_day():
    station = f"班报错日提示-{uuid4().hex}"
    provision_station(station)
    content = (FIXTURES / "shift_report_2026-06-25.xlsx").read_bytes()
    preview_response = client.post(
        "/api/smart-import/preview",
        data={"station": station, "expected_business_date": "2026-06-26"},
        files=[("files", ("班报.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )

    assert preview_response.status_code == 200
    preview = preview_response.json()
    item = preview["files"][0]
    assert preview["expected_business_date"] == "2026-06-26"
    assert item["business_dates"] == ["2026-06-25"]
    assert item["business_date_mismatch"] is True
    assert any("当前业务日为 2026-06-26" in message for message in item["messages"])

    blocked = client.post(
        "/api/smart-import/commit",
        json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]}]},
    )
    assert blocked.status_code == 409
    assert "2026-06-26" in str(blocked.json()["detail"])
    assert "2026-06-25" in str(blocked.json()["detail"])

    accepted = client.post(
        "/api/smart-import/commit",
        json={
            "preview_id": preview["preview_id"],
            "confirm_expected_date_mismatch": True,
            "selections": [{"file_id": item["id"]}],
        },
    )
    assert accepted.status_code == 200
    assert accepted.json()["business_dates"] == ["2026-06-25"]
    assert accepted.json()["waiting_for_order_dates"] == ["2026-06-25"]


def test_smart_import_partial_historical_overlap_skips_duplicate_and_imports_new_file():
    station = f"部分重叠-{uuid4().hex}"
    provision_station(station)
    old_content = _order_bytes("2026-08-01")
    new_content = _order_bytes("2026-08-02")
    first = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("已导入.xlsx", old_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    assert client.post(
        "/api/smart-import/commit",
        json={"preview_id": first["preview_id"], "selections": [{"file_id": first["files"][0]["id"]}]},
    ).status_code == 200

    mixed = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[
            ("files", ("重复.xlsx", old_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("新增.xlsx", new_content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
        ],
    ).json()
    duplicate, fresh = mixed["files"]
    assert duplicate["kind"] == "duplicate"
    assert duplicate["original_kind"] == "order"
    assert duplicate["business_dates"] == ["2026-08-01"]
    assert fresh["kind"] == "order"

    committed = client.post(
        "/api/smart-import/commit",
        json={
            "preview_id": mixed["preview_id"],
            "selections": [
                {"file_id": duplicate["id"], "selected": False},
                {"file_id": fresh["id"], "selected": True},
            ],
        },
    )
    assert committed.status_code == 200
    result = committed.json()
    assert result["imported_count"] == 1
    assert result["skipped_count"] == 1
    assert result["business_dates"] == ["2026-08-02"]
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-08-01") is not None
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-08-02") is not None


def test_smart_import_all_duplicates_returns_normal_skip_result():
    station = f"全部重复-{uuid4().hex}"
    provision_station(station)
    content = _order_bytes("2026-08-03")
    first = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("订单.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    assert client.post(
        "/api/smart-import/commit",
        json={"preview_id": first["preview_id"], "selections": [{"file_id": first["files"][0]["id"]}]},
    ).status_code == 200

    repeated = client.post(
        "/api/smart-import/preview", data={"station": station},
        files=[("files", ("订单.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    duplicate = repeated["files"][0]
    response = client.post(
        "/api/smart-import/commit",
        json={"preview_id": repeated["preview_id"], "selections": [{"file_id": duplicate["id"]}]},
    )
    assert response.status_code == 200
    assert response.json()["imported_count"] == 0
    assert response.json()["skipped_count"] == 1


def test_smart_import_duplicate_shift_preview_preserves_business_date_for_workflow_recovery():
    station = f"重复班报恢复-{uuid4().hex}"
    provision_station(station)
    content = (FIXTURES / "shift_report_2026-06-25.xlsx").read_bytes()
    first_preview = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("班报.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    ).json()
    first_item = first_preview["files"][0]
    first_commit = client.post(
        "/api/smart-import/commit",
        json={"preview_id": first_preview["preview_id"], "selections": [{"file_id": first_item["id"], "selected": True}]},
    )
    assert first_commit.status_code == 200

    repeated = client.post(
        "/api/smart-import/preview",
        data={"station": station},
        files=[("files", ("班报.xlsx", content, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))],
    )

    assert repeated.status_code == 200
    payload = repeated.json()
    assert payload["files"][0]["kind"] == "duplicate"
    assert payload["files"][0]["status"] == "skipped"
    assert payload["files"][0]["business_dates"] == ["2026-06-25"]
    assert payload["duplicate_shift_business_dates"] == ["2026-06-25"]


def test_smart_import_rejects_invalid_preview_id_and_cleans_only_expired_uuid_directory():
    station = f"智能导入清理-{uuid4().hex}"
    provision_station(station)
    preview = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("订单.xlsx", _order_bytes("2026-07-21"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]).json()
    with pytest.raises(ValueError):
        load_preview("../not-a-preview")
    manifest_path = previews_dir() / preview["preview_id"] / "manifest.json"
    manifest = __import__("json").loads(manifest_path.read_text(encoding="utf-8"))
    manifest["created_at"] = (datetime.now() - timedelta(hours=3)).isoformat()
    manifest_path.write_text(__import__("json").dumps(manifest), encoding="utf-8")
    cleanup_previews()
    _cleanup_executor.submit(lambda: None).result(timeout=5)
    assert not manifest_path.parent.exists()


def test_locked_expired_preview_does_not_block_other_cleanup(monkeypatch):
    import json
    import petrol_station_app.smart_import as smart_import

    station = f"锁定过期预览-{uuid4().hex}"
    provision_station(station)
    previews = [
        client.post(
            "/api/smart-import/preview",
            data={"station": station},
            files=[(
                "files",
                (
                    f"订单-{day}.xlsx",
                    _order_bytes(day),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                ),
            )],
        ).json()
        for day in ("2026-07-16", "2026-07-17")
    ]
    roots = [previews_dir() / preview["preview_id"] for preview in previews]
    for root in roots:
        manifest_path = root / "manifest.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["created_at"] = (datetime.now() - timedelta(hours=3)).isoformat()
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")

    real_rmtree = smart_import.shutil.rmtree

    def remove_unless_locked(path):
        if Path(path) == roots[0]:
            raise PermissionError(32, "另一个程序正在使用此文件")
        return real_rmtree(path)

    monkeypatch.setattr(smart_import.shutil, "rmtree", remove_unless_locked)

    cleanup_previews()
    _cleanup_executor.submit(lambda: None).result(timeout=5)

    assert roots[0].exists()
    assert not roots[1].exists()


def test_smart_import_commit_rejects_expired_preview_and_removes_its_directory():
    station = f"智能导入过期-{uuid4().hex}"
    provision_station(station)
    preview = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("订单.xlsx", _order_bytes("2026-07-20"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]).json()
    manifest_path = previews_dir() / preview["preview_id"] / "manifest.json"
    manifest = __import__("json").loads(manifest_path.read_text(encoding="utf-8"))
    manifest["created_at"] = (datetime.now() - timedelta(hours=3)).isoformat()
    manifest_path.write_text(__import__("json").dumps(manifest), encoding="utf-8")
    response = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": preview["files"][0]["id"]}]})
    assert response.status_code == 410
    assert "过期" in str(response.json()["detail"])
    _cleanup_executor.submit(lambda: None).result(timeout=5)
    assert not manifest_path.parent.exists()
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-20") is None


def test_smart_import_rolls_back_order_when_selected_reference_has_no_date():
    station = f"智能导入部分成功-{uuid4().hex}"
    provision_station(station)
    with (FIXTURES / "sales_daily.xls").open("rb") as source:
        preview = client.post(
            "/api/smart-import/preview", data={"station": station},
            files=[
                ("files", ("订单.xlsx", _order_bytes("2026-07-19"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
                ("files", ("销售日报.xls", source, "application/vnd.ms-excel")),
            ],
        ).json()
    response = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": item["id"]} for item in preview["files"]]})
    assert response.status_code == 409
    assert response.json()["detail"]["code"] == "batch_import_rolled_back"
    assert OrderRecordQueryService().load_business_day_workbook(station, "2026-07-19") is None
    assert load_preview(preview["preview_id"])[1]["station"] == station


def test_smart_import_rejects_batch_with_only_reference_without_date_before_writing():
    station = f"智能导入参考仅无日期-{uuid4().hex}"
    provision_station(station)
    with (FIXTURES / "sales_daily.xls").open("rb") as source:
        preview = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("销售日报.xls", source, "application/vnd.ms-excel"))]).json()
    response = client.post("/api/smart-import/commit", json={"preview_id": preview["preview_id"], "selections": [{"file_id": preview["files"][0]["id"]}]})
    assert response.status_code == 422
    assert "请选择" in str(response.json()["detail"])
    assert BusinessDayQueryService().days_with_orders(station, 120) == []


def test_smart_import_cancel_preview_removes_only_the_selected_preview_directory():
    station = f"智能导入取消-{uuid4().hex}"
    provision_station(station)
    first = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("一.xlsx", _order_bytes("2026-07-18"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]).json()
    second = client.post("/api/smart-import/preview", data={"station": station}, files=[("files", ("二.xlsx", _order_bytes("2026-07-17"), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"))]).json()
    first_dir = previews_dir() / first["preview_id"]
    second_dir = previews_dir() / second["preview_id"]
    response = client.delete(f"/api/smart-import/previews/{first['preview_id']}")
    assert response.status_code == 200
    _cleanup_executor.submit(lambda: None).result(timeout=5)
    assert not first_dir.exists()
    assert second_dir.exists()
    invalid = client.delete("/api/smart-import/previews/not-a-uuid")
    assert invalid.status_code == 422
    assert second_dir.exists()


@pytest.mark.parametrize('expired', [False, True])
def test_locked_staged_file_does_not_change_cancel_or_expiry_result(monkeypatch, expired):
    import json
    from petrol_station_app import smart_import
    station = f'锁定临时文件-{uuid4().hex}'
    provision_station(station)
    preview = client.post('/api/smart-import/preview', data={'station': station},
                          files={'files': ('订单.xlsx', _order_bytes('2026-07-18'))}).json()
    root = previews_dir() / preview['preview_id']
    manifest = root / 'manifest.json'
    if expired:
        data = json.loads(manifest.read_text(encoding='utf-8'))
        data['created_at'] = (datetime.now() - timedelta(hours=3)).isoformat()
        manifest.write_text(json.dumps(data), encoding='utf-8')
    original = smart_import.shutil.rmtree
    def locked(path, *args, **kwargs):
        if path == root:
            raise PermissionError('Excel 文件正被占用')
        return original(path, *args, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(smart_import.shutil, 'rmtree', locked)
        if expired:
            response = client.post('/api/smart-import/commit', json={'preview_id': preview['preview_id'],
                                   'selections': [{'file_id': preview['files'][0]['id']}]})
            assert response.status_code == 410
        else:
            response = client.delete('/api/smart-import/previews/' + preview['preview_id'])
            assert response.status_code == 200
            with pytest.raises(ValueError, match='取消'):
                load_preview(preview['preview_id'])
        _cleanup_executor.submit(lambda: None).result(timeout=5)
        assert root.exists()
    cleanup_previews(now=datetime.now() + timedelta(hours=3))
    _cleanup_executor.submit(lambda: None).result(timeout=5)
    assert not root.exists()


def test_atomic_smart_import_rolls_back_first_file_when_second_file_fails(monkeypatch):
    from petrol_station_app import database
    from petrol_station_app.shift_report_import_service import ShiftReportImportService
    station = f'整批回滚-{uuid4().hex}'
    provision_station(station)
    with (FIXTURES / 'shift_report_2026-06-25.xlsx').open('rb') as shift:
        preview = client.post('/api/smart-import/preview', data={'station': station}, files=[
            ('files', ('订单.xlsx', _order_bytes('2026-06-25'), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
            ('files', ('班报.xlsx', shift, 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
        ]).json()
    assert [item['kind'] for item in preview['files']] == ['order', 'shift_report']
    def fail(*args, **kwargs):
        raise ValueError('模拟第二份班报保存失败')
    monkeypatch.setattr(ShiftReportImportService, 'record', fail)
    response = client.post('/api/smart-import/commit', json={
        'preview_id': preview['preview_id'], 'selections': [{'file_id': item['id']} for item in preview['files']],
    })
    assert response.status_code == 409
    assert response.json()['detail']['code'] == 'batch_import_rolled_back'
    assert OrderRecordQueryService().load_business_day_workbook(station, '2026-06-25') is None
    with database.connect() as connection:
        assert connection.execute('SELECT COUNT(*) FROM order_import_batches WHERE station_name=?', (station,)).fetchone()[0] == 0
        assert connection.execute('SELECT COUNT(*) FROM shift_report_imports WHERE station_name=?', (station,)).fetchone()[0] == 0
    root, manifest = load_preview(preview['preview_id'])
    assert manifest['station'] == station
    assert root.exists()
    monkeypatch.undo()
    retry = client.post('/api/smart-import/commit', json={
        'preview_id': preview['preview_id'], 'selections': [{'file_id': item['id']} for item in preview['files']],
    })
    assert retry.status_code == 200, retry.text
    assert retry.json()['imported_count'] == 2


def test_atomic_smart_import_keeps_preview_when_staged_supplement_is_invalid():
    station = f'补录整批回滚-{uuid4().hex}'
    provision_station(station)
    preview = client.post('/api/smart-import/preview', data={'station': station}, files=[
        ('files', ('订单.xlsx', _order_bytes('2026-07-19'), 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')),
    ]).json()
    response = client.post('/api/smart-import/commit', json={
        'preview_id': preview['preview_id'], 'selections': [{'file_id': preview['files'][0]['id']}],
        'manual_supplements': [{'business_date': '2026-07-19', 'category': 'unsupported', 'data': {}}],
    })
    assert response.status_code == 409
    assert OrderRecordQueryService().load_business_day_workbook(station, '2026-07-19') is None
    assert load_preview(preview['preview_id'])[1]['station'] == station

@pytest.mark.parametrize('times,status,dates,count', [
    (['2026-07-24 07:50:00', '2026-07-24 08:10:00', '2026-07-24 10:00:00'], 'ready', ['2026-07-24'], 2),
    (['2026-07-24 07:50:00', '2026-07-24 08:10:00'], 'needs_business_date', ['2026-07-23','2026-07-24'], 2),
])
def test_preview_discloses_near_cut_review_for_majority_and_tie(tmp_path,times,status,dates,count):
    from petrol_station_app.smart_import import classify_file
    path=tmp_path/'synthetic-review.xlsx'
    path.write_bytes(_order_bytes_with_times(times))
    item=classify_file(path,'08:00')
    assert item['status']==status and item['business_dates']==dates
    assert any(f'{count} 条支付记录' in message and '前后10分钟' in message and '人工核对整本归日' in message for message in item['messages'])
    assert sum(item['business_date_counts'].values())==len(times)


def test_partial_source_copy_can_retry_without_overwriting_an_existing_source(tmp_path, monkeypatch):
    from petrol_station_app import smart_import_workflow_service as workflow

    service = workflow.SmartImportWorkflowService()
    source = tmp_path / 'orders.xlsx'
    source.write_bytes(b'complete workbook bytes')
    destination = tmp_path / 'uploads'
    monkeypatch.setattr(workflow, 'uploads_dir', lambda: destination)
    args = (source, 'order', '2026-11-10', service._file_sha256(source), source.name)

    def fail_partway(source, target):
        target.write_bytes(b'partial')
        raise OSError('copy interrupted')

    with monkeypatch.context() as patch:
        patch.setattr(workflow.shutil, 'copy2', fail_partway)
        with pytest.raises(OSError, match='interrupted'):
            service._copy_source(*args)
    assert not any(p.is_file() for p in destination.rglob('*'))
    target = service._copy_source(*args)
    assert target.read_bytes() == source.read_bytes()
    assert service._copy_source(*args) == target
    target.write_bytes(b'different original')
    with pytest.raises(ValueError, match='不能覆盖'):
        service._copy_source(*args)
    assert target.read_bytes() == b'different original'


def test_slow_preview_sweep_does_not_delay_identification(monkeypatch):
    from threading import Event
    from petrol_station_app import smart_import

    entered, release, timed_out = Event(), Event(), Event()

    def delayed_scan(*, base):
        entered.set()
        if not release.wait(timeout=10):
            timed_out.set()

    station = f'预览后台扫描-{uuid4().hex}'
    provision_station(station)
    monkeypatch.setattr(smart_import, 'cleanup_previews', delayed_scan)
    try:
        result = smart_import.create_preview([('订单.xlsx', _order_bytes())], station, '08:00', set())
        assert entered.wait(timeout=2)
        assert result['files'][0]['status'] == 'ready'
        assert not timed_out.is_set()
    finally:
        release.set()
        _cleanup_executor.submit(lambda: None).result(timeout=5)
