"""Explainable RFM customer intelligence built from incremental daily facts.

Personal customers are assigned to one and only one station-relative RFM
segment. Suspected platform/shared accounts remain in revenue statistics but
are excluded before RFM scoring so their traffic cannot distort the personal
customer distribution.
"""

from __future__ import annotations

from collections import Counter
from datetime import date
import math
from statistics import median
from typing import Any


RFM_SEGMENTS = (
    {"key": "core", "label": "核心客户", "rule": "近期活跃，消费频率和金额均处于较高水平"},
    {"key": "important_keep", "label": "重要保持客户", "rule": "消费频率和金额较高，但近期活跃度较低"},
    {"key": "important_develop", "label": "重要发展客户", "rule": "近期活跃且金额较高，消费频率仍有提升空间"},
    {"key": "potential", "label": "潜力客户", "rule": "近期活跃，消费频率和金额已达到中上水平"},
    {"key": "dormant", "label": "沉睡客户", "rule": "近期活跃度较低，但历史频率或金额仍有价值"},
    {"key": "low_frequency_low_value", "label": "低频低价值客户", "rule": "消费频率和金额目前均处于较低水平"},
    {"key": "general", "label": "一般客户", "rule": "尚未命中其他 RFM 分层规则"},
)
RFM_SEGMENT_LABELS = {item["key"]: item["label"] for item in RFM_SEGMENTS}
FACT_TAG_LABELS = {
    "recent_first_visit": "最近首次到站",
    "large_single_order": "单次大额",
    "repeat_across_days": "跨业务日复购",
    "high_frequency": "高频消费",
    "high_value": "高金额贡献",
    "profile_complete": "资料完整",
    "profile_incomplete": "资料待补全",
}
ACTION_LIST_LIMIT = 10
ACTION_DEFINITIONS = (
    {
        "key": "repurchase",
        "label": "可促进复购",
        "goal": "从近期首次到站客户中，找出最值得促进二次到站的人。",
        "rule": "最近 7 个业务日首次到站、尚未跨日复购，且单次金额位于一次到站客户前 20% 或 M 分达到 4–5。",
        "suggested_action": "近期做一次二次到站触达",
    },
    {
        "key": "maintain",
        "label": "值得重点维护",
        "goal": "找到已经形成跨日复购、贡献较高且近期仍活跃的客户。",
        "rule": "至少跨 2 个业务日消费，最近 7 个业务日仍有消费，且 F、M 均达到 4–5 分。",
        "suggested_action": "保持服务与优惠，不必高频打扰",
    },
    {
        "key": "churn",
        "label": "可能正在流失",
        "goal": "在历史数据足够连续时，识别明显超过个人到站周期的高价值客户。",
        "rule": "至少 30 个业务日、42 天跨度和 70% 日期覆盖率；客户需有稳定历史且明显超过个人到站容忍线。",
        "suggested_action": "核对客户状态，必要时进行一次挽回触达",
    },
)
ACTION_DEFINITION_INDEX = {item["key"]: item for item in ACTION_DEFINITIONS}


def classify_rfm(r: int, f: int, m: int) -> str:
    """Return the sole primary RFM segment for a 1–5 score triplet."""
    if r >= 4 and f >= 4 and m >= 4:
        return "core"
    if r <= 2 and f >= 4 and m >= 4:
        return "important_keep"
    if r >= 4 and m >= 4 and f <= 3:
        return "important_develop"
    if r >= 4 and f >= 3 and m >= 3:
        return "potential"
    if r <= 2 and (f >= 3 or m >= 3):
        return "dormant"
    if f <= 2 and m <= 2:
        return "low_frequency_low_value"
    return "general"


def _round(value: float) -> float:
    return round(float(value), 2)


