"""Browser connections own the desktop server, but not standalone API servers."""
from __future__ import annotations

import asyncio
import threading
import time
from urllib.parse import urlsplit

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

router = APIRouter()


class DesktopSession:
    def __init__(self, grace=5.0, startup_timeout=120.0, clock=time.monotonic):
        self.clock = clock
        self.grace = grace
        self.deadline = clock() + startup_timeout
        self.clients = 0
        self.stopping = False
        self.lock = threading.Lock()

    def connect(self):
        with self.lock:
            if self.stopping:
                return False
            self.clients += 1
            return True

    def disconnect(self):
        with self.lock:
            self.clients -= 1
            if not self.clients:
                self.deadline = self.clock() + self.grace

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
        if not session.connect():
            return
        try:
            while True:
                yield "data: connected\n\n"
                await asyncio.sleep(2)
        finally:
            session.disconnect()

    return StreamingResponse(events(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store"})
