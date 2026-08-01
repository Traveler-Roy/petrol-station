from __future__ import annotations

import json
from urllib.parse import quote
from uuid import uuid4

import pandas as pd
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook
from petrol_station_app import storage


client = TestClient(app)


def workbook(day: str, rows: list[dict]) -> OrderWorkbook:
    def fuel_row(index: int, row: dict) -> dict:
        amount = row.get("amount", 100)
        return {
            "订单号": f"{day}-{index}-{uuid4().hex[:6]}",
            "支付时间": f"{day} {row.get('time', '10:00:00')}",
            "支付方式": row.get("payment", "微信"),
            "应付金额": row.get("gross", amount),
            "实付金额": amount,
            "优惠金额": row.get("discount", 0),
            "订单状态": "已支付",
            "消单状态": "已消单",
            "油号": row.get("oil", "92#"),
            "油量(升)": row.get("volume", amount / 10),
            "客户子编号": row.get("customer_id"),
            "手机号": row.get("phone", "13812345678"),
        }

    fuel = pd.DataFrame([fuel_row(index, row) for index, row in enumerate(rows)])
    return OrderWorkbook(path=f"{day}.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def seed_station(tmp_path, station: str, day_rows: list[tuple[str, list[dict], str]]) -> None:
    for index, (day, rows, status) in enumerate(day_rows):
        storage.record_order_import(
            f"v2-{index}.xlsx", f"v2-{station}-{index}-{uuid4().hex}", tmp_path / f"{index}.xlsx",
            {day: workbook(day, rows)}, station,
        )
        with storage.connect() as connection:
            connection.execute(
                "UPDATE business_days SET status = ? WHERE station_name = ? AND business_date = ?",
                (status, station, day),
            )


def activate(station: str) -> dict:
    original = storage.station_settings()
    storage.save_station_settings({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    return original


def assert_private_fields_absent(payload) -> None:
    text = json.dumps(payload, ensure_ascii=False)
    assert "13812345678" not in text
    assert "payload_json" not in text
    assert "手机号" not in text


def test_analytics_v2_overview_cutoff_station_isolation_and_temporary_data(tmp_path):
    station = f"V2概览-{uuid4().hex}"
    other = f"V2隔离-{uuid4().hex}"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "TEMP", "amount": 9000}], "open"),
            ("2026-07-03", [{"customer_id": "A", "amount": 200}], "confirmed"),
            ("2026-07-04", [{"customer_id": "FUTURE", "amount": 50000}], "confirmed"),
        ])
        seed_station(tmp_path, other, [("2026-07-01", [{"customer_id": "OTHER", "amount": 80000}], "confirmed")])

        response = client.get("/api/analytics/overview?cutoff=2026-07-03")
        assert response.status_code == 200
        payload = response.json()
        assert payload["data_quality"]["cutoff"] == "2026-07-03"
        assert payload["recent_summary"]["fuel_paid_amount"] == 300
        assert payload["temporary_observations"]["fuel_paid_amount"] == 9000
        assert set(payload) >= {"data_quality", "recent_summary", "comparison", "insights", "customer_segments", "temporary_observations"}
        assert_private_fields_absent(payload)

        late = client.get("/api/analytics/overview?cutoff=2026-12-31").json()
        assert late["data_quality"]["requested_cutoff"] == "2026-12-31"
        assert late["data_quality"]["cutoff"] == "2026-07-04"
        assert client.get("/api/analytics/overview?cutoff=not-a-date").status_code == 422
    finally:
        storage.save_station_settings(original)


def test_analytics_v2_customer_list_paginates_filters_sorts_and_never_leaks_phone(tmp_path):
    station = f"V2列表-{uuid4().hex}"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "客户/A"}, {"customer_id": "B", "amount": 80}], "confirmed"),
            ("2026-07-02", [{"customer_id": "客户/A", "amount": 200}, {"customer_id": "B", "amount": 90}, {"customer_id": "C", "amount": 300}], "confirmed"),
        ])
        response = client.get("/api/analytics/customers?page=1&page_size=1&sort_by=amount&sort_order=desc")
        assert response.status_code == 200
        payload = response.json()
        assert payload["total"] == 3
        assert payload["page"] == 1 and payload["page_size"] == 1
        assert len(payload["items"]) == 1
        assert payload["items"][0]["customer_id"] != "客户/A"
        assert "business_id" not in payload["items"][0]
        assert "thresholds" in payload and "segment_availability" in payload
        assert_private_fields_absent(payload)

        assert client.get("/api/analytics/customers?page=0").status_code == 422
        assert client.get("/api/analytics/customers?page_size=101").status_code == 422
        filtered = client.get("/api/analytics/customers?search=%E5%AE%A2%E6%88%B7%2FA").json()
        assert filtered["total"] == 1
    finally:
        storage.save_station_settings(original)


def test_analytics_v2_customer_detail_uses_raw_encoded_business_id_and_returns_explanations(tmp_path):
    station = f"V2详情-{uuid4().hex}"
    customer_id = "客户/A 01"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": customer_id, "amount": 100, "payment": "微信", "oil": "92#", "time": "09:00:00"}], "confirmed"),
            ("2026-07-02", [{"customer_id": customer_id, "amount": 200, "payment": "微信", "oil": "92#", "time": "09:30:00"}], "confirmed"),
        ])
        response = client.get(f"/api/analytics/customers/{quote(customer_id, safe='')}?cutoff=2026-07-02")
        assert response.status_code == 200
        payload = response.json()
        assert payload["customer_id"] != customer_id
        assert payload["active_days"] == 2
        assert payload["orders"] == 2
        assert payload["fuel_paid_amount"] == 300
        assert payload["favorite_oil"] == "92#"
        assert payload["favorite_payment"] == "微信"
        assert payload["segment_reasons"]
        assert "recent_change" in payload and "data_completeness" in payload
        assert "possible_identity_links" in payload
        assert_private_fields_absent(payload)
        assert client.get("/api/analytics/customers/missing-customer").status_code == 404
    finally:
        storage.save_station_settings(original)


def test_analytics_v2_detail_accepts_masked_customer_id_from_list(tmp_path):
    """列表只返回脱敏 C- 标识，详情必须接受该标识完成路由。"""
    station = f"V2脱敏路由-{uuid4().hex}"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "客户/A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "客户/A", "amount": 200}, {"customer_id": "B", "amount": 50}], "confirmed"),
        ])
        listing = client.get("/api/analytics/customers?search=%E5%AE%A2%E6%88%B7%2FA")
        assert listing.status_code == 200
        masked_id = listing.json()["items"][0]["customer_id"]
        assert masked_id.startswith("C-")

        response = client.get(f"/api/analytics/customers/{quote(masked_id, safe='')}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["customer_id"] == masked_id
        assert payload["orders"] == 2
        assert payload["fuel_paid_amount"] == 300
        assert_private_fields_absent(payload)

        assert client.get("/api/analytics/customers/C-0000000000").status_code == 404
    finally:
        storage.save_station_settings(original)