def _percentile(values: list[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(float(value) for value in values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * min(1.0, max(0.0, fraction))
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


def _quintile_scores(values: list[float], higher_is_better: bool = True) -> dict[float, int]:
    """Precompute the same tie-aware scores in O(n + u log u), for u unique values."""
    counts = Counter(values)
    if len(counts) <= 1:
        return {value: 3 for value in counts}
    scores = {}
    lower = 0
    total = len(values)
    for value, equal in sorted(counts.items()):
        percentile = (lower + (equal + 1) / 2) / total
        score = max(1, min(5, int(math.ceil(percentile * 5))))
        scores[value] = score if higher_is_better else 6 - score
        lower += equal
    return scores

def _latest_identity(rows: list[dict[str, Any]]) -> dict[str, str]:
    latest = max(rows, key=lambda item: (str(item.get("last_payment_time", "")), str(item["business_date"])))
    return {
        "phone": str(latest.get("latest_phone") or ""),
        "card": str(latest.get("latest_card") or ""),
        "plate": str(latest.get("latest_plate") or ""),
    }


def _sample_quality(business_days: int, natural_span_days: int) -> tuple[str, str]:
    if business_days <= 7:
        return "limited", f"当前仅覆盖 {business_days} 个有订单业务日，短期机会可供跟进，长期流失暂不判断。"
    if business_days < 30:
        return "growing", f"当前覆盖 {business_days} 个有订单业务日，短期机会持续更新，长期判断仍在积累样本。"
    return "stable", f"当前覆盖 {business_days} 个有订单业务日，客户行动判断样本相对稳定。"


def build_customer_intelligence(daily_metrics: list[dict[str, Any]], cutoff: str | None = None) -> dict[str, Any]:
    """Build mutually exclusive RFM segments from customer-day metrics."""
    rows = [row for row in daily_metrics if not cutoff or str(row["business_date"]) <= cutoff]
    dates = sorted({str(row["business_date"]) for row in rows})
    parsed_dates = {value: date.fromisoformat(value) for value in dates}
    customers: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        if row.get("manually_excluded") or row.get("identity_status") == "pending_review":
            continue
        customer_id = str(row.get("customer_key") or row.get("customer_id") or "").strip()
        if customer_id:
            customers.setdefault(customer_id, []).append(row)

    base: list[dict[str, Any]] = []
    for customer_id, entries in customers.items():
        active_dates = sorted(parsed_dates[str(item["business_date"])] for item in entries)
        paid = sum(float(item.get("paid_amount") or 0) for item in entries)
        orders = sum(int(item.get("order_count") or 0) for item in entries)
        identity = _latest_identity(entries)
        base.append(
            {
                "customer_id": customer_id,
                "display_customer_id": entries[0]["customer_id"],
                "suspected_platform": any(item.get("suspected_platform") for item in entries),
                "platform_reason": next((item.get("platform_reason") for item in entries if item.get("platform_reason")), ""),
                "active_days": len(active_dates),
                "orders": orders,
                "fuel_paid_amount": _round(paid),
                "volume_liters": _round(sum(float(item.get("volume_liters") or 0) for item in entries)),
                "max_order_amount": _round(max(float(item.get("max_order_amount") or 0) for item in entries)),
                "last_business_date": max(str(item["business_date"]) for item in entries),
                "first_business_date": min(str(item["business_date"]) for item in entries),
                "last_active_date": max(active_dates),
                "daily_orders": [int(item.get("order_count") or 0) for item in entries],
                "active_dates": active_dates,
                "identity": identity,
                "identity_counts": {
                    "phone": max([int(item.get("phone_count") or 0) for item in entries] + [1 if identity["phone"] else 0]),
                    "card": max([int(item.get("card_count") or 0) for item in entries] + [1 if identity["card"] else 0]),
                    "plate": max([int(item.get("plate_count") or 0) for item in entries] + [1 if identity["plate"] else 0]),
                },
            }
        )

    all_daily_orders = [count for item in base for count in item["daily_orders"]]
    daily_baseline = _percentile(all_daily_orders, 0.25)
    platform_threshold = max(8, int(math.ceil(daily_baseline * 4)))
    for item in base:
        max_daily_orders = max(item["daily_orders"], default=0)
        velocity = item["orders"] / max(item["active_days"], 1)
        high_volume_days = sum(count >= platform_threshold for count in item["daily_orders"])
        signals = []
        if item.get("platform_reason"):
            signals.append(item["platform_reason"])
        if max_daily_orders >= platform_threshold:
            signals.append(f"最高 {max_daily_orders} 单/日 ≥ 识别阈值 {platform_threshold} 单/日")
        if velocity >= platform_threshold * 0.75:
            signals.append(f"平均 {velocity:.1f} 单/活跃日，明显高于普通个人消费节奏")
        if high_volume_days >= 2:
            signals.append(f"有 {high_volume_days} 个业务日达到高单量阈值")
        identity_counts = item["identity_counts"]
        if max(identity_counts.values(), default=0) >= 5:
            signals.append("同一编号关联多组身份资料，建议人工复核")
        item.update(
            {
                "max_daily_orders": max_daily_orders,
                "orders_per_active_day": _round(velocity),
                "is_platform": bool(item.get("suspected_platform")) or max_daily_orders >= platform_threshold,
                "platform_signals": signals,
            }
        )

    personal = [item for item in base if not item["is_platform"]]
    platforms = [item for item in base if item["is_platform"]]
    current_date = parsed_dates[dates[-1]] if dates else None
    natural_span_days = (parsed_dates[dates[-1]] - parsed_dates[dates[0]]).days + 1 if dates else 0
    paid_values = [item["fuel_paid_amount"] for item in personal]
    frequency_values = [item["orders"] for item in personal]
    recency_values = [(current_date - item["last_active_date"]).days for item in personal] if current_date else []
    one_time_amounts = [item["max_order_amount"] for item in personal if item["active_days"] == 1]
    large_single_cutoff = _percentile(one_time_amounts, 0.80)
    high_frequency_cutoff = _percentile(frequency_values, 0.80)
    high_value_cutoff = _percentile(paid_values, 0.80)

    recency_scores = _quintile_scores(recency_values, higher_is_better=False)
    frequency_scores = _quintile_scores(frequency_values)
    monetary_scores = _quintile_scores(paid_values)
    for item in personal:
        recency = (current_date - item["last_active_date"]).days if current_date else 0
        r_score = recency_scores.get(recency, 3)
        f_score = frequency_scores[item["orders"]]
        m_score = monetary_scores[item["fuel_paid_amount"]]
        segment = classify_rfm(r_score, f_score, m_score)
        tags: list[str] = []
        if item["active_days"] == 1 and recency <= 7:
            tags.append("recent_first_visit")
        if item["active_days"] == 1 and item["max_order_amount"] >= large_single_cutoff:
            tags.append("large_single_order")
        if item["active_days"] >= 2:
            tags.append("repeat_across_days")
        if item["orders"] >= high_frequency_cutoff:
            tags.append("high_frequency")
        if item["fuel_paid_amount"] >= high_value_cutoff:
            tags.append("high_value")
        if all(item["identity"].values()):
            tags.append("profile_complete")
        else:
            tags.append("profile_incomplete")
        gaps = [(right - left).days for left, right in zip(item["active_dates"], item["active_dates"][1:])]
        expected_gap = median(gaps) if gaps else 0.0
        gap_mad = median([abs(gap - expected_gap) for gap in gaps]) if gaps else 0.0
        overdue_after = max(7.0, expected_gap * 1.5, expected_gap + 2 * gap_mad) if len(gaps) >= 2 else 0.0
        item.update(
            {
                "recency_days": recency,
                "rfm": {"r": r_score, "f": f_score, "m": m_score, "code": f"R{r_score} F{f_score} M{m_score}"},
                "rfm_segment": segment,
                "rfm_segment_label": RFM_SEGMENT_LABELS[segment],
                "rfm_reason": (
                    f"R{r_score}：距截止日 {recency} 天；F{f_score}：累计 {item['orders']} 笔；"
                    f"M{m_score}：累计实收 {item['fuel_paid_amount']:.2f} 元"
                ),
                "fact_tags": tags,
                "priority": round((r_score * 0.4 + f_score * 0.3 + m_score * 0.3) * 20, 2),
                "expected_gap_days": _round(expected_gap),
                "overdue_after_days": _round(overdue_after),
                "overdue_days": _round(max(0.0, recency - overdue_after)) if overdue_after else 0.0,
                "action_type": "",
                "action_label": "",
                "action_reason": "",
                "suggested_action": "",
                "action_priority": 0.0,
            }
        )

    action_window_dates = dates[-7:]
    action_window = set(action_window_dates)
    date_coverage_rate = len(dates) / natural_span_days if natural_span_days else 0.0
    churn_available = len(dates) >= 30 and natural_span_days >= 42 and date_coverage_rate >= 0.70
    action_candidates: dict[str, list[dict[str, Any]]] = {item["key"]: [] for item in ACTION_DEFINITIONS}

    if churn_available:
        for item in personal:
            rfm = item["rfm"]
            if (
                item["active_days"] >= 3
                and (rfm["f"] >= 4 or rfm["m"] >= 4)
                and item["overdue_after_days"]
                and item["recency_days"] > item["overdue_after_days"]
                and item["last_business_date"] not in action_window
            ):
                item.update(
                    {
                        "action_type": "churn",
                        "action_label": ACTION_DEFINITION_INDEX["churn"]["label"],
                        "action_reason": (
                            f"过去通常每 {item['expected_gap_days']:.1f} 天到站一次，现已 {item['recency_days']} 天未到站，"
                            f"超过个人容忍线 {item['overdue_after_days']:.1f} 天；历史累计实收 {item['fuel_paid_amount']:.2f} 元。"
                        ),
                        "suggested_action": ACTION_DEFINITION_INDEX["churn"]["suggested_action"],
                        "action_priority": _round(item["overdue_days"] * (rfm["f"] + rfm["m"]) * 10 + item["fuel_paid_amount"] / 100),
                    }
                )
                action_candidates["churn"].append(item)

    for item in personal:
        if item["action_type"] == "churn":
            continue
        rfm = item["rfm"]
        if item["active_days"] >= 2 and item["last_business_date"] in action_window and rfm["f"] >= 4 and rfm["m"] >= 4:
            item.update(
                {
                    "action_type": "maintain",
                    "action_label": ACTION_DEFINITION_INDEX["maintain"]["label"],
                    "action_reason": (
                        f"已跨 {item['active_days']} 个业务日复购，共 {item['orders']} 笔、累计实收 {item['fuel_paid_amount']:.2f} 元，"
                        f"F{rfm['f']} / M{rfm['m']}，最近一次消费在 {item['last_business_date']}。"
                    ),
                    "suggested_action": ACTION_DEFINITION_INDEX["maintain"]["suggested_action"],
                    "action_priority": _round(item["active_days"] * 1000 + item["orders"] * 100 + item["priority"] * 10 + item["fuel_paid_amount"] / 100),
                }
            )
            action_candidates["maintain"].append(item)
            continue
        has_contact = any(item["identity"].values())
        if (
            item["active_days"] == 1
            and item["first_business_date"] in action_window
            and item["first_business_date"] != (dates[-1] if dates else "")
            and (item["max_order_amount"] >= large_single_cutoff or rfm["m"] >= 4)
        ):
            item.update(
                {
                    "action_type": "repurchase",
                    "action_label": ACTION_DEFINITION_INDEX["repurchase"]["label"],
                    "action_reason": (
                        f"{item['first_business_date']} 首次到站，单次实收 {item['max_order_amount']:.2f} 元，"
                        f"M{rfm['m']}，尚未跨业务日复购。"
                    ),
                    "suggested_action": ACTION_DEFINITION_INDEX["repurchase"]["suggested_action"],
                    "action_priority": _round((100000 if has_contact else 0) + rfm["m"] * 10000 + item["max_order_amount"] * 10 - item["recency_days"]),
                }
            )
            action_candidates["repurchase"].append(item)

    for key, candidates in action_candidates.items():
        candidates.sort(key=lambda item: (item["action_priority"], item["fuel_paid_amount"], item["customer_id"]), reverse=True)

    grouped: dict[str, list[dict[str, Any]]] = {item["key"]: [] for item in RFM_SEGMENTS}
    for item in personal:
        grouped[item["rfm_segment"]].append(item)
    for items in grouped.values():
        items.sort(key=lambda item: (item["priority"], item["fuel_paid_amount"], item["customer_id"]), reverse=True)

    def public(item: dict[str, Any]) -> dict[str, Any]:
        return {
            "customer_id": item["display_customer_id"],
            "customer_key": item["customer_id"],
            "identity_status": "identified",
            "exclusion_reason": "",
            "phone": item["identity"]["phone"],
            "card": item["identity"]["card"],
            "plate": item["identity"]["plate"],
            "active_days": item["active_days"],
            "orders": item["orders"],
            "fuel_paid_amount": item["fuel_paid_amount"],
            "volume_liters": item["volume_liters"],
            "max_order_amount": item["max_order_amount"],
            "first_business_date": item["first_business_date"],
            "last_business_date": item["last_business_date"],
            "recency_days": item["recency_days"],
            "rfm": item["rfm"],
            "rfm_segment": item["rfm_segment"],
            "rfm_segment_label": item["rfm_segment_label"],
            "rfm_reason": item["rfm_reason"],
            "fact_tags": list(item["fact_tags"]),
            "fact_tag_labels": [FACT_TAG_LABELS[tag] for tag in item["fact_tags"]],
            "priority": item["priority"],
            "action_type": item["action_type"],
            "action_label": item["action_label"],
            "action_reason": item["action_reason"],
            "suggested_action": item["suggested_action"],
            "action_priority": item["action_priority"],
            "expected_gap_days": item["expected_gap_days"],
            "overdue_after_days": item["overdue_after_days"],
            "overdue_days": item["overdue_days"],
        }

    sample_level, sample_message = _sample_quality(len(dates), natural_span_days)
    churn_unavailable_reason = ""
    if not churn_available:
        churn_unavailable_reason = (
            f"暂不可判断。流失识别需要至少 30 个业务日、42 天自然跨度且日期覆盖率达到 70%；"
            f"当前为 {len(dates)} 个业务日、{natural_span_days} 天跨度、覆盖率 {date_coverage_rate * 100:.1f}%。"
        )
    action_summary = {}
    for definition in ACTION_DEFINITIONS:
        key = definition["key"]
        available = key != "churn" or churn_available
        candidates = action_candidates[key] if available else []
        action_summary[key] = {
            "label": definition["label"],
            "goal": definition["goal"],
            "rule": definition["rule"],
            "suggested_action": definition["suggested_action"],
            "available": available,
            "candidate_count": len(candidates),
            "recommended_count": min(len(candidates), ACTION_LIST_LIMIT),
            "message": "" if available else churn_unavailable_reason,
        }
    segments = {
        definition["key"]: {
            "label": definition["label"],
            "count": len(grouped[definition["key"]]),
            "available": bool(personal),
            "rule": definition["rule"],
        }
        for definition in RFM_SEGMENTS
    }
    platform_rows = [
        {
            "customer_id": item["display_customer_id"],
            "customer_key": item["customer_id"],
            "identity_status": "identified",
            "exclusion_reason": "",
            "phone": item["identity"]["phone"],
            "card": item["identity"]["card"],
            "plate": item["identity"]["plate"],
            "orders": item["orders"],
            "fuel_paid_amount": item["fuel_paid_amount"],
            "volume_liters": item["volume_liters"],
            "active_days": item["active_days"],
            "first_business_date": item["first_business_date"],
            "last_business_date": item["last_business_date"],
            "max_daily_orders": item["max_daily_orders"],
            "orders_per_active_day": item["orders_per_active_day"],
            "signals": list(item["platform_signals"]),
            "reason": "；".join(item["platform_signals"]),
            "account_type": "platform",
        }
        for item in sorted(platforms, key=lambda value: (value["max_daily_orders"], value["orders"]), reverse=True)
    ]
    return {
        "model": {
            "version": "customer-intelligence-v5-actions",
            "business_day_count": len(dates),
            "natural_span_days": natural_span_days,
            "missing_calendar_days": max(0, natural_span_days - len(dates)),
            "date_coverage_rate": round(date_coverage_rate, 4),
            "action_window_business_days": len(action_window_dates),
            "action_window_from": action_window_dates[0] if action_window_dates else "",
            "action_window_to": action_window_dates[-1] if action_window_dates else "",
            "action_list_limit": ACTION_LIST_LIMIT,
            "churn_available": churn_available,
            "analysis_from": dates[0] if dates else "",
            "analysis_to": dates[-1] if dates else "",
            "personal_customer_count": len(personal),
            "platform_account_count": len(platforms),
            "platform_daily_order_threshold": platform_threshold,
            "sample_level": sample_level,
            "sample_message": sample_message,
        },
        "segments": segments,
        "fact_tags": FACT_TAG_LABELS,
        "action_summary": action_summary,
        "action_lists": {
            key: [public(item) for item in values[:ACTION_LIST_LIMIT]]
            for key, values in action_candidates.items()
        },
        "customers": {key: [public(item) for item in values] for key, values in grouped.items()},
        "platform_accounts": platform_rows,
        "customer_index": {item["customer_id"]: public(item) for item in personal},
        "platform_index": {item["customer_key"]: item for item in platform_rows},
    }
