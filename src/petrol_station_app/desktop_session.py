"""Browser connections own the desktop server, but not standalone API servers."""
from __future__ import annotations

import asyncio
import threading
import time
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

router = APIRouter()


class DesktopSession:
    def __init__(self, grace=5.0, startup_timeout=120.0, clock=time.monotonic):
        self.clock = clock
        self.grace = grace
        self.startup_timeout = startup_timeout
        self.deadline = clock() + startup_timeout
        self.clients = 0
        self.leases = {}
        self.closed_pages = {}
        self.stopping = False
        self.lock = threading.Lock()

    def connect(self, client_id=None):
        with self.lock:
            if self.stopping:
                return False
            now = self.clock()
            self.closed_pages = {key: until for key, until in self.closed_pages.items() if until > now}
            if client_id in self.closed_pages:
                return False
            lease = (client_id or uuid4().hex, uuid4().hex)
            self.leases[lease[0]] = lease
            self.clients = len(self.leases)
            return lease

    def disconnect(self, lease=None):
        with self.lock:
            # Explicit page-close and stream-finally can arrive in either order.
            # A delayed old stream must not release its newer reconnection.
            if lease is None:
                lease = next(iter(self.leases.values()), None)
            if not lease or self.leases.get(lease[0]) != lease:
                return
            del self.leases[lease[0]]
            self.clients = len(self.leases)
            if self.clients == 0:
                self.deadline = self.clock() + self.grace

    def release_page(self, client_id):
        with self.lock:
            self.closed_pages[client_id] = self.clock() + self.startup_timeout
            if self.leases.pop(client_id, None) is None:
                if self.clients == 0:
                    self.deadline = min(self.deadline, self.clock() + self.grace)
                return
            self.clients = len(self.leases)
            if self.clients == 0:
                self.deadline = self.clock() + self.grace

    def connected(self, lease):
        with self.lock:
            return self.leases.get(lease[0]) == lease

    def should_stop(self):
        with self.lock:
            if not self.clients and self.clock() >= self.deadline:
                self.stopping = True
            return self.stopping

    def monitor(self, server):
        while not server.should_exit:
            if self.should_stop():
                # Uvicorn drains in-flight requests before releasing the process.
                server.should_exit = True
                return
            time.sleep(0.25)


@router.get("/api/desktop/session")
async def browser_session(request: Request):
    session = getattr(request.app.state, "desktop_session", None)
    if session is None:
        # EventSource treats 204 as terminal; ordinary API servers stay running.
        return Response(status_code=204)
    origin = request.headers.get("origin")
    if (request.headers.get("sec-fetch-site") == "cross-site"
            or (origin and urlsplit(origin).netloc != request.headers.get("host"))):
        return Response(status_code=403)

    async def events():
        client_id = request.query_params.get("client_id", "")[:80]
        lease = session.connect(client_id or None)
        if not lease:
            return
        try:
            while session.connected(lease):
                yield "data: connected\n\n"
                await asyncio.sleep(2)
        finally:
            session.disconnect(lease)

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})


@router.post("/api/desktop/session/{client_id}/close")
async def close_browser_page(client_id: str, request: Request):
    session = getattr(request.app.state, "desktop_session", None)
    origin = request.headers.get("origin")
    if (request.headers.get("sec-fetch-site") == "cross-site"
            or (origin and urlsplit(origin).netloc != request.headers.get("host"))):
        return Response(status_code=403)
    if session is not None and len(client_id) <= 80:
        session.release_page(client_id)
    return Response(status_code=204)
