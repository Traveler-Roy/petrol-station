"""Shared HTTP responses used by independent domain adapters."""
from fastapi.responses import JSONResponse
from ..revision_service import RevisionConflictError


def revision_conflict_response(exc: RevisionConflictError) -> JSONResponse:
    return JSONResponse(status_code=409, content={"detail": {
        "code": "revision_conflict", "message": str(exc),
        "current_revision": exc.current_revision, "current_value": exc.current_value,
    }})
