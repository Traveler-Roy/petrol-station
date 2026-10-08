"""F12：对象级并发编辑保护（多标签丢失更新）。

同一站点、同一业务日的每个可编辑对象（补录类别、班次）保存时携带读取到的
修订号；服务端在事务内 CAS。过期修订返回 409，保留服务端值并带出当前值，
不静默覆盖；不同对象互不影响；删除后旧修订号失效。
"""

from __future__ import annotations

from datetime import date
from petrol_station_app.business_date_policy import BusinessDatePolicy

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from petrol_station_app import paths
from petrol_station_app.app import app
from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService
from petrol_station_app.shift_query_service import ShiftQueryService
from petrol_station_app.shift_workflow_service import SHIFT_OBJECT_KEY

from station_client import StationAwareTestClient

client = StationAwareTestClient(app)

DATE = "2026-06-25"
DEFAULT_STATION = "盈曦建北加油站"
NON_OIL_URL = f"/api/business-days/{DATE}/supplements/non_oil"
RECHARGE_URL = f"/api/business-days/{DATE}/supplements/recharge_adjustment"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 26))
        ),
    )


def _save(url: str, data: dict, revision=None):
    body = {"data": data,"reason":"本次补录并发核对"}
    if revision is not None:
        body["expected_revision"] = revision
    return client.put(url, json=body)


def test_stale_supplement_save_is_rejected_and_keeps_latest(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = _save(NON_OIL_URL, {"amounts": {"现金": 10}})
    assert first.status_code == 200
    revision = first.json()["supplement"]["revision"]

    second = _save(NON_OIL_URL, {"amounts": {"现金": 20}}, revision)
    assert second.status_code == 200
    new_revision = second.json()["supplement"]["revision"]
    assert new_revision == revision + 1

    stale = _save(NON_OIL_URL, {"amounts": {"现金": 999}}, revision)
    assert stale.status_code == 409
    detail = stale.json()["detail"]
    assert detail["code"] == "revision_conflict"
    assert detail["current_revision"] == new_revision
    assert detail["current_value"]["amounts"]["现金"] == 20

    saved = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, DATE)["non_oil"]
    assert saved["data"]["amounts"]["现金"] == 20, "过期写入不得覆盖最新值"
    assert saved["revision"] == new_revision


def test_first_create_with_revision_zero_conflicts_if_another_tab_created_first(tmp_path, monkeypatch):
    """两个标签页都读到“尚未创建”时，两者的 expected_revision 都是 0。"""
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = _save(NON_OIL_URL, {"amounts": {"现金": 10}}, revision=0)
    assert first.status_code == 200

    stale_first_create = _save(NON_OIL_URL, {"amounts": {"现金": 999}}, revision=0)
    assert stale_first_create.status_code == 409
    assert stale_first_create.json()["detail"]["current_value"]["amounts"]["现金"] == 10


def test_different_objects_save_independently(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    non_oil = _save(NON_OIL_URL, {"amounts": {"现金": 10}})
    assert non_oil.status_code == 200
    revision = non_oil.json()["supplement"]["revision"]

    # 保存另一个对象不会改变 non_oil 的修订号，也不会导致冲突。
    other = _save(RECHARGE_URL, {"recharge_principal": 100})
    assert other.status_code == 200

    again = _save(NON_OIL_URL, {"amounts": {"现金": 11}}, revision)
    assert again.status_code == 200


def test_delete_then_stale_save_conflicts(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    saved = _save(NON_OIL_URL, {"amounts": {"现金": 10}})
    revision = saved.json()["supplement"]["revision"]
    assert client.request("DELETE",NON_OIL_URL,json={"reason":"撤销错录","expected_revision":revision}).status_code == 200

    stale = _save(NON_OIL_URL, {"amounts": {"现金": 12}}, revision)
    assert stale.status_code == 409, "删除后旧修订号必须冲突，不能把已删内容写回"


def test_shift_draft_revision_conflict(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    first = client.put(f"/api/shifts/{DATE}/draft", json={"payload": {"shift_start": "08:00", "shift_end": "20:00"}})
    assert first.status_code == 200
    revision = first.json()["revision"]
    assert revision >= 1

    second = client.put(
        f"/api/shifts/{DATE}/draft",
        json={"payload": {"shift_start": "09:00", "shift_end": "21:00","reason":"修改班次核对"}, "expected_revision": revision},
    )
    assert second.status_code == 200
    new_revision = second.json()["revision"]
    assert new_revision == revision + 1

    stale = client.put(
        f"/api/shifts/{DATE}/draft",
        json={"payload": {"shift_start": "00:00", "shift_end": "23:59","reason":"旧标签页保存"}, "expected_revision": revision},
    )
    assert stale.status_code == 409
    assert stale.json()["detail"]["current_revision"] == new_revision
    current = ShiftQueryService().for_business_day(DATE, DEFAULT_STATION, SHIFT_OBJECT_KEY)
    assert current["shift_start"] == "09:00"
