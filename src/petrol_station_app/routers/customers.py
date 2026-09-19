"""Customer intelligence, lookup, profiles, and follow-up APIs."""
from __future__ import annotations

from datetime import datetime
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from ..analytics_query_service import AnalyticsQueryService, V2_SEGMENTS, V2_SORT_KEYS
from ..customer_followup_service import CustomerFollowupService
from ..customer_metrics_service import CustomerMetricsService
from .context import active_station

router = APIRouter()
_queries = AnalyticsQueryService()

class CustomerFollowupRequest(BaseModel):
    action_type: str
    note: str = ""
    reminder_at: str = ""


def _parse_v2_cutoff(value: str | None) -> str | None:
    try:
        return _queries.normalize_cutoff(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="cutoff 必须是 YYYY-MM-DD 格式的有效日期。") from exc

@router.get("/api/analytics/customer-actions")
def analytics_customer_actions(
    action: str,
    cutoff: Optional[str] = None,
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    if action not in {"repurchase", "maintain", "churn"}:
        raise HTTPException(status_code=422, detail=f"未知客户行动类型：{action}")
    result = _queries.load_customer_intelligence(active_station(), requested)
    return {
        "action": action,
        "summary": result["action_summary"][action],
        "items": result["action_lists"][action],
        "model_summary": result["model"],
    }


@router.get("/api/analytics/customer-search")
def analytics_customer_search(
    q: str,
    cutoff: Optional[str] = None,
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    needle = q.strip().lower()
    if not needle:
        raise HTTPException(status_code=422, detail="请输入客户编号、手机号、卡号或车牌。")
    result = _queries.load_customer_intelligence(active_station(), requested)
    personal = list(result["customer_index"].values())
    matched = [
        customer for customer in personal
        if any(needle in str(customer.get(field, "")).lower() for field in ("customer_id", "phone", "card", "plate"))
    ]
    matched.sort(
        key=lambda customer: (
            0 if customer["customer_id"].lower() == needle else 1,
            -customer["priority"],
            customer["customer_id"],
        )
    )
    return {"query": q.strip(), "items": matched[:20], "total": len(matched), "limit": 20}


@router.get("/api/analytics/customers")
def analytics_v2_customers(
    cutoff: Optional[str] = None,
    segment: Optional[str] = None,
    tag: Optional[str] = None,
    action: Optional[str] = None,
    followup_state: Optional[str] = None,
    account_type: str = "personal",
    search: Optional[str] = None,
    sort_by: str = "rfm_score",
    sort_order: str = "desc",
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    if segment is not None and segment not in V2_SEGMENTS:
        raise HTTPException(status_code=422, detail=f"未知客户分层：{segment}")
    if account_type not in {"personal", "platform"}:
        raise HTTPException(status_code=422, detail="account_type 仅支持 personal/platform。")
    if account_type == "platform" and segment is not None:
        raise HTTPException(status_code=422, detail="疑似平台账户不参与 RFM 分层。")
    if sort_by not in V2_SORT_KEYS:
        raise HTTPException(status_code=422, detail=f"不支持的排序字段：{sort_by}")
    if sort_order not in {"asc", "desc"}:
        raise HTTPException(status_code=422, detail="sort_order 仅支持 asc/desc。")
    result = _queries.load_customer_intelligence(active_station(), requested)
    if tag is not None and tag not in result["fact_tags"]:
        raise HTTPException(status_code=422, detail=f"未知事实标签：{tag}")
    if action is not None and action not in {"repurchase", "maintain", "churn"}:
        raise HTTPException(status_code=422, detail=f"未知客户行动类型：{action}")
    if followup_state is not None and followup_state not in {"untracked", "followup", "reminder", "postpone"}:
        raise HTTPException(status_code=422, detail=f"未知跟进状态：{followup_state}")
    if account_type == "platform":
        customers = [dict(customer) for customer in result["platform_accounts"]]
    elif segment is not None:
        customers = [dict(customer) for customer in result["customers"].get(segment, [])]
    else:
        customers = [dict(customer) for customer in result["customer_index"].values()]
    if tag:
        customers = [customer for customer in customers if tag in customer.get("fact_tags", [])]
    if action:
        customers = [customer for customer in customers if customer.get("action_type") == action]
    if search:
        needle = search.strip().lower()
        customers = [
            customer for customer in customers
            if any(needle in str(customer.get(field, "")).lower() for field in ("customer_id", "phone", "card", "plate"))
        ]

    station = active_station()
    followup_states = CustomerFollowupService().latest_by_customer(station)
    analysis_to = requested or result["model"].get("analysis_to") or ""
    ninety_day_from = None
    try:
        ninety_day_from = datetime.fromisoformat(analysis_to).date().toordinal() - 89
    except (TypeError, ValueError):
        pass
    ninety_day_metrics: dict[str, dict[str, float]] = {}
    if ninety_day_from is not None:
        for row in CustomerMetricsService().daily_metrics(station, analysis_to):
            try:
                if datetime.fromisoformat(str(row.get("business_date") or "")).date().toordinal() < ninety_day_from:
                    continue
            except ValueError:
                continue
            customer_id = str(row.get("customer_id") or "")
            aggregate = ninety_day_metrics.setdefault(customer_id, {"orders": 0.0, "amount": 0.0})
            aggregate["orders"] += float(row.get("order_count") or 0)
            aggregate["amount"] += float(row.get("paid_amount") or 0)
    for customer in customers:
        latest_followup = followup_states.get(str(customer["customer_id"]))
        customer["followup_state"] = latest_followup.get("action_type") if latest_followup else "untracked"
        customer["followup_updated_at"] = latest_followup.get("created_at", "") if latest_followup else ""
        recent = ninety_day_metrics.get(str(customer["customer_id"]), {})
        customer["orders_90d"] = int(recent.get("orders", 0))
        customer["amount_90d"] = round(float(recent.get("amount", 0)), 2)
    if followup_state:
        customers = [customer for customer in customers if customer.get("followup_state") == followup_state]

    sort_getters = {
        "rfm_score": lambda customer: customer.get("priority", customer.get("max_daily_orders", 0)),
        "r": lambda customer: customer.get("rfm", {}).get("r", 0),
        "f": lambda customer: customer.get("rfm", {}).get("f", 0),
        "m": lambda customer: customer.get("rfm", {}).get("m", 0),
        "amount": lambda customer: customer["fuel_paid_amount"],
        "orders": lambda customer: customer["orders"],
        "active_days": lambda customer: customer["active_days"],
        "last_business_date": lambda customer: customer["last_business_date"],
        "average_ticket": lambda customer: customer["fuel_paid_amount"] / max(customer["orders"], 1),
    }
    customers = sorted(
        customers,
        key=lambda customer: (sort_getters[sort_by](customer), customer["customer_id"]),
        reverse=sort_order == "desc",
    )
    total = len(customers)
    start = (page - 1) * page_size
    return {
        "items": customers[start : start + page_size],
        "total": total,
        "page": page,
        "page_size": page_size,
        "cutoff": requested or result["model"]["analysis_to"],
        "account_type": account_type,
        "selected_segment": segment,
        "selected_tag": tag,
        "selected_action": action,
        "selected_followup_state": followup_state,
        "model_summary": result["model"],
        "segments": result["segments"],
        "fact_tags": result["fact_tags"],
        "platform_account_count": result["model"]["platform_account_count"],
    }


@router.get("/api/analytics/customers/{customer_id:path}")
def analytics_v2_customer_detail(customer_id: str, cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _queries.load_v2(active_station(), requested)
    intelligence = _queries.load_customer_intelligence(active_station(), requested)
    customers = result["_customers"]
    target = next((customer for customer in customers if customer["business_id"] == customer_id), None)
    personal_profile = intelligence["customer_index"].get(customer_id)
    platform_profile = intelligence["platform_index"].get(customer_id)
    if target is None:
        raise HTTPException(status_code=404, detail="没有找到该客户。")

    links = []
    for other in customers:
        if other["business_id"] == target["business_id"]:
            continue
        signals = []
        if target["phones"] & other["phones"]:
            signals.append("phone")
        if target["cards"] & other["cards"]:
            signals.append("card")
        if target["plates"] & other["plates"]:
            signals.append("plate")
        if signals:
            links.append({"customer_id": other["business_id"], "signals": signals})

    recent_change = {
        "fuel_paid_amount": {
            "recent": target["recent_fuel_paid_amount"],
            "previous": target["previous_fuel_paid_amount"],
            "absolute_change": round(target["recent_fuel_paid_amount"] - target["previous_fuel_paid_amount"], 2),
            "relative_change": (
                None
                if target["previous_fuel_paid_amount"] == 0
                else round(
                    (target["recent_fuel_paid_amount"] - target["previous_fuel_paid_amount"])
                    / target["previous_fuel_paid_amount"],
                    4,
                )
            ),
        },
        "orders": {
            "recent": target["recent_orders"],
            "previous": target["previous_orders"],
            "absolute_change": target["recent_orders"] - target["previous_orders"],
            "relative_change": (
                None
                if target["previous_orders"] == 0
                else round((target["recent_orders"] - target["previous_orders"]) / target["previous_orders"], 4)
            ),
        },
    }
    profile = personal_profile or platform_profile or {}
    station = active_station()
    consumption_series = [
        {
            "business_date": str(row.get("business_date") or ""),
            "paid_amount": float(row.get("paid_amount") or 0),
            "order_count": int(row.get("order_count") or 0),
        }
        for row in CustomerMetricsService().daily_metrics(station, requested)
        if str(row.get("customer_id") or "") == customer_id
    ][-18:]
    followups = CustomerFollowupService().list_for_customer(station, customer_id)
    return {
        "customer_id": target["business_id"],
        "account_type": "platform" if platform_profile else "personal",
        "phone": target.get("latest_phone") or "",
        "card": target.get("latest_card") or "",
        "plate": target.get("latest_plate") or "",
        "active_days": target["active_days"],
        "orders": target["orders"],
        "fuel_paid_amount": target["fuel_paid_amount"],
        "volume_liters": target["volume_liters"],
        "average_ticket": target["average_ticket"],
        "average_volume_per_order": target["average_volume_per_order"],
        "first_business_date": target["first_business_date"],
        "last_business_date": target["last_business_date"],
        "favorite_oil": target["favorite_oil"],
        "favorite_payment": target["favorite_payment"],
        "common_time_range": target["common_time_range"],
        "discount_amount": target["discount_amount"],
        "discount_rate": target["discount_rate"],
        "recharge_signal": {"has_recharge": target["recharge_amount"] > 0, "recharge_amount": target["recharge_amount"]},
        "rfm_segment": profile.get("rfm_segment"),
        "rfm_segment_label": profile.get("rfm_segment_label", ""),
        "rfm": profile.get("rfm"),
        "rfm_reason": profile.get("rfm_reason", ""),
        "fact_tags": profile.get("fact_tags", []),
        "fact_tag_labels": profile.get("fact_tag_labels", []),
        "platform_signals": profile.get("signals", []),
        "action_type": profile.get("action_type", ""),
        "action_label": profile.get("action_label", ""),
        "action_reason": profile.get("action_reason", ""),
        "suggested_action": profile.get("suggested_action", ""),
        "customer_intelligence": profile,
        "recent_change": recent_change,
        "data_completeness": {
            "has_phone": bool(target["phones"]),
            "has_card": bool(target["cards"]),
            "has_plate": bool(target["plates"]),
            "cutoff": result["data_quality"]["cutoff"],
            "identified_coverage_rate": result["data_quality"]["identified_coverage_rate"],
        },
        "possible_identity_links": links,
        "consumption_series": consumption_series,
        "followups": followups,
    }


@router.post("/api/analytics/customers/{customer_id:path}/followups")
def create_customer_followup(customer_id: str, request: CustomerFollowupRequest) -> dict:
    station = active_station(require_explicit=True)
    intelligence = _queries.load_customer_intelligence(station, None)
    if customer_id not in intelligence["customer_index"]:
        raise HTTPException(status_code=404, detail="没有找到该客户。")
    try:
        item = CustomerFollowupService().record(
            station,
            customer_id,
            request.action_type,
            request.note,
            request.reminder_at,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"item": item, "items": CustomerFollowupService().list_for_customer(station, customer_id)}
