"""Undated refund evidence can be read and explicitly reconciled at its actual day."""
from ..atomic_save_endpoint import atomic_save_endpoint
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, conint

from ..refund_import_service import RefundImportService
from ..revision_service import RevisionConflictError
from ..business_date_policy import BusinessDateLockedError
from .context import active_station

router = APIRouter()


class RefundEvidenceResolution(BaseModel):
    data: dict
    expected_revision: conint(strict=True, ge=0)
    reason: str


@router.get('/api/refund-evidence')
def list_pending_refund_evidence() -> dict:
    return RefundImportService().pending(active_station())


@router.put('/api/refund-evidence/{evidence_key}')
@atomic_save_endpoint
def reconcile_refund_evidence(evidence_key: str, request: RefundEvidenceResolution) -> dict:
    try:
        return RefundImportService().resolve(active_station(require_explicit=True), evidence_key,
            request.data, request.expected_revision, request.reason)
    except BusinessDateLockedError as exc:
        raise HTTPException(status_code=409, detail=exc.detail) from exc
    except RevisionConflictError as exc:
        raise HTTPException(status_code=409, detail={'message':str(exc),'current_revision':exc.current_revision}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
