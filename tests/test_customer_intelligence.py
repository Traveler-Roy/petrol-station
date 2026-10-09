import itertools

from petrol_station_app.customer_intelligence import (
    RFM_SEGMENTS,
    build_customer_intelligence,
    classify_rfm,
)


def metric(day, customer, orders=1, paid=100, maximum=None):
    return {
        "business_date": f"2026-07-{day:02d}",
        "customer_id": customer,
        "order_count": orders,
        "paid_amount": paid,
        "volume_liters": paid / 10,
        "max_order_amount": maximum if maximum is not None else paid,
        "last_payment_time": f"2026-07-{day:02d} 12:00:00",
        "latest_phone": f"13{day:09d}",
        "latest_card": f"CARD-{customer}",
        "latest_plate": "粤A12345",
    }


def test_rfm_rules_are_mutually_exclusive_and_cover_every_score_triplet():
    expected = {
        (5, 5, 5): "core",
        (2, 4, 4): "important_keep",
        (4, 3, 4): "important_develop",
        (4, 3, 3): "potential",
        (2, 3, 1): "dormant",
        (5, 2, 2): "low_frequency_low_value",
        (3, 4, 2): "general",
    }
    assert {scores: classify_rfm(*scores) for scores in expected} == expected
    keys = {item["key"] for item in RFM_SEGMENTS}
    assert {classify_rfm(*scores) for scores in itertools.product(range(1, 6), repeat=3)} <= keys


def test_platform_account_is_excluded_before_rfm_but_kept_with_signals():
    rows = []
    for day in range(1, 9):
        rows.extend([metric(day, "platform", orders=12, paid=1200), metric(day, f"normal-{day}", paid=100)])
    result = build_customer_intelligence(rows)
    assert result["model"]["platform_account_count"] == 1
    platform = result["platform_accounts"][0]
    assert platform["customer_id"] == "platform"
    assert platform["orders_per_active_day"] == 12
    assert platform["signals"]
    assert "platform" not in result["customer_index"]


def test_segments_cover_every_personal_customer_once():
    rows = []
    for day in range(1, 10):
        rows.append(metric(day, "frequent", paid=250))
        rows.append(metric(day, f"one-{day}", paid=50 + day))
    result = build_customer_intelligence(rows)
    grouped_ids = [item["customer_id"] for values in result["customers"].values() for item in values]
    assert len(grouped_ids) == result["model"]["personal_customer_count"]
    assert len(grouped_ids) == len(set(grouped_ids))
    assert sum(item["count"] for item in result["segments"].values()) == len(grouped_ids)
    assert set(result["customer_index"]) == set(grouped_ids)


def test_rfm_scores_are_station_relative_and_ties_stay_equal():
    rows = [metric(1, "same-a"), metric(1, "same-b")]
    result = build_customer_intelligence(rows)
    assert result["customer_index"]["same-a"]["rfm"] == result["customer_index"]["same-b"]["rfm"]
    assert result["customer_index"]["same-a"]["rfm"] == {"r": 3, "f": 3, "m": 3, "code": "R3 F3 M3"}


def test_sparse_samples_are_described_without_churn_language():
    result = build_customer_intelligence([metric(day, f"customer-{day}") for day in range(1, 8)])
    assert result["model"]["version"] == "customer-intelligence-v5-actions"
    assert result["model"]["sample_level"] == "limited"
    assert "长期流失暂不判断" in result["model"]["sample_message"]
    assert result["action_summary"]["churn"]["available"] is False
    assert "暂不可判断" in result["action_summary"]["churn"]["message"]


def test_action_lists_are_small_distinct_and_exclude_latest_day_newcomers():
    rows = []
    for customer in range(15):
        rows.append(metric(1 + customer % 5, f"prospect-{customer}", paid=500 + customer))
    rows.append(metric(7, "just-arrived", paid=9999))
    for day in range(1, 8):
        rows.append(metric(day, "loyal", paid=800))
    result = build_customer_intelligence(rows)
    assert len(result["action_lists"]["repurchase"]) <= 10
    assert len(result["action_lists"]["maintain"]) <= 10
    action_ids = [item["customer_id"] for values in result["action_lists"].values() for item in values]
    assert len(action_ids) == len(set(action_ids))
    assert "just-arrived" not in action_ids
    assert "loyal" in {item["customer_id"] for item in result["action_lists"]["maintain"]}


def test_platform_account_never_enters_an_action_list():
    rows = [metric(day, "platform", orders=20, paid=2000) for day in range(1, 8)]
    rows.extend(metric(day, f"person-{day}", paid=100 + day) for day in range(1, 8))
    result = build_customer_intelligence(rows)
    assert all(item["customer_id"] != "platform" for values in result["action_lists"].values() for item in values)


def test_fact_tags_do_not_change_the_primary_segment():
    rows = [metric(1, "complete", paid=500), {**metric(1, "incomplete", paid=500), "latest_plate": ""}]
    result = build_customer_intelligence(rows)
    complete = result["customer_index"]["complete"]
    incomplete = result["customer_index"]["incomplete"]
    assert complete["rfm_segment"] == incomplete["rfm_segment"]
    assert "profile_complete" in complete["fact_tags"]
    assert "profile_incomplete" in incomplete["fact_tags"]


def test_precomputed_quintiles_match_scalar_tie_and_rank_rules():
    import random
    from petrol_station_app.customer_intelligence import _quintile_scores
    import math

    def _quintile(value: float, values: list[float], higher_is_better: bool = True) -> int:
        """Return a stable 1–5 station-relative score, with ties kept neutral."""
        if not values or max(values) == min(values):
            return 3
        lower = sum(1 for item in values if item < value)
        equal = sum(1 for item in values if item == value)
        percentile = (lower + (equal + 1) / 2) / len(values)
        score = max(1, min(5, int(math.ceil(percentile * 5))))
        return score if higher_is_better else 6 - score

    randomizer = random.Random(20260928)
    samples = [[], [7], [7] * 10, list(range(101)),
               [randomizer.randrange(25) / 4 for _ in range(301)]]
    for values in samples:
        for higher in (False, True):
            result = _quintile_scores(values, higher)
            assert result == {value: _quintile(value, values, higher) for value in set(values)}
