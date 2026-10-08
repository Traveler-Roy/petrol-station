"""F07：补录接口的服务端字段校验。

审查复现：`price_detail` 单价 `bad`、销量 -10、车流 1.5 均返回 200 并落库。
本文件验证非法值不落库、返回具体字段错误，合法值正常保存。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from petrol_station_app import paths
from petrol_station_app.business_date_policy import BusinessDatePolicy
from petrol_station_app.app import app
from petrol_station_app.manual_supplement_service import _canonicalize_price_detail_data
from petrol_station_app.manual_supplement_query_service import ManualSupplementQueryService

from station_client import StationAwareTestClient


@pytest.fixture(autouse=True)
def fixture_business_clock(monkeypatch, tmp_path):
    monkeypatch.setenv("PETROL_STATION_HOME", str(tmp_path / "application"))
    monkeypatch.setattr(
        BusinessDatePolicy, "__init__",
        lambda self, today=None: setattr(
            self, "today", today or (lambda: date(2026, 6, 26))
        ),
    )


client = StationAwareTestClient(app)
FIXTURES = Path(__file__).parent / "fixtures"
XLSX_MIME = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
DATE = "2026-06-25"
DEFAULT_STATION = "盈曦建北加油站"
PRICE_URL = f"/api/business-days/{DATE}/supplements/price_detail"
RETURN_URL = f"/api/business-days/{DATE}/supplements/return_oil"


def _import_orders() -> None:
    with (FIXTURES / "order_details.xlsx").open("rb") as stream:
        imported = client.post("/api/orders/import", files=[("files", ("order_details.xlsx", stream, XLSX_MIME))])
    assert imported.status_code == 200


def _row(**overrides) -> dict:
    row = {"oil": "92#", "unit_price": 7.5, "today_volume": 10, "previous_volume": 8, "traffic_count": 3, "cumulative_tons": 1.2}
    row.update(overrides)
    return row


def test_price_detail_canonicalization_keeps_only_supported_fields():
    normalized = _canonicalize_price_detail_data(
        {"rows": [_row(cumulative_tons=999, unknown_client_field="discarded")], "unknown_top_level": True}
    )

    assert normalized == {
        "rows": [{
            "oil": "92#",
            "unit_price": 7.5,
            "today_volume": 10.0,
            "traffic_count": 3,
            "previous_volume": 8.0,
        }]
    }


@pytest.mark.parametrize(
    "overrides",
    [
        {"unit_price": "bad"},
        {"unit_price": -1},
        {"today_volume": -10},
        {"traffic_count": 1.5},
        {"oil": "柴油#"},
    ],
)
def test_invalid_price_detail_is_rejected_and_not_persisted(tmp_path, monkeypatch, overrides):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    _import_orders()
    response = client.put(PRICE_URL, json={"data": {"rows": [_row(**overrides)]}})
    assert response.status_code == 400, response.text
    detail = response.json()["detail"]
    assert isinstance(detail, str) and detail, "必须返回具体字段错误"
    saved = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, DATE)
    assert "price_detail" not in saved, "非法值不得落库"


def test_non_finite_number_is_rejected(tmp_path, monkeypatch):
    """NaN/Infinity 经原始 JSON（Python 解析器允许）也必须被拒绝。"""
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    _import_orders()
    body = '{"data": {"rows": [{"oil": "92#", "unit_price": NaN, "today_volume": 1, "traffic_count": 1}]}}'
    response = client.put(PRICE_URL, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 400
    assert "price_detail" not in ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, DATE)


def test_valid_price_detail_is_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    _import_orders()
    response = client.put(PRICE_URL, json={"data": {"rows": [_row()]}})
    assert response.status_code == 200, response.text
    saved = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, DATE)
    assert saved["price_detail"]["data"]["rows"][0]["traffic_count"] == 3
    assert saved["price_detail"]["data"]["rows"][0]["unit_price"] == 7.5
    assert "cumulative_tons" not in saved["price_detail"]["data"]["rows"][0]


def test_return_oil_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(paths, "runtime_dir", lambda: Path(tmp_path) / "runtime")
    invalid = client.put(RETURN_URL, json={"data": {"rows": [{"oil": "92#", "liters": -1}]}})
    assert invalid.status_code == 400
    assert "回罐升数" in invalid.json()["detail"]

    negative_cash = client.put(RETURN_URL, json={"data": {"rows": [{"oil": "92#", "liters": 1}], "cash_actual": -5}})
    assert negative_cash.status_code == 400

    valid = client.put(RETURN_URL, json={"data": {"rows": [{"oil": "92#", "liters": 1.5}], "cash_actual": 100}})
    assert valid.status_code == 200
    saved = ManualSupplementQueryService().supplements_for_business_day(DEFAULT_STATION, DATE)
    assert saved["return_oil"]["data"]["rows"][0]["liters"] == 1.5
