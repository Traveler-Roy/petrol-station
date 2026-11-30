"""HTTP adapters for business-day workflows, supplements, shifts and previews."""
from __future__ import annotations

from ..atomic_save_endpoint import atomic_save_endpoint


from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, conint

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
    expected_report_token: Optional[str] = None


class DailyPriceTrialRequest(BaseModel):
    config: dict


class DailyPriceRequest(DailyPriceTrialRequest):
    expected_revision: conint(strict=True, ge=0)
    financial_revision: conint(strict=True, ge=0)
    source_bindings: dict
    apply: bool = True
    reason: str
    confirmed_formal_batch_id: Optional[conint(strict=True, ge=1)] = None


@router.get('/api/business-days/{business_date}/daily-prices')
def get_daily_prices(business_date: str) -> dict:
    from ..daily_price_service import DailyPriceService
    return _financial_read(lambda: DailyPriceService().view(active_station(), business_date))


@router.post('/api/business-days/{business_date}/daily-prices/preview')
def preview_daily_prices(business_date: str, request: DailyPriceTrialRequest) -> dict:
    from ..daily_price_service import DailyPriceService
    return _financial_read(lambda: DailyPriceService().view(active_station(), business_date, request.config))


@router.put('/api/business-days/{business_date}/daily-prices')
@atomic_save_endpoint
def save_daily_prices(business_date: str, request: DailyPriceRequest) -> dict:
    from ..daily_price_service import DailyPriceService
    from ..report_save_service import ReportRevisionConfirmationRequired
    try:
        return _financial_write(lambda: DailyPriceService().save(active_station(require_explicit=True), business_date,
            request.config, request.expected_revision, request.financial_revision, request.source_bindings,
            request.apply, request.reason, request.confirmed_formal_batch_id))
    except ReportRevisionConfirmationRequired as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc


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
@atomic_save_endpoint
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
@atomic_save_endpoint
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


@router.get("/api/shifts/{business_date}/previous-closing")
def get_previous_tank_closing(business_date: str) -> dict:
    from ..tank_opening_reference import previous_closing
    from ..file_utils import business_date_text
    try:
        return previous_closing(active_station(require_explicit=True), business_date_text(business_date))
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.post("/api/shifts/{business_date}/confirm-tank-closing")
@atomic_save_endpoint
def confirm_tank_closing_endpoint(business_date: str, request: ShiftRequest) -> dict:
    from ..shift_workflow_service import ShiftWorkflowService
    try:
        return ShiftWorkflowService(require_active_station=True).confirm_tank_closing(business_date,
            active_station(require_explicit=True), request.expected_revision)
    except RevisionConflictError as exc:
        return _revision_conflict_response(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.put("/api/shifts/{business_date}/draft")
@atomic_save_endpoint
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
@atomic_save_endpoint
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
@atomic_save_endpoint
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
@atomic_save_endpoint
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
    handover_preview: Optional[dict] = None
    report_edits: dict = {}
    compact: bool = False
    reset_missing_fields: bool = False


@router.post('/api/business-days/{business_date}/report-draft-preview')
def preview_report_draft(business_date: str, request: ReportDraftRequest) -> dict:
    # Read-only trial calculation: no revisions, confirmations or report files written.
    return _financial_read(lambda: _business_days.report_preview(
        active_station(require_explicit=True), business_date, draft=request.data, report_edits=request.report_edits,
        compact=request.compact, report_scope=request.report_scope, reset_missing_fields=request.reset_missing_fields,
        handover_preview=request.handover_preview))


@router.get('/api/business-days/{business_date}/report-readiness')
def get_report_readiness(business_date: str) -> dict:
    return _financial_read(lambda: _financial.readiness(active_station(), business_date))


@router.get('/api/business-days/{business_date}/financial-facts')
def get_financial_facts(business_date: str) -> dict:
    return _financial_read(lambda: _financial.view(active_station(), business_date))


@router.get('/api/business-days/{business_date}/report-order-sources')
def get_report_order_sources(business_date: str) -> dict:
    return _financial_read(lambda: _financial.order_sources(active_station(require_explicit=True), business_date))


@router.put('/api/business-days/{business_date}/financial-facts')
@atomic_save_endpoint
def put_financial_facts(business_date: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason, report_scope=request.report_scope,expected_report_token=request.expected_report_token))


@router.get('/api/settlement-channels')
def get_settlement_channels() -> dict:
    return _financial.channels(active_station())


@router.put('/api/settlement-channels/{channel_id}')
@atomic_save_endpoint
def put_settlement_channel(channel_id: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_channel(active_station(require_explicit=True), channel_id,
        request.data, request.expected_revision, request.reason))


@router.post('/api/business-days/{business_date}/refund-events')
@atomic_save_endpoint
def create_refund_event(business_date: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_refund(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason))


@router.put('/api/business-days/{business_date}/refund-events/{event_key}')
@atomic_save_endpoint
def update_refund_event(business_date: str, event_key: str, request: FinancialFactRequest) -> dict:
    return _financial_write(lambda: _financial.save_refund(active_station(require_explicit=True), business_date,
        request.data, request.expected_revision, request.reason, event_key=event_key))


class ReportSaveRequest(BaseModel):
    request_id: str
    report_scope: str
    operations: list[dict]
    confirmed_formal_batch_id: conint(strict=True, gt=0) | None = None


@router.post('/api/business-days/{business_date}/report-save')
def save_report_endpoint(business_date: str, request: ReportSaveRequest) -> dict:
    from ..report_save_service import ReportRevisionConfirmationRequired, save_report
    command = request.model_dump(exclude_unset=True)
    try:
        return _financial_write(lambda: save_report(active_station(require_explicit=True), business_date, command))
    except ReportRevisionConfirmationRequired as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc


class MaintenanceItem(BaseModel):
    id: str
    data: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str


class MaintenanceFinancial(BaseModel):
    report_scope: str | None = None
    expected_report_token: str | None = None
    business_date: str
    data: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str


class MaintenanceSaveRequest(BaseModel):
    channel: MaintenanceItem | None = None
    refund: MaintenanceItem | None = None
    financial: MaintenanceFinancial | None = None


@router.post('/api/financial-maintenance/save')
@atomic_save_endpoint
def save_financial_maintenance(request: MaintenanceSaveRequest) -> dict:
    def write():
        from ..refund_import_service import RefundImportService
        station=active_station(require_explicit=True)
        result={}
        if request.channel:
            item=request.channel.model_dump()
            result['channel']=_financial.save_channel(station,item['id'],item['data'],item['expected_revision'],item['reason'])
        if request.refund:
            item=request.refund.model_dump()
            result['refund']=RefundImportService().resolve(station,item['id'],item['data'],item['expected_revision'],item['reason'])
        if request.financial:
            item=request.financial.model_dump()
            result['financial']=_financial.save(station,item['business_date'],item['data'],item['expected_revision'],item['reason'],report_scope=item['report_scope'],expected_report_token=item['expected_report_token'])
        return result
    return _financial_write(write)
