from __future__ import annotations

import json
from urllib.parse import quote
from datetime import date
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app import database
from petrol_station_app.app import app
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService


client = TestClient(app)


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch,tmp_path):
    # These fixture transactions belong to July 1–4. Keep the real 30-day
    # policy active while making unrelated cache/customer assertions stable.
    monkeypatch.setenv('PETROL_STATION_HOME',str(tmp_path/'application'))
    monkeypatch.setattr(BusinessDatePolicy,'__init__',
        lambda self,today=None:setattr(self,'today',today or (lambda:date(2026,7,4))))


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
            "手机号": row.get("phone", "phone:" + str(row.get("customer_id"))),
        }

    fuel = pd.DataFrame([fuel_row(index, row) for index, row in enumerate(rows)])
    return OrderWorkbook(path=f"{day}.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def seed_station(tmp_path, station: str, day_rows: list[tuple[str, list[dict], str]]) -> None:
    StationSettingsService().ensure_station(station)
    for index, (day, rows, status) in enumerate(day_rows):
        OrderImportWorkflowService().record(
            f"v2-{index}.xlsx", f"v2-{station}-{index}-{uuid4().hex}", tmp_path / f"{index}.xlsx",
            {day: workbook(day, rows)}, station,
        )
        with database.connect() as connection:
            connection.execute(
                "UPDATE business_days SET status = ? WHERE station_name = ? AND business_date = ?",
                (status, station, day),
            )


def activate(station: str) -> dict:
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    return original


def assert_internal_fields_absent(payload) -> None:
    text = json.dumps(payload, ensure_ascii=False)
    assert "payload_json" not in text


def test_analytics_v2_overview_cutoff_station_isolation_and_all_order_days(tmp_path):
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
        assert payload["operating_analysis"]["cutoff"] == payload["data_quality"]["cutoff"]
        assert payload["recent_summary"]["fuel_paid_amount"] is None
        assert payload["current_day_summary"]["volume_liters"] is None
        assert payload["rolling_30_summary"]["paid_amount"] is None
        assert payload["data_quality"]["financial_completeness"]["complete"] is False
        assert payload["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 9300
        assert payload["temporary_observations"]["fuel_paid_amount"] == 0
        assert payload["current_business_date"] == "2026-07-03"
        assert payload["order_finance_reference"]["current_day_summary"]["fuel_paid_amount"] == 200
        assert payload["current_day_customer_count"] == 1
        assert payload["customer_metrics"]["analysis_year"] == 2026
        assert payload["customer_metrics"]["annual_unique"] == 2
        assert payload["customer_metrics"]["annual_repeat"] == 1
        assert payload["customer_metrics"]["current_day_identified"] == 1
        assert [row["business_date"] for row in payload["daily_series"]] == ["2026-07-01", "2026-07-02", "2026-07-03"]
        assert payload["order_finance_reference"]["daily_series"][-1]["volume_liters"] == 20
        assert payload["order_finance_reference"]["fact_breakdowns"]["oil"][0]["name"] == "92#"
        assert payload["order_finance_reference"]["fact_breakdowns"]["payment"][0]["paid_amount"] == 200
        assert set(payload) >= {
            "data_quality", "recent_summary", "comparison", "insights", "customer_segments",
            "temporary_observations", "rolling_30_summary", "previous_30_summary",
            "rolling_30_comparison", "rolling_30_business_dates", "daily_series_30", "monthly_series",
        }
        assert set(payload["customer_intelligence"]) == {"model", "action_summary", "platform_account_count"}
        assert "customer_index" not in payload["customer_intelligence"]
        assert payload["rolling_30_business_dates"] == ["2026-07-01", "2026-07-02", "2026-07-03"]
        assert payload["order_finance_reference"]["rolling_30_summary"]["fuel_paid_amount"] == 9300
        assert len(payload["monthly_series"]) == 12
        assert payload["monthly_series"][-1]["month"] == "2026-07"
        assert payload["monthly_series"][-1]["has_data"] is True
        assert payload["monthly_series"][-2]["has_data"] is False
        assert payload["monthly_series"][-2]["paid_amount"] is None
        assert_internal_fields_absent(payload)

        late = client.get("/api/analytics/overview?cutoff=2026-12-31").json()
        assert late["data_quality"]["requested_cutoff"] == "2026-12-31"
        assert late["data_quality"]["cutoff"] == "2026-07-04"
        assert late["operating_analysis"]["cutoff"] == late["data_quality"]["cutoff"]
        assert client.get("/api/analytics/overview?cutoff=not-a-date").status_code == 422
    finally:
        StationSettingsService().save(original)


def test_analytics_v2_customer_list_paginates_filters_sorts_and_shows_local_raw_contact(tmp_path):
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
        # RFM V4 returns every personal customer exactly once.
        assert payload["total"] == 3
        assert payload["page"] == 1 and payload["page_size"] == 1
        assert len(payload["items"]) == 1
        assert payload["items"][0]["customer_id"] in {"客户/A", "C"}
        assert payload["items"][0]["phone"] == "phone:" + payload["items"][0]["customer_id"]
        assert "business_id" not in payload["items"][0]
        assert payload["model_summary"]["version"] == "customer-intelligence-v5-actions"
        assert len(payload["segments"]) == 7
        assert payload["account_type"] == "personal"
        assert_internal_fields_absent(payload)

        assert client.get("/api/analytics/customers?page=0").status_code == 422
        assert client.get("/api/analytics/customers?page_size=101").status_code == 422
        filtered = client.get("/api/analytics/customers?search=%E5%AE%A2%E6%88%B7%2FA").json()
        assert filtered["total"] == 1
    finally:
        StationSettingsService().save(original)


def test_customer_action_and_search_endpoints_return_small_targeted_lists(tmp_path):
    station = f"V5行动-{uuid4().hex}"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "高额新客", "amount": 900}, {"customer_id": "维护客户", "amount": 600}], "confirmed"),
            ("2026-07-02", [{"customer_id": "普通新客", "amount": 80}, {"customer_id": "维护客户", "amount": 700}], "confirmed"),
            ("2026-07-03", [{"customer_id": "刚到客户", "amount": 1200}, {"customer_id": "维护客户", "amount": 800}], "confirmed"),
        ])
        action = client.get("/api/analytics/customer-actions?action=repurchase").json()
        assert action["action"] == "repurchase"
        assert len(action["items"]) <= 10
        assert all(item["customer_id"] != "刚到客户" for item in action["items"])
        assert action["model_summary"]["version"] == "customer-intelligence-v5-actions"
        assert client.get("/api/analytics/customer-actions?action=missing").status_code == 422

        assert client.get("/api/analytics/customer-search?q=%20").status_code == 422
        found = client.get("/api/analytics/customer-search?q=%E7%BB%B4%E6%8A%A4").json()
        assert found["total"] == 1
        assert found["items"][0]["customer_id"] == "维护客户"
        assert found["limit"] == 20
    finally:
        StationSettingsService().save(original)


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
        assert payload["customer_id"] == customer_id
        assert payload["phone"] == "phone:" + payload["customer_id"]
        assert payload["active_days"] == 2
        assert payload["orders"] == 2
        assert payload["fuel_paid_amount"] == 300
        assert payload["favorite_oil"] == "92#"
        assert payload["favorite_payment"] == "微信"
        assert payload["account_type"] == "personal"
        assert payload["rfm_segment"]
        assert payload["rfm"]["code"].startswith("R")
        assert payload["rfm_reason"]
        assert "customer_intelligence" in payload
        assert "recent_change" in payload and "data_completeness" in payload
        assert "possible_identity_links" in payload
        assert payload["consumption_series"]
        assert payload["followups"] == []
        assert_internal_fields_absent(payload)
        created = client.post(
            f"/api/analytics/customers/{quote(customer_id, safe='')}/followups",
            headers={"X-Station": quote(station, safe="")},
            json={"action_type": "followup", "note": "电话联系，客户表示下周到站。"},
        )
        assert created.status_code == 200
        assert created.json()["item"]["action_type"] == "followup"
        refreshed = client.get(f"/api/analytics/customers/{quote(customer_id, safe='')}").json()
        assert refreshed["followups"][0]["note"] == "电话联系，客户表示下周到站。"
        filtered = client.get("/api/analytics/customers?followup_state=followup").json()
        assert customer_id in {item["customer_id"] for item in filtered["items"]}
        assert client.get("/api/analytics/customers/missing-customer").status_code == 404
    finally:
        StationSettingsService().save(original)


