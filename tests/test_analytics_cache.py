from __future__ import annotations

from datetime import date
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.revision_service import RevisionService
from petrol_station_app import analytics_cache, database
from petrol_station_app.analytics_query_service import AnalyticsQueryService
from petrol_station_app.app import app
from petrol_station_app.manual_supplement_query_service import ManualSupplementWriteService
from petrol_station_app.models import OrderWorkbook
from petrol_station_app.order_import_workflow_service import OrderImportWorkflowService
from petrol_station_app.station_settings_service import StationSettingsService


client = TestClient(app)


@pytest.fixture(autouse=True)
def _clear_analytics_cache():
    analytics_cache.clear_cache()
    yield
    analytics_cache.clear_cache()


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
            "手机号": row.get("phone", "13812345678"),
        }

    fuel = pd.DataFrame([fuel_row(index, row) for index, row in enumerate(rows)])
    return OrderWorkbook(path=f"{day}.xlsx", fuel=fuel, recharge=pd.DataFrame(), store=pd.DataFrame(), sheet_names=[])


def seed(tmp_path, station: str, day_rows: list[tuple[str, list[dict], str]]) -> list[str]:
    StationSettingsService().ensure_station(station)
    batch_ids = []
    for index, (day, rows, status) in enumerate(day_rows):
        results = OrderImportWorkflowService().record(
            f"cache-{index}.xlsx", f"cache-{station}-{index}-{uuid4().hex}", tmp_path / f"{index}.xlsx",
            {day: workbook(day, rows)}, station,
        )
        batch_ids.append(results[0]["import_batch_id"])
        with database.connect() as connection:
            connection.execute(
                "UPDATE business_days SET status = ? WHERE station_name = ? AND business_date = ?",
                (status, station, day),
            )
    return batch_ids


def activate(station: str) -> dict:
    original = StationSettingsService().get()
    StationSettingsService().save({
        **original,
        "stations": list(dict.fromkeys([*original["stations"], station])),
        "active_station": station,
    })
    return original


def count_builds(monkeypatch) -> list:
    real_build = AnalyticsQueryService.build_v2
    calls = []

    def counted(self, *args, **kwargs):
        calls.append(1)
        return real_build(self, *args, **kwargs)

    monkeypatch.setattr(AnalyticsQueryService, "build_v2", counted)
    return calls


def test_repeated_requests_hit_cache_and_build_once(monkeypatch, tmp_path):
    station = f"缓存命中-{uuid4().hex}"
    original = activate(station)
    try:
        seed(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "A", "amount": 200}], "confirmed"),
        ])
        calls = count_builds(monkeypatch)
        for path in [
            "/api/analytics/overview",
            "/api/analytics/overview",
            "/api/analytics/customers?page=1",
            "/api/analytics/customers?page=1&page_size=10",
            "/api/analytics/customers?search=A",
        ]:
            assert client.get(path).status_code == 200
        assert len(calls) == 1
        overview = client.get("/api/analytics/overview").json()
        assert overview["recent_summary"]["fuel_paid_amount"] is None
        assert overview["recent_summary"]["completeness"]["complete"] is False
        assert overview["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 300
    finally:
        StationSettingsService().save(original)


def test_signature_changes_and_rebuilds_after_order_import_and_delete(monkeypatch, tmp_path):
    station = f"缓存失效-{uuid4().hex}"
    original = activate(station)
    try:
        seed(tmp_path, station, [("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed")])
        signature_before = analytics_cache.revision_signature(station)
        calls = count_builds(monkeypatch)
        assert client.get("/api/analytics/overview").status_code == 200
        assert len(calls) == 1

        # 新增导入批次：签名变化，下一次请求重建。
        batch_ids = seed(tmp_path, station, [("2026-07-02", [{"customer_id": "B", "amount": 300}], "confirmed")])
        assert analytics_cache.revision_signature(station) != signature_before
        overview = client.get("/api/analytics/overview")
        assert overview.status_code == 200
        assert len(calls) == 2
        assert overview.json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 400

        # 删除导入批次：签名再次变化并重建，数据回退。
        OrderImportWorkflowService().delete(batch_ids[0], station, reason='撤销测试新增订单批次',
            expected_revisions={'2026-07-02':RevisionService().object_revision(station,'2026-07-02','orders')})
        overview = client.get("/api/analytics/overview")
        assert len(calls) == 3
        assert overview.json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 100
    finally:
        StationSettingsService().save(original)


def test_signature_changes_on_business_day_status_flip(monkeypatch, tmp_path):
    station = f"缓存状态-{uuid4().hex}"
    original = activate(station)
    try:
        seed(tmp_path, station, [
            ("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "B", "amount": 9000}], "open"),
        ])
        signature_open = analytics_cache.revision_signature(station)
        calls = count_builds(monkeypatch)
        overview = client.get("/api/analytics/overview")
        assert overview.json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 9100
        assert len(calls) == 1

        # open → confirmed（直接 SQL，绕过 updated_at）：签名仍必须变化并触发重建。
        with database.connect() as connection:
            connection.execute(
                "UPDATE business_days SET status = 'confirmed' WHERE station_name = ? AND business_date = ?",
                (station, "2026-07-02"),
            )
        assert analytics_cache.revision_signature(station) != signature_open
        overview = client.get("/api/analytics/overview")
        assert len(calls) == 2
        assert overview.json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 9100
        assert overview.json()["temporary_observations"]["unconfirmed_day_count"] == 0
    finally:
        StationSettingsService().save(original)


def test_signature_changes_on_manual_supplement(tmp_path):
    station = f"缓存补录-{uuid4().hex}"
    seed(tmp_path, station, [("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed")])
    before = analytics_cache.revision_signature(station)
    ManualSupplementWriteService().save(
        "2026-07-01", "其他收入", {"金额": 50},
        recorded_by="测试员", reason="确认合成其他收入", station_name=station, expected_revision=0,
    )
    assert analytics_cache.revision_signature(station) != before


def test_station_and_cutoff_do_not_share_cache(monkeypatch, tmp_path):
    station_a = f"缓存站点甲-{uuid4().hex}"
    station_b = f"缓存站点乙-{uuid4().hex}"
    original = activate(station_a)
    try:
        seed(tmp_path, station_a, [
            ("2026-07-01", [{"customer_id": "A", "amount": 100}], "confirmed"),
            ("2026-07-02", [{"customer_id": "A", "amount": 200}], "confirmed"),
        ])
        seed(tmp_path, station_b, [("2026-07-01", [{"customer_id": "B", "amount": 80000}], "confirmed")])
        StationSettingsService().save({
            **StationSettingsService().get(),
            "stations": list(dict.fromkeys([*StationSettingsService().get()["stations"], station_b])),
        })
        calls = count_builds(monkeypatch)

        # 站点 A：两个不同 cutoff 各自构建一次。
        assert client.get("/api/analytics/overview").status_code == 200
        assert client.get("/api/analytics/overview?cutoff=2026-07-01").status_code == 200
        assert len(calls) == 2

        # 切到站点 B：独立构建，不复用 A 的结果。
        activate(station_b)
        overview_b = client.get("/api/analytics/overview")
        assert overview_b.json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 80000
        assert len(calls) == 3

        # 切回站点 A：两个 cutoff 的条目仍在缓存中，直接命中。
        activate(station_a)
        assert client.get("/api/analytics/overview").json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 300
        assert client.get("/api/analytics/overview?cutoff=2026-07-01").json()["order_finance_reference"]["recent_summary"]["fuel_paid_amount"] == 100
        assert len(calls) == 3
    finally:
        StationSettingsService().save(original)
