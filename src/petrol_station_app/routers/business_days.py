"""HTTP adapters for business-day workflows, supplements, shifts and previews."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, conint

from ..business_day_application_service import (
    BusinessDayApplicationService,
    BusinessDayNotFoundError,
)
from ..manual_supplement_service import (
    ManualSupplementService,
    SupplementNotFoundError,
    SupplementValidationError,
)
from ..revision_service import RevisionConflictError
from ..financial_fact_service import FinancialFactService
from ..settlement_calculator import FinancialValidationError
from .context import active_station, requested_station

overview_router = APIRouter()
router = APIRouter()
_business_days = BusinessDayApplicationService()
_supplements = ManualSupplementService(require_active_station=True)
_financial = FinancialFactService()


class ShiftRequest(BaseModel):
    payload: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str = ''


class SupplementRequest(BaseModel):
    data: dict
    recorded_by: str = ""
    reason: str = ""
    expected_revision: Optional[conint(strict=True, ge=0)] = None


class SupplementDeletionRequest(BaseModel):
    expected_revision: conint(strict=True, ge=0)
    reason: str


class FinancialFactRequest(BaseModel):
    data: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str
    report_scope: Optional[str] = None


class WorkbenchRequest(BaseModel):
    document: dict
    expected_revision: conint(strict=True, ge=0) = 0


class WorkbenchTrialRequest(BaseModel):
    document: Optional[dict] = None
    config: Optional[dict] = None


class WorkbenchPrepareRequest(BaseModel):
    target: str
    expected_revision: conint(strict=True, ge=0)


class WorkbenchReportRequest(BaseModel):
    target: str
    data: dict
    expected_revision: conint(strict=True, ge=0)
    workbench_revision: conint(strict=True, ge=0)
    source_bindings: dict


@router.get('/api/business-days/{business_date}/sales-workbench')
def get_sales_workbench(business_date: str):
    from ..sales_workbench_service import SalesWorkbenchService
    return _financial_read(lambda: SalesWorkbenchService().view(active_station(), business_date))


@router.put('/api/business-days/{business_date}/sales-workbench')
def save_sales_workbench(business_date: str, request: WorkbenchRequest):
    from ..sales_workbench_service import SalesWorkbenchService
    return _financial_write(lambda: SalesWorkbenchService().save(active_station(require_explicit=True), business_date, request.document, request.expected_revision))


@router.post('/api/business-days/{business_date}/sales-workbench/preview')
def preview_sales_workbench(business_date: str, request: WorkbenchTrialRequest):
    from ..sales_workbench_service import SalesWorkbenchService
    return _financial_read(lambda: SalesWorkbenchService().preview(active_station(require_explicit=True), business_date, request.document, request.config))


@router.post('/api/business-days/{business_date}/sales-workbench/prepare')
def prepare_sales_workbench(business_date: str, request: WorkbenchPrepareRequest):
    from ..sales_workbench_service import SalesWorkbenchService
    return _financial_read(lambda: SalesWorkbenchService().prepare(active_station(require_explicit=True), business_date, request.target, request.expected_revision))


@router.post('/api/business-days/{business_date}/sales-workbench/save-report')
def apply_sales_workbench(business_date: str, request: WorkbenchReportRequest):
    from ..sales_workbench_service import SalesWorkbenchService
    return _financial_write(lambda: SalesWorkbenchService().save_report(active_station(require_explicit=True), business_date, request.target, request.data, request.expected_revision, request.workbench_revision, request.source_bindings))


class DailyPriceTrialRequest(BaseModel):
    config: dict


class DailyPriceRequest(DailyPriceTrialRequest):
    expected_revision: conint(strict=True, ge=0)
    financial_revision: conint(strict=True, ge=0)
    source_bindings: dict
    apply: bool = True
    reason: str


@router.get('/api/business-days/{business_date}/daily-prices')
def get_daily_prices(business_date: str) -> dict:
    from ..daily_price_service import DailyPriceService
    return _financial_read(lambda: DailyPriceService().view(active_station(), business_date))


@router.post('/api/business-days/{business_date}/daily-prices/preview')
def preview_daily_prices(business_date: str, request: DailyPriceTrialRequest) -> dict:
    from ..daily_price_service import DailyPriceService
    return _financial_read(lambda: DailyPriceService().view(active_station(), business_date, request.config))


@router.put('/api/business-days/{business_date}/daily-prices')
def save_daily_prices(business_date: str, request: DailyPriceRequest) -> dict:
    from ..daily_price_service import DailyPriceService
    return _financial_write(lambda: DailyPriceService().save(active_station(require_explicit=True), business_date,
        request.config, request.expected_revision, request.financial_revision, request.source_bindings,
        request.apply, request.reason))


class DailyReturnRequest(BaseModel):
    value: dict
    expected_revision: int
    financial_revision: int
    source_bindings: dict
    reason: str


@router.get('/api/business-days/{business_date}/daily-returns')
def get_daily_returns(business_date: str) -> dict:
    from ..daily_return_service import DailyReturnService
    return _financial_read(lambda: DailyReturnService().view(active_station(), business_date))


@router.put('/api/business-days/{business_date}/daily-returns')
def save_daily_returns(business_date: str, request: DailyReturnRequest) -> dict:
    from ..daily_return_service import DailyReturnService
    return _financial_write(lambda: DailyReturnService().save(active_station(require_explicit=True), business_date,
        request.value, request.expected_revision, request.financial_revision, request.source_bindings, request.reason))


def _financial_write(operation):
    try:
        if not requested_station():
            raise HTTPException(status_code=409, detail='财务维护必须明确提供站点。')
        return operation()
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _financial_read(operation):
    try:
        return operation()
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ConfirmShiftReportRequest(BaseModel):
    confirmed_by: str = ""
    expected_revision: conint(strict=True, ge=0)
    reason: str = ''


def _revision_conflict_response(exc: RevisionConflictError) -> JSONResponse:
    return JSONResponse(
        status_code=409,
        content={
            "detail": {
                "code": "revision_conflict",
                "message": str(exc),
                "current_revision": exc.current_revision,
                "current_value": exc.current_value,
            }
        },
    )


@overview_router.get("/api/business-days")
def list_business_days() -> dict:
    return _business_days.list_days(active_station())


@overview_router.get("/api/business-day-history")
def get_business_day_history() -> dict:
    return _business_days.history(active_station())


@router.get("/api/business-days/{business_date}")
def get_business_day(business_date: str, include_analytics: bool = True) -> dict:
    try:
        return _business_days.detail(active_station(), business_date, include_analytics)
    except BusinessDayNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/history-detail")
def get_business_day_history_detail(business_date: str) -> dict:
    try:
        return _business_days.history_detail(active_station(), business_date)
    except BusinessDayNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/revisions")
def get_business_day_revisions(business_date: str) -> dict:
    return _business_days.revisions(active_station(), business_date)


@router.post("/api/business-days/{business_date}/confirm-shift-report")
def confirm_shift_report_endpoint(
    business_date: str, request: ConfirmShiftReportRequest
) -> dict:
    try:
        return _business_days.confirm_shift_report(
            active_station(require_explicit=True),
            business_date,
            request.confirmed_by,
            expected_revision=request.expected_revision,
            reason=request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/business-days/{business_date}/skip-shift-report")
def skip_shift_report_endpoint(business_date: str) -> dict:
    try:
        return _business_days.skip_shift_report(
            active_station(require_explicit=True), business_date
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/supplements")
def get_manual_supplements(business_date: str) -> dict:
    return _supplements.view(active_station(), business_date)


@router.put("/api/business-days/{business_date}/supplements/{category}")
def put_manual_supplement(
    business_date: str, category: str, request: SupplementRequest
) -> dict:
    try:
        return _supplements.save(
            active_station(require_explicit=True),
            business_date,
            category,
            request.data,
            recorded_by=request.recorded_by,
            reason=request.reason,
            expected_revision=request.expected_revision,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except SupplementValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SupplementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/api/business-days/{business_date}/supplements/{category}")
def delete_manual_supplement_endpoint(business_date: str, category: str, request: SupplementDeletionRequest) -> dict:
    try:
        return _supplements.delete(
            active_station(require_explicit=True), business_date, category,
            expected_revision=request.expected_revision, reason=request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except SupplementValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except SupplementNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/shifts/{business_date}")
def get_shift(business_date: str) -> dict:
    return _business_days.shift_payload(active_station(), business_date)


@router.put("/api/shifts/{business_date}/draft")
def save_shift_draft_endpoint(business_date: str, request: ShiftRequest) -> dict:
    try:
        return _business_days.save_shift_draft(
            active_station(require_explicit=True),
            business_date,
            request.payload,
            request.expected_revision,
            request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/api/shifts/{business_date}/handover")
def submit_shift_handover(business_date: str, request: ShiftRequest) -> dict:
    try:
        return _business_days.save_shift_handover(
            active_station(require_explicit=True),
            business_date,
            request.payload,
            request.expected_revision,
            request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/shifts/{business_date}/takeover")
def submit_shift_takeover(business_date: str, request: ShiftRequest) -> dict:
    try:
        return _business_days.confirm_shift_takeover(
            active_station(require_explicit=True),
            business_date,
            request.payload,
            request.expected_revision,
            request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/api/shifts/{business_date}/return")
def return_shift_handover_endpoint(business_date: str, request: ShiftRequest) -> dict:
    try:
        return _business_days.return_shift_handover(
            active_station(require_explicit=True),
            business_date,
            request.payload,
            request.expected_revision,
            request.reason,
        )
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/api/dashboard/current")
def dashboard_current() -> dict:
    try:
        return _business_days.current_dashboard()
    except BusinessDayNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/dashboard/days")
def dashboard_days() -> dict:
    return _business_days.dashboard_days()


@router.get("/api/dashboard/day/{business_date}")
def dashboard_day(business_date: str) -> dict:
    try:
        return _business_days.dashboard_day(business_date)
    except BusinessDayNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/report-preview")
def get_report_preview(business_date: str) -> dict:
    try:
        return _business_days.report_preview(active_station(), business_date)
    except BusinessDayNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/api/business-days/{business_date}/mutation-permissions")
def get_business_day_mutation_permissions(business_date: str) -> dict:
    try:
        return _business_days.mutation_permissions(active_station(), business_date)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


class ReportDraftRequest(FinancialFactRequest):
    report_edits: dict = {}


@router.post('/api/business-days/{business_date}/report-draft-preview')
def preview_report_draft(business_date: str, request: ReportDraftRequest) -> dict:
    # Read-only trial calculation: no revisions, confirmations or report files written.
    return _financial_read(lambda: _business_days.report_preview(
        active_station(require_explicit=True), business_date, draft=request.data, report_edits=request.report_edits))


@router.get('/api/business-days/{business_date}/report-readiness')
def get_report_readiness(business_date: str) -> dict:
    return _financial_read(lambda: _financial.readiness(active_station(), business_date))


@router.get('/api/business-days/{business_date}/financial-facts')
def get_financial_facts(business_date: str) -> dict:
    return _financial_read(lambda: _financial.view(active_station(), business_date))


@router.put('/api/business-days/{business_date}/financial-facts')
def put_financial_facts(business_date: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason, report_scope=request.report_scope))


@router.get('/api/settlement-channels')
def get_settlement_channels() -> dict:
    return _financial.channels(active_station())


@router.put('/api/settlement-channels/{channel_id}')
def put_settlement_channel(channel_id: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_channel(active_station(require_explicit=True), channel_id,
        request.data, request.expected_revision, request.reason))


@router.post('/api/business-days/{business_date}/refund-events')
def create_refund_event(business_date: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_refund(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason))


@router.put('/api/business-days/{business_date}/refund-events/{event_key}')
def update_refund_event(business_date: str, event_key: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_refund(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason, event_key=event_key))
