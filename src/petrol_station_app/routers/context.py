"""Request-scoped station selection shared by HTTP routers and middleware."""
from __future__ import annotations

import contextvars
from urllib.parse import unquote

from fastapi import HTTPException, Request

from ..station_settings_service import StationSettingsService


_REQUEST_STATION: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "petrol_request_station", default=None
)


def bind_request_station(request: Request):
    """Set the decoded X-Station value for one request and return its reset token."""
    header = request.headers.get("X-Station")
    return _REQUEST_STATION.set(unquote(header).strip() if header and header.strip() else None)


def reset_request_station(token: contextvars.Token[str | None]) -> None:
    _REQUEST_STATION.reset(token)


def requested_station() -> str | None:
    """Expose the optional request value for preview/commit consistency checks."""
    return _REQUEST_STATION.get()


def station_candidates() -> tuple[list[str], str]:
    settings = StationSettingsService().get()
    stations = [str(item) for item in settings.get("stations") or []]
    active = str(settings.get("active_station") or (stations[0] if stations else ""))
    return stations, active


def active_station(require_explicit: bool = False) -> str:
    """Resolve the current station without leaking process-global state across tabs."""
    stations, active = station_candidates()
    explicit = _REQUEST_STATION.get()
    if explicit:
        if explicit not in stations:
            raise HTTPException(status_code=409, detail=f"站点“{explicit}”不在当前站点列表中，请刷新页面后重试。")
        return explicit
    if require_explicit and len(stations) > 1:
        raise HTTPException(
            status_code=409,
            detail="请求缺少站点标识，多个站点下不能按最近活动站点写入，请刷新页面后重试。",
        )
    return active
