"""HTTP adapter for station-wide operational analytics."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, conint

from ..customer_application_service import (
    CustomerApplicationError,
    CustomerApplicationService,
)
from .context import active_station
from ..operational_analysis_service import OperationalAnalysisService
from ..analysis_configuration_service import AnalysisConfigurationService
from ..revision_service import RevisionConflictError

router = APIRouter()
_customers = CustomerApplicationService()
_operations = OperationalAnalysisService()
_configuration = AnalysisConfigurationService()


class AnalysisConfigurationRequest(BaseModel):
    data: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str


def _configuration_write(operation):
    try:
        station = active_station(require_explicit=True)
        return operation(station)
    except RevisionConflictError as exc:
        return JSONResponse(status_code=409, content={'detail': {'code': 'revision_conflict', 'message': str(exc),
            'current_revision': exc.current_revision, 'current_value': exc.current_value}})
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/analytics/overview")
def analytics_v2_overview(cutoff: Optional[str] = None, business_date: Optional[str] = None) -> dict:
    try:
        return _customers.overview(active_station(), cutoff, business_date)
    except CustomerApplicationError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get('/api/analytics/period-comparison')
def period_comparison(current_start: str, current_end: str, previous_start: str, previous_end: str,
                      cutoff: Optional[str] = None) -> dict:
    try:
        return _operations.compare(active_station(require_explicit=True), current_start, current_end,
                                   previous_start, previous_end, cutoff=cutoff)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get('/api/analytics/year-over-year')
def year_over_year(start: str, end: str, cutoff: Optional[str] = None) -> dict:
    try:
        return _operations.compare(active_station(require_explicit=True), start, end, cutoff=cutoff, year_over_year=True)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get('/api/analytics/monthly-targets/{month}')
def monthly_target(month: str) -> dict:
    try:
        return _configuration.target(active_station(require_explicit=True), month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put('/api/analytics/monthly-targets/{month}')
def save_monthly_target(month: str, request: AnalysisConfigurationRequest) -> dict:
    return _configuration_write(lambda station: _configuration.save_target(station, month, request.data, request.expected_revision, request.reason))


@router.get('/api/analytics/monthly-target-progress')
def monthly_target_progress(cutoff: str) -> dict:
    try:
        return _operations.monthly_progress(active_station(require_explicit=True), cutoff)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get('/api/analytics/crew-mappings')
def crew_mappings(cutoff: Optional[str] = None) -> dict:
    try:
        return _configuration.mappings(active_station(require_explicit=True), cutoff)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put('/api/analytics/crew-mappings/{mapping_id}')
def save_crew_mapping(mapping_id: str, request: AnalysisConfigurationRequest) -> dict:
    return _configuration_write(lambda station: _configuration.save_mapping(station, mapping_id, request.data, request.expected_revision, request.reason))


@router.get('/api/analytics/crew-results')
def crew_results(start: str, end: str, cutoff: Optional[str] = None) -> dict:
    try:
        return _operations.crew_results(active_station(require_explicit=True), start, end, cutoff)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