def test_analytics_v2_detail_only_accepts_raw_customer_id(tmp_path):
    station = f"V2原始路由-{uuid4().hex}"
    original = activate(station)
    try:
        seed_station(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "客户/A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "客户/A", "amount": 200}, {"customer_id": "B", "amount": 50}], "confirmed"),
        ])
        response = client.get(f"/api/analytics/customers/{quote('客户/A', safe='')}")
        assert response.status_code == 200
        payload = response.json()
        assert payload["customer_id"] == "客户/A"
        assert payload["orders"] == 2
        assert payload["fuel_paid_amount"] == 300
        assert_internal_fields_absent(payload)

        assert client.get("/api/analytics/customers/C-0000000000").status_code == 404
    finally:
        StationSettingsService().save(original)


def test_r3_combination_identity_ambiguity_review_exclusion_and_followups(tmp_path):
    station = f'组合身份-{uuid4().hex}'
    original = activate(station)
    headers = {'X-Station': quote(station, safe='')}
    try:
        seed_station(tmp_path, station, [
            ('2026-07-01', [{'customer_id': '0001', 'phone': '00138', 'amount': 100}], 'confirmed'),
            ('2026-07-02', [{'customer_id': '0001', 'phone': '00139', 'amount': 200},
                            {'customer_id': 'missing', 'phone': '', 'amount': 50}], 'confirmed'),
        ])
        historical = client.get('/api/analytics/customers?cutoff=2026-07-01', headers=headers).json()
        assert len(historical['items']) == 1
        assert historical['items'][0]['phone'] == '00138'
        assert client.get('/api/analytics/customers', headers=headers).json()['items'] == []
        conflict = client.get('/api/analytics/customers/0001', headers=headers)
        assert conflict.status_code == 409
        identities = conflict.json()['detail']['candidates']
        assert len(identities) == 2
        assert len({item['customer_key'] for item in identities}) == 2
        pending = client.get('/api/customer-identities/pending', headers=headers).json()
        assert len(pending['orders']) == 1
        for identity in identities:
            key = identity['customer_key']
            payload = {'revision': 0, 'reason': '逐一核实手机号', 'identity_verified': True,
                       'manually_excluded': False, 'suspected_platform': False}
            assert client.put(f'/api/customer-identities/{key}/flags', headers=headers, json=payload).status_code == 200
            assert client.put(f'/api/customer-identities/{key}/flags', headers=headers, json=payload).status_code == 409
            response = client.post(f'/api/analytics/customers/{key}/followups', headers=headers,
                                   json={'action_type': 'followup', 'note': identity['phone']})
            assert response.status_code == 200, response.text
            assert [row['note'] for row in response.json()['items']] == [identity['phone']]
        customers = client.get('/api/analytics/customers', headers=headers).json()['items']
        assert {item['customer_key'] for item in customers} == {item['customer_key'] for item in identities}
        assert sorted(item['fuel_paid_amount'] for item in customers) == [100, 200]
        key = identities[0]['customer_key']
        detail = client.get(f'/api/analytics/customers/{key}', headers=headers)
        assert detail.status_code == 200, detail.text
        assert detail.json()['customer_id'] == '0001'
        assert detail.json()['customer_key'] == key
        assert len(detail.json()['followups']) == 1
        assert client.get('/api/analytics/customers/0001', headers=headers).status_code == 409
        assert client.put(f'/api/customer-identities/{key}/flags', headers=headers, json={
            'revision': 1, 'reason': '人工排除测试', 'identity_verified': True,
            'manually_excluded': True, 'suspected_platform': False}).status_code == 200
        assert len(client.get('/api/analytics/customers', headers=headers).json()['items']) == 1
        with database.connect() as connection:
            assert connection.execute('SELECT COUNT(*) FROM order_records r JOIN business_days d '
                                      'ON d.id=r.business_day_id WHERE d.station_name=?', (station,)).fetchone()[0] == 3
    finally:
        StationSettingsService().save(original)
