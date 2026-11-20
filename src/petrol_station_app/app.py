"""FastAPI application assembly.

Business endpoints live in ``petrol_station_app.routers``.  This module owns
only process lifecycle, request middleware, static assets, and router order.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from .business_date_policy import BusinessDateLockedError

from .history_protection_service import HistoryProtectionService
from .data_lifecycle import prepare_startup, DataActionRequired
from .paths import bundled_resource_dir
from .routers import analytics, business_days, customers, imports, reports, system
from .routers import refund_evidence, startup
from .routers.context import bind_request_station, reset_request_station
from .static_assets import VersionedStaticFiles
from .desktop_session import router as desktop_router
from .request_diagnostics import trace_request


@asynccontextmanager
async def lifespan(_: FastAPI):
    status = prepare_startup()
    if status["state"] != "ready":
        reason = status.get("message") or {
            "newer": "数据库版本高于当前程序版本",
            "foreign": "数据库身份无法识别",
        }.get(status["state"], status["state"])
        raise DataActionRequired(f"启动时无法打开数据：{reason}")
    HistoryProtectionService().restore_on_startup()
    yield


app = FastAPI(title="加油站表单智能整理系统", lifespan=lifespan)
app.middleware("http")(trace_request)


@app.exception_handler(DataActionRequired)
async def data_action_required_handler(request: Request, exc: DataActionRequired):
    return JSONResponse(status_code=503, content={"detail": str(exc), "code": "data_action_required"})


@app.exception_handler(BusinessDateLockedError)
async def business_date_locked_handler(request: Request, exc: BusinessDateLockedError):
    return JSONResponse(status_code=409, content={"detail": exc.detail})


@app.middleware("http")
async def bind_station_scope(request: Request, call_next):
    """Bind the percent-encoded X-Station header for the request lifetime."""
    token = bind_request_station(request)
    try:
        return await call_next(request)
    finally:
        reset_request_station(token)


# Keep the pre-refactor registration order: several fixed and parameterized
# paths share prefixes, and static assets must remain last.
app.include_router(system.router)
app.include_router(desktop_router)
app.include_router(startup.router)
app.include_router(imports.router)
app.include_router(business_days.overview_router)
app.include_router(imports.history_router)
app.include_router(business_days.router)
app.include_router(reports.router)
app.include_router(system.logs_router)
app.include_router(analytics.router)
app.include_router(customers.router)
app.include_router(refund_evidence.router)

STATIC_DIR = bundled_resource_dir("static")
if STATIC_DIR.exists():
    app.mount("/", VersionedStaticFiles(directory=STATIC_DIR, html=True), name="static")
