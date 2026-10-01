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

# Confirmed financial analytics are additive; legacy order summaries remain reference.
from pydantic import BaseModel, StrictInt
from ..operating_analysis_service import OperatingAnalysisService
from ..settlement_calculator import FinancialValidationError
from ..revision_service import RevisionConflictError
from .context import requested_station

_operating = OperatingAnalysisService()


class OperatingWriteRequest(BaseModel):
    data: dict
    expected_revision: StrictInt
    reason: str


def _operating_call(operation, *, write=False):
    try:
        if write and not requested_station():
            raise HTTPException(status_code=409,detail='经营资料维护必须明确提供站点。')
        return operation()
    except RevisionConflictError as exc:
        raise HTTPException(status_code=409,detail={'code':'revision_conflict','message':str(exc),'current_revision':exc.current_revision,'current_value':exc.current_value}) from exc
    except (FinancialValidationError,ValueError) as exc:
        raise HTTPException(status_code=422,detail=str(exc)) from exc


@router.get('/api/analytics/operating')
def operating_overview(cutoff: Optional[str] = None) -> dict:
    return _operating_call(lambda:_operating.overview(active_station(),cutoff))


@router.get('/api/analytics/compare')
def operating_compare(start: str, end: str, previous_start: str, previous_end: str, cutoff: Optional[str] = None) -> dict:
    return _operating_call(lambda:_operating.compare(active_station(),start,end,previous_start,previous_end,cutoff))


@router.get('/api/analytics/year-over-year')
def operating_year_over_year(start: str, end: str, cutoff: Optional[str] = None) -> dict:
    return _operating_call(lambda:_operating.year_over_year(active_station(),start,end,cutoff))


@router.get('/api/analytics/targets/{month}')
def operating_target(month: str) -> dict:
    return _operating_call(lambda:_operating.target(active_station(),month))


@router.put('/api/analytics/targets/{month}')
def operating_save_target(month: str, request: OperatingWriteRequest) -> dict:
    return _operating_call(lambda:_operating.save_target(active_station(require_explicit=True),month,request.data,request.expected_revision,request.reason),write=True)


@router.get('/api/analytics/team-mappings')
def operating_mappings() -> dict:
    return _operating_call(lambda:_operating.mappings(active_station()))


@router.post('/api/analytics/team-mappings')
def operating_create_mapping(request: OperatingWriteRequest) -> dict:
    return _operating_call(lambda:_operating.save_mapping(active_station(require_explicit=True),request.data,request.expected_revision,request.reason),write=True)


@router.put('/api/analytics/team-mappings/{mapping_key}')
def operating_update_mapping(mapping_key: str, request: OperatingWriteRequest) -> dict:
    return _operating_call(lambda:_operating.save_mapping(active_station(require_explicit=True),request.data,request.expected_revision,request.reason,mapping_key),write=True)
