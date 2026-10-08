from __future__ import annotations

from datetime import date
from petrol_station_app.business_date_policy import BusinessDatePolicy

from urllib.parse import quote
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app import analytics_cache
from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService


client = TestClient(app)


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 7, 3))
        ),
    )


def workbook(day: str, rows: list[dict]) -> OrderWorkbook:
    fuel = pd.DataFrame([
        {
            "订单号": f"{day}-{index}-{uuid4().hex[:6]}",
            "支付时间": f"{day} {row.get('time', '10:00:00')}",
            "支付方式": "微信",
            "应付金额": row.get("amount", 100),
            "实付金额": row.get("amount", 100),
            "优惠金额": 0,
            "订单状态": "已支付",
            "消单状态": "已消单",
            "油号": "92#",
            "油量(升)": row.get("amount", 100) / 10,
            "客户子编号": row.get("customer_id"),
            "手机号": row.get("phone"),
            "加油卡号": row.get("card", ""),
            "客户车牌号": row.get("plate", ""),
        }
        for index, row in enumerate(rows)
    ])
    return OrderWorkbook(path=f"{day}.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


@pytest.fixture()
def local_customer_station(tmp_path):
    station = f"本地客户信息-{uuid4().hex}"
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    try:
        for index, (day, rows) in enumerate([
            ("2026-07-01", [{"customer_id": "客户/A", "amount": 100, "phone": "13800000002"}]),
            ("2026-07-02", [{
                "customer_id": "客户/A", "amount": 200, "phone": "13800000002",
                "card": "CARD-001", "plate": "渝A12345",
            }]),
        ]):
            OrderImportWorkflowService().record(
                f"customer-{index}.xlsx", f"customer-{index}-{uuid4().hex}", tmp_path / f"{index}.xlsx",
                {day: workbook(day, rows)}, station,
            )
        analytics_cache.clear_cache()
        yield station
    finally:
        analytics_cache.clear_cache()
        StationSettingsService().save(original)


def test_local_customer_list_returns_raw_id_and_latest_phone(local_customer_station):
    response = client.get("/api/analytics/customers?search=%E5%AE%A2%E6%88%B7%2FA")

    assert response.status_code == 200
    (customer,) = response.json()["items"]
    assert customer["customer_id"] == "客户/A"
    assert customer["phone"] == "13800000002"


def test_local_customer_detail_returns_raw_contact_identity(local_customer_station):
    response = client.get(f"/api/analytics/customers/{quote('客户/A', safe='')}")

    assert response.status_code == 200
    detail = response.json()
    assert detail["customer_id"] == "客户/A"
    assert detail["phone"] == "13800000002"
    assert detail["card"] == "CARD-001"
    assert detail["plate"] == "渝A12345"


def test_numeric_source_identity_is_preserved_as_text_in_local_mode(tmp_path):
    station = f"数字客户-{uuid4().hex}"
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    try:
        OrderImportWorkflowService().record(
            "numeric.xlsx", f"numeric-{uuid4().hex}", tmp_path / "numeric.xlsx",
            {"2026-07-03": workbook("2026-07-03", [{
                "customer_id": 76296603, "phone": 13785180791.0,
            }])}, station,
        )
        analytics_cache.clear_cache()

        response = client.get("/api/analytics/customers?search=76296603")
        assert response.status_code == 200
        (customer,) = response.json()["items"]
        assert customer["customer_id"] == "76296603"
        assert customer["phone"] == "13785180791.0"
    finally:
        analytics_cache.clear_cache()
        StationSettingsService().save(original)


def test_removed_pin_and_reveal_routes_are_not_available(local_customer_station):
    assert client.get("/api/security/pin/status").status_code == 404
    assert client.post("/api/security/pin/verify", json={"pin": "123456"}).status_code in {404, 405}
    assert client.post(
        f"/api/analytics/customers/{quote('客户/A', safe='')}/phone/reveal"
    ).status_code == 405
    assert client.get("/admin/pin-reset").status_code == 404
