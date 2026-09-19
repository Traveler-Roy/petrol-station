"""Station-wide operational analytics HTTP APIs."""
from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from ..analytics_query_service import AnalyticsQueryService
from .context import active_station

router = APIRouter()
_queries = AnalyticsQueryService()


def _parse_v2_cutoff(value: str | None) -> str | None:
    try:
        return _queries.normalize_cutoff(value)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="cutoff 必须是 YYYY-MM-DD 格式的有效日期。") from exc


def _v2_list_item(customer: dict) -> dict:
    return {
        # 本地部署版：客户分析直接展示原始导出字段，方便站内核对订单。
        "customer_id": customer["business_id"],
        "phone": customer.get("latest_phone") or "",
        "segments": list(customer["segments"]),
        "active_days": customer["active_days"],
        "recent_active_days": customer["recent_active_days"],
        "orders": customer["orders"],
        "fuel_paid_amount": customer["fuel_paid_amount"],
        "volume_liters": customer["volume_liters"],
        "average_ticket": customer["average_ticket"],
        "first_business_date": customer["first_business_date"],
        "last_business_date": customer["last_business_date"],
    }


def _customer_intelligence_overview(result: dict) -> dict:
    return {
        "model": result["model"],
        "action_summary": result["action_summary"],
        "platform_account_count": result["model"]["platform_account_count"],
    }


@router.get("/api/analytics/overview")
def analytics_v2_overview(cutoff: Optional[str] = None) -> dict:
    requested = _parse_v2_cutoff(cutoff)
    result = _queries.load_v2(active_station(), requested)
    output = {key: value for key, value in result.items() if key != "_customers"}
    intelligence = _queries.load_customer_intelligence(active_station(), requested)
    output["customer_intelligence"] = _customer_intelligence_overview(intelligence)
    return output
