"""HTTP adapter for station-wide operational analytics."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException

from ..customer_application_service import (
    CustomerApplicationError,
    CustomerApplicationService,
)
from .context import active_station

router = APIRouter()
_customers = CustomerApplicationService()


@router.get("/api/analytics/overview")
def analytics_v2_overview(cutoff: Optional[str] = None) -> dict:
    try:
        return _customers.overview(active_station(), cutoff)
    except CustomerApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
