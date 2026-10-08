from __future__ import annotations

from station_client import provision_station, StationAwareTestClient
from datetime import date
import pytest
from petrol_station_app.business_date_policy import BusinessDatePolicy

import io
from pathlib import Path
from uuid import uuid4
from urllib.parse import quote

import pandas as pd
from fastapi.testclient import TestClient

from petrol_station_app.app import app
from petrol_station_app.station_settings_service import StationSettingsService


FIXTURES = Path(__file__).parent / "fixtures"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path, request):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    fixture_today = date(2026, 8, 6) if "order_batch" in request.node.name else date(2026, 6, 26)
    monkeypatch.setattr(BusinessDatePolicy, "__init__", lambda self, today=None: setattr(self, "today", today or (lambda: fixture_today)))


def _order_bytes(times: list[str]) -> bytes:
    fuel = pd.DataFrame([
        {
            "订单号": f"F-{index}-{payment_time}", "支付时间": payment_time,
            "支付方式": "微信", "应付金额": 10, "实付金额": 10,
            "订单状态": "已支付", "枪号": 1, "油号": "92#", "油量(升)": 2,
        }
        for index, payment_time in enumerate(times)
    ])
    target = io.BytesIO()
    with pd.ExcelWriter(target, engine="openpyxl") as writer:
        fuel.to_excel(writer, sheet_name="油品", index=False)
        pd.DataFrame(columns=["订单号", "支付时间", "支付方式", "应付金额", "实付金额"]).to_excel(
            writer, sheet_name="加油卡充值", index=False,
        )
    return target.getvalue()


def test_order_batch_keeps_valid_file_when_another_needs_business_date():
    station = f"订单部分失败-{uuid4().hex}"
    provision_station(station)
    response = StationAwareTestClient(app).post(
        "/api/orders/import", data={"station": station},
        files=[
            ("files", ("需选日期.xlsx", _order_bytes(["2026-08-05 07:00:00", "2026-08-05 10:00:00"]), XLSX)),
            ("files", ("有效.xlsx", _order_bytes(["2026-08-06 10:00:00"]), XLSX)),
        ],
    )
    assert response.status_code == 200
    by_name = {item["filename"]: item for item in response.json()["files"]}
    assert by_name["需选日期.xlsx"]["status"] == "needs_business_date"
    assert by_name["有效.xlsx"]["status"] == "imported"


def test_shift_batch_keeps_valid_file_when_another_is_invalid():
    station = f"班报部分失败-{uuid4().hex}"
    provision_station(station)
    response = StationAwareTestClient(app).post(
        "/api/shift-reports/import", data={"station": station},
        files=[
            ("files", ("损坏.xlsx", b"not an excel workbook", XLSX)),
            ("files", ("有效.xlsx", (FIXTURES / "shift_report_2026-06-25.xlsx").read_bytes(), XLSX)),
        ],
    )
    assert response.status_code == 200
    by_name = {item["filename"]: item for item in response.json()["files"]}
    assert by_name["损坏.xlsx"]["status"] == "invalid"
    assert by_name["有效.xlsx"]["status"] == "imported"


def test_reference_batch_keeps_valid_file_when_another_is_invalid():
    station = str(StationSettingsService().get()["active_station"])
    response = StationAwareTestClient(app).post(
        "/api/references/import", data={"business_date": "2026-06-25"},
        headers={"X-Station": quote(station)},
        files=[
            ("files", ("损坏.xls", b"not an excel workbook", "application/vnd.ms-excel")),
            ("files", ("有效.xls", (FIXTURES / "sales_daily.xls").read_bytes(), "application/vnd.ms-excel")),
        ],
    )
    assert response.status_code == 200
    by_name = {item["filename"]: item for item in response.json()["files"]}
    assert by_name["损坏.xls"]["status"] == "failed"
    assert by_name["有效.xls"]["status"] == "imported"
