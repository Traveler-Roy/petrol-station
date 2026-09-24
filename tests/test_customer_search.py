from __future__ import annotations

from urllib.parse import quote

import pytest
from starlette.requests import Request

from petrol_station_app.customer_application_service import (
    CustomerApplicationError,
    CustomerApplicationService,
)
from petrol_station_app.routers import context as station_context


class SearchQueries:
    def __init__(self):
        self.station_calls: list[str] = []
        self.customers = {
            "站点甲": {
                "C-001": {
                    "customer_id": "C-001",
                    "phone": "13800000002",
                    "card": "CARD-001",
                    "plate": "渝A12345",
                    "priority": 3,
                }
            },
            "站点乙": {
                "C-002": {
                    "customer_id": "C-002",
                    "phone": "13900000003",
                    "card": "CARD-002",
                    "plate": "川B54321",
                    "priority": 2,
                }
            },
        }

    @staticmethod
    def normalize_cutoff(cutoff):
        return cutoff

    def load_customer_intelligence(self, station_name, cutoff):
        self.station_calls.append(station_name)
        return {"customer_index": self.customers.get(station_name, {})}


@pytest.mark.parametrize("query", ["C-001", "13800000002", "CARD-001", "渝A12345"])
def test_customer_search_matches_all_supported_identifiers(query):
    queries = SearchQueries()
    result = CustomerApplicationService(queries).search("站点甲", query, None)

    assert result["query"] == query
    assert result["total"] == 1
    assert result["items"][0]["customer_id"] == "C-001"
    assert queries.station_calls == ["站点甲"]


def test_customer_search_handles_empty_and_no_match_without_crossing_station_scope():
    queries = SearchQueries()
    service = CustomerApplicationService(queries)

    with pytest.raises(CustomerApplicationError) as error:
        service.search("站点甲", "  ", None)
    assert error.value.status_code == 422

    missing = service.search("站点甲", "NO-MATCH", None)
    assert missing["items"] == []
    assert missing["total"] == 0

    other_station = service.search("站点乙", "CARD-001", None)
    assert other_station["items"] == []
    assert other_station["total"] == 0
    assert queries.station_calls == ["站点甲", "站点乙"]


def test_x_station_header_selects_the_request_station(monkeypatch):
    monkeypatch.setattr(
        station_context,
        "station_candidates",
        lambda: (["站点甲", "站点乙"], "站点乙"),
    )
    request = Request({
        "type": "http",
        "method": "GET",
        "path": "/api/analytics/customer-search",
        "headers": [(b"x-station", quote("站点甲", safe="").encode("ascii"))],
    })
    token = station_context.bind_request_station(request)
    try:
        assert station_context.active_station() == "站点甲"
    finally:
        station_context.reset_request_station(token)
