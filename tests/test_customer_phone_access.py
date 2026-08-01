from __future__ import annotations

import json
from urllib.parse import quote
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import security, storage
from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook


client = TestClient(app)

STATION = "手机号查看测试站"
OTHER_STATION = "手机号查看隔离站"
PIN = "246810"


def workbook(day: str, rows: list[dict]) -> OrderWorkbook:
    def fuel_row(index: int, row: dict) -> dict:
        amount = row.get("amount", 100)
        return {
            "订单号": f"{day}-{index}-{uuid4().hex[:6]}",
            "支付时间": f"{day} {row.get('time', '10:00:00')}",
            "支付方式": "微信",
            "应付金额": amount,
            "实付金额": amount,
            "优惠金额": 0,
            "订单状态": "已支付",
            "消单状态": "已消单",
            "油号": "92#",
            "油量(升)": amount / 10,
            "客户子编号": row.get("customer_id"),
            "手机号": row.get("phone"),
        }

    fuel = pd.DataFrame([fuel_row(index, row) for index, row in enumerate(rows)])
    return OrderWorkbook(path=f"{day}.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def activate(station: str):
    original = storage.station_settings()
    updated = {
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    }
    storage.save_station_settings(updated)
    return original


@pytest.fixture()
def seeded_station(tmp_path):
    storage.ensure_runtime_dirs()
    with storage.connect() as connection:
        connection.execute("DELETE FROM station_pin_credentials")
        connection.execute("DELETE FROM security_audit_events")
    security.clear_in_memory_state()
    original = activate(STATION)
    try:
        for index, (day, rows) in enumerate([
            ("2026-07-01", [{"customer_id": "P1", "amount": 100, "phone": "13800000001"}]),
            (
                "2026-07-02",
                [
                    {"customer_id": "P1", "amount": 200, "phone": "13800000002"},
                    {"customer_id": "P2", "amount": 50, "phone": ""},
                ],
            ),
        ]):
            storage.record_order_import(
                f"phone-{index}.xlsx", f"phone-{index}-{uuid4().hex}", tmp_path / f"{index}.xlsx",
                {day: workbook(day, rows)}, STATION,
            )
            with storage.connect() as connection:
                connection.execute(
                    "UPDATE business_days SET status = 'confirmed' WHERE station_name = ? AND business_date = ?",
                    (STATION, day),
                )
        yield STATION
    finally:
        storage.save_station_settings(original)
        security.clear_in_memory_state()


def setup_and_authorize() -> str:
    response = client.post("/api/security/pin/setup", json={"pin": PIN})
    assert response.status_code == 200, response.text
    response = client.post("/api/security/pin/verify", json={"pin": PIN})
    assert response.status_code == 200, response.text
    return response.json()["token"]


def reveal(customer_id: str, token: str | None = None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    return client.post(f"/api/analytics/customers/{quote(customer_id, safe='')}/phone/reveal", headers=headers)


def audit_pairs() -> list[tuple[str, str]]:
    return [(event["action"], event["result"]) for event in security.audit_events()]


def test_pin_status_setup_and_double_setup(seeded_station):
    status = client.get("/api/security/pin/status")
    assert status.status_code == 200
    assert status.json()["configured"] is False

    bad = client.post("/api/security/pin/setup", json={"pin": "12345"})
    assert bad.status_code == 422

    ok = client.post("/api/security/pin/setup", json={"pin": PIN})
    assert ok.status_code == 200
    assert client.get("/api/security/pin/status").json()["configured"] is True

    again = client.post("/api/security/pin/setup", json={"pin": PIN})
    assert again.status_code == 409


def test_verify_wrong_pin_locks_after_max_failures(seeded_station):
    client.post("/api/security/pin/setup", json={"pin": PIN})
    for _ in range(security.MAX_FAILURES - 1):
        denied = client.post("/api/security/pin/verify", json={"pin": "000000"})
        assert denied.status_code == 401
    assert client.get("/api/security/pin/status").json()["locked"] is False

    locked = client.post("/api/security/pin/verify", json={"pin": "000000"})
    assert locked.status_code == 423
    assert client.get("/api/security/pin/status").json()["locked"] is True

    even_correct = client.post("/api/security/pin/verify", json={"pin": PIN})
    assert even_correct.status_code == 423
    assert ("pin_verify", "locked") in audit_pairs()


def test_verify_without_setup_returns_409(seeded_station):
    response = client.post("/api/security/pin/verify", json={"pin": PIN})
    assert response.status_code == 409


def test_reveal_requires_authorization_and_is_audited(seeded_station):
    response = reveal("P1")

    assert response.status_code == 401
    assert "13800000002" not in response.text
    assert ("phone_reveal", "denied") in audit_pairs()


def test_reveal_during_lockout_is_audited_as_locked(seeded_station):
    client.post("/api/security/pin/setup", json={"pin": PIN})
    for _ in range(security.MAX_FAILURES):
        client.post("/api/security/pin/verify", json={"pin": "000000"})

    response = reveal("P1")

    assert response.status_code == 401
    assert ("phone_reveal", "locked") in audit_pairs()


def test_reveal_returns_latest_phone_once_with_no_store(seeded_station):
    token = setup_and_authorize()

    response = reveal("P1", token)

    assert response.status_code == 200
    payload = response.json()
    assert payload["phone"] == "13800000002", "必须返回当前客户最近一次订单的手机号"
    assert "no-store" in response.headers.get("cache-control", "")
    assert payload["customer_id"].startswith("C-")
    assert payload["customer_id"] != "P1"
    assert ("phone_reveal", "success") in audit_pairs()
    audit_dump = json.dumps(security.audit_events(), ensure_ascii=False)
    assert "13800000001" not in audit_dump
    assert "13800000002" not in audit_dump
    assert PIN not in audit_dump


def test_reveal_unknown_customer_and_customer_without_phone(seeded_station):
    token = setup_and_authorize()

    unknown = reveal("不存在的客户", token)
    assert unknown.status_code == 404

    without_phone = reveal("P2", token)
    assert without_phone.status_code == 404
    assert audit_pairs().count(("phone_reveal", "not_found")) == 2


def test_latest_customer_phone_handles_numeric_customer_id_and_float_phone(seeded_station, tmp_path):
    """真实导出中客户子编号常是 JSON 数字、手机号是浮点，必须能查回手机号。"""
    rows = [{"customer_id": 76296603, "amount": 100, "phone": 13785180791.0}]
    storage.record_order_import(
        "numeric.xlsx", f"numeric-{uuid4().hex}", tmp_path / "numeric.xlsx",
        {"2026-07-03": workbook("2026-07-03", rows)}, STATION,
    )

    assert security.latest_customer_phone(STATION, "76296603") == "13785180791"


def test_reveal_after_authorization_revoked(seeded_station):
    token = setup_and_authorize()

    revoked = client.delete("/api/security/pin/authorization", headers={"Authorization": f"Bearer {token}"})
    assert revoked.status_code == 200

    response = reveal("P1", token)
    assert response.status_code == 401
    assert ("phone_reveal", "denied") in audit_pairs()


def test_station_switch_invalidates_authorization(seeded_station):
    token = setup_and_authorize()
    original = storage.station_settings()
    try:
        activate(OTHER_STATION)
        response = reveal("P1", token)
        assert response.status_code == 401
    finally:
        storage.save_station_settings(original)


def test_admin_reset_flow_via_api(seeded_station):
    token = setup_and_authorize()
    admin_token = security.issue_local_admin_token()

    no_token = client.post("/api/security/pin/reset", json={"station_name": STATION})
    assert no_token.status_code == 403

    wrong_name = client.post(
        "/api/security/pin/reset",
        json={"station_name": "错误的站名"},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert wrong_name.status_code == 422
    assert client.get("/api/security/pin/status").json()["configured"] is True

    ok = client.post(
        "/api/security/pin/reset",
        json={"station_name": STATION},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert ok.status_code == 200

    assert client.get("/api/security/pin/status").json()["configured"] is False
    assert reveal("P1", token).status_code == 401, "重置后既有授权必须全部失效"
    reused = client.post(
        "/api/security/pin/reset",
        json={"station_name": STATION},
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert reused.status_code == 403, "管理 token 一次性，重置成功后立即失效"
    assert ("pin_reset", "success") in audit_pairs()


def test_analytics_detail_still_excludes_phone(seeded_station):
    setup_and_authorize()
    response = client.get(f"/api/analytics/customers/{quote('P1', safe='')}")
    assert response.status_code == 200
    text = json.dumps(response.json(), ensure_ascii=False)
    assert "13800000001" not in text
    assert "13800000002" not in text
    assert "手机号" not in text


def test_reveal_accepts_masked_customer_id_from_list(seeded_station):
    """前端只持有列表返回的脱敏 C- 标识，reveal 必须能用它路由到原始客户。"""
    token = setup_and_authorize()
    listing = client.get("/api/analytics/customers?search=P1")
    assert listing.status_code == 200
    masked_id = listing.json()["items"][0]["customer_id"]
    assert masked_id.startswith("C-")
    assert masked_id != "P1"

    response = reveal(masked_id, token)

    assert response.status_code == 200
    payload = response.json()
    assert payload["phone"] == "13800000002"
    assert payload["customer_id"] == masked_id
    # 审计记录解析后的原始客户业务 ID，且不包含手机号原值
    success_events = [
        event for event in security.audit_events()
        if event["action"] == "phone_reveal" and event["result"] == "success"
    ]
    assert success_events[-1]["customer_business_id"] == "P1"
    audit_dump = json.dumps(security.audit_events(), ensure_ascii=False)
    assert "13800000002" not in audit_dump


def test_admin_reset_page_is_served(seeded_station):
    response = client.get("/admin/pin-reset")
    assert response.status_code == 200
    assert "text/html" in response.headers.get("content-type", "")
    assert "物理" in response.text
    assert "站点" in response.text
