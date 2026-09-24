from __future__ import annotations

import pytest

from petrol_station_app.customer_application_service import (
    CustomerApplicationError,
    CustomerApplicationService,
)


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
