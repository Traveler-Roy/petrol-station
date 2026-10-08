"""F01：请求级站点作用域。

多标签切站时，服务端不得按全局 `active_station` 猜测目标站点。请求通过
`X-Station` 头显式携带本标签页的站点；写入接口在存在多个站点且缺失站点
标识时直接拒绝，而不是静默写入“最近活动站”。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from urllib.parse import quote

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import paths
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.app import app
from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.operation_log_repository import OperationLogService
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.report_service import report_business_date
from petrol_station_app.station_settings_service import StationSettingsService
from petrol_station_app.routers import imports as imports_router


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 26))
        ),
    )


client = TestClient(app)

STATION_A = "站点甲"
STATION_B = "站点乙"


def _station_header(station: str) -> dict[str, str]:
    # HTTP 头值需 ASCII；站点名为中文，前端 percent-encode，服务端解码。
    return {"X-Station": quote(station, safe="")}


def _workbook(tag: str) -> OrderWorkbook:
    return OrderWorkbook(
        path="source.xlsx",
        fuel=pd.DataFrame([{"订单号": f"F-{tag}", "支付时间": "2026-06-25 08:10:00", "油量(升)": 20, "油号": "92#"}]),
        recharge=pd.DataFrame([{"订单号": f"R-{tag}", "支付时间": "2026-06-25 08:20:00", "实付金额": 100}]),
        store=pd.DataFrame([{"订单号": f"S-{tag}", "支付时间": "2026-06-25 08:30:00", "商品名称": "纸抽", "数量": 1}]),
        sheet_names=["油品", "加油卡充值", "便利店"],
    )


def _two_stations(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook("A1")}, STATION_A)
    OrderImportWorkflowService().record("b.xlsx", "hash-b", tmp_path / "b.xlsx", {"2026-06-25": _workbook("B1")}, STATION_B)
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": [*original["stations"], STATION_A, STATION_B],
        "active_station": STATION_B,
    })
    OperationLogService().add("station_settings_saved", "站点配置已保存")


def test_write_binds_request_station_not_global_active(tmp_path, monkeypatch):
    """标签页 A 的补录请求必须写入 A，即使全局活动站点已切到 B。"""
    _two_stations(tmp_path, monkeypatch)
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        headers=_station_header(STATION_A),
        json={"data": {"amounts": {"现金": 120}}},
    )
    assert response.status_code == 200
    saved_a = ManualSupplementQueryService().supplements_for_business_day(STATION_A, "2026-06-25")
    saved_b = ManualSupplementQueryService().supplements_for_business_day(STATION_B, "2026-06-25")
    assert saved_a["non_oil"]["data"]["amounts"]["现金"] == 120
    assert "non_oil" not in saved_b, "不得写入全局活动站点 B"


def test_write_without_station_is_rejected_when_multiple_stations(tmp_path, monkeypatch):
    """多站点下缺失站点标识的写入必须明确拒绝，不能静默写入最近活动站。"""
    _two_stations(tmp_path, monkeypatch)
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"amounts": {"现金": 120}}},
    )
    assert response.status_code == 409
    assert "站点标识" in response.json()["detail"]
    assert "non_oil" not in ManualSupplementQueryService().supplements_for_business_day(STATION_B, "2026-06-25")


def test_unknown_request_station_is_rejected(tmp_path, monkeypatch):
    _two_stations(tmp_path, monkeypatch)
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        headers=_station_header("不存在的站点"),
        json={"data": {"amounts": {"现金": 120}}},
    )
    assert response.status_code == 409


def test_single_station_write_without_header_still_works(tmp_path, monkeypatch):
    """单站点环境保持向后兼容，旧请求没有站点头也能写入。"""
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    OrderImportWorkflowService().record("a.xlsx", "hash-a", tmp_path / "a.xlsx", {"2026-06-25": _workbook("A1")}, "盈曦建北加油站")
    response = client.put(
        "/api/business-days/2026-06-25/supplements/non_oil",
        json={"data": {"amounts": {"现金": 50}}},
    )
    assert response.status_code == 200


def test_read_prefers_request_station(tmp_path, monkeypatch):
    """读取接口以请求站点为准，不受全局活动站点影响。"""
    _two_stations(tmp_path, monkeypatch)
    OrderImportWorkflowService().record(
        "a2.xlsx", "hash-a2", tmp_path / "a2.xlsx", {"2026-06-26": _workbook("A2")}, STATION_A
    )
    scoped = client.get("/api/business-days", headers=_station_header(STATION_A))
    assert sorted(day["business_date"] for day in scoped.json()["days"]) == ["2026-06-25", "2026-06-26"]
    global_view = client.get("/api/business-days")
    assert sorted(day["business_date"] for day in global_view.json()["days"]) == ["2026-06-25"]


def test_order_validation_uses_request_station_for_business_day_boundary(tmp_path, monkeypatch):
    _two_stations(tmp_path, monkeypatch)
    settings = StationSettingsService()
    config_a = settings.get_for_station(STATION_A)
    config_b = settings.get_for_station(STATION_B)
    settings.create_next_version(STATION_A, {**config_a, "business_day_boundary": "07:00"})
    settings.create_next_version(STATION_B, {**config_b, "business_day_boundary": "06:00"})
    workbook = _workbook("boundary")
    workbook.fuel.loc[:, "支付时间"] = "2026-06-25 06:30:00"

    assert report_business_date(workbook, STATION_A) == "2026-06-24"
    assert report_business_date(workbook, STATION_B) == "2026-06-25"

    captured: dict[str, str] = {}

    def validate(upload, station_name):
        captured["station_name"] = station_name
        upload.path.unlink(missing_ok=True)
        return {"upload_id": "request-scoped"}

    monkeypatch.setattr(imports_router._imports, "validate_order", validate)
    response = client.post(
        "/api/orders/validate",
        headers=_station_header(STATION_A),
        files={"file": ("orders.xlsx", b"request-scoped", "application/octet-stream")},
    )
    assert response.status_code == 200
    assert captured["station_name"] == STATION_A
