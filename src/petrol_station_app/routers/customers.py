"""HTTP adapters for customer intelligence, lookup and follow-up workflows."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..customer_application_service import (
    CustomerApplicationError,
    CustomerApplicationService,
)
from .context import active_station

router = APIRouter()
_customers = CustomerApplicationService()


class CustomerFollowupRequest(BaseModel):
    action_type: str
    note: str = ""
    reminder_at: str = ""


def _raise_customer_error(exc: CustomerApplicationError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


@router.get("/api/analytics/customer-actions")
def analytics_customer_actions(action: str, cutoff: Optional[str] = None) -> dict:
    try:
        return _customers.actions(active_station(), action, cutoff)
    except CustomerApplicationError as exc:
        _raise_customer_error(exc)


@router.get("/api/analytics/customer-search")
def analytics_customer_search(q: str, cutoff: Optional[str] = None) -> dict:
    try:
        return _customers.search(active_station(), q, cutoff)
    except CustomerApplicationError as exc:
        _raise_customer_error(exc)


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
    try:
        return _customers.customers(
            active_station(),
            cutoff=cutoff,
            segment=segment,
            tag=tag,
            action=action,
            followup_state=followup_state,
            account_type=account_type,
            search=search,
            sort_by=sort_by,
            sort_order=sort_order,
            page=page,
            page_size=page_size,
        )
    except CustomerApplicationError as exc:
        _raise_customer_error(exc)


@router.get("/api/analytics/customers/{customer_id:path}")
def analytics_v2_customer_detail(
    customer_id: str, cutoff: Optional[str] = None
) -> dict:
    try:
        return _customers.detail(active_station(), customer_id, cutoff)
    except CustomerApplicationError as exc:
        _raise_customer_error(exc)


@router.post("/api/analytics/customers/{customer_id:path}/followups")
def create_customer_followup(
    customer_id: str, request: CustomerFollowupRequest
) -> dict:
    try:
        return _customers.record_followup(
            active_station(require_explicit=True),
            customer_id,
            request.action_type,
            request.note,
            request.reminder_at,
        )
    except CustomerApplicationError as exc:
        _raise_customer_error(exc)


class CustomerIdentityLinkRequest(BaseModel):
    customer_key: str
    revision: int = Field(..., ge=0)
    reason: str


@router.get("/api/customer-identities/pending")
def pending_customer_identities(q: str = "") -> dict:
    from ..customer_identity_service import CustomerIdentityService
    return CustomerIdentityService().pending(active_station(require_explicit=True), q)


@router.post("/api/customer-identities/followups/{followup_id}/link")
def link_customer_followup(followup_id: int, request: CustomerIdentityLinkRequest) -> dict:
    from ..customer_identity_service import CustomerIdentityError, CustomerIdentityService
    from ..customer_identity_repository import CustomerIdentityConflict
    from .context import requested_station
    if not requested_station():
        raise HTTPException(status_code=422, detail="关联操作必须明确指定站点。")
    try:
        return CustomerIdentityService().link_followup(
            active_station(require_explicit=True), followup_id, request.customer_key,
            request.revision, request.reason,
        )
    except (CustomerIdentityError, CustomerIdentityConflict) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc


class CustomerIdentityFlagsRequest(BaseModel):
    revision: int = Field(..., ge=0)
    reason: str
    manually_excluded: bool
    suspected_platform: bool
    identity_verified: bool


@router.put("/api/customer-identities/{customer_key}/flags")
def update_customer_identity_flags(customer_key: str, request: CustomerIdentityFlagsRequest) -> dict:
    from ..customer_identity_service import CustomerIdentityError, CustomerIdentityService
    from ..customer_identity_repository import CustomerIdentityConflict
    from .context import requested_station
    if not requested_station():
        raise HTTPException(status_code=422, detail="修改身份标记必须明确指定站点。")
    try:
        return CustomerIdentityService().update_flags(
            active_station(require_explicit=True), customer_key, request.revision, request.reason,
            request.manually_excluded, request.suspected_platform, request.identity_verified,
        )
    except (CustomerIdentityError, CustomerIdentityConflict) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
