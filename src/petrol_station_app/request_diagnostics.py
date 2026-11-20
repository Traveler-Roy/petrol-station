"""Bounded local request metadata; never log payloads or concrete URL parameters."""
from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
from logging.handlers import RotatingFileHandler
import re
import threading
import time
from uuid import uuid4
from .paths import runtime_dir
from .release_version import RELEASE_VERSION
from .build_info import BUILD_ID

_lock = threading.Lock()
# Starlette copies the current context into its worker thread. Each preview
# owns one accumulator, shared by its sequential file operations.
_preview_stages = ContextVar("import_preview_stages", default=None)


def preview_handler_started():
    timing = _preview_stages.get()
    if timing is not None:
        start, stages = timing
        stages['before_handler'] = time.monotonic() - start


@contextmanager
def preview_stage(name):
    timing = _preview_stages.get()
    if timing is None:
        yield
        return
    _, stages = timing
    start = time.monotonic()
    try:
        yield
    finally:
        stages[name] = stages.get(name, 0.0) + (time.monotonic() - start)


def write_diagnostic(record):
    # Diagnostics must not turn a successful business write into a failure.
    try:
        path = runtime_dir() / 'request-diagnostics.jsonl'
        with _lock:
            path.parent.mkdir(parents=True, exist_ok=True)
            handler = RotatingFileHandler(path, maxBytes=2 * 1024 * 1024, backupCount=2, encoding='utf-8')
            try:
                handler.emit(logging.LogRecord('request', logging.INFO, '', 0,
                    json.dumps(record, ensure_ascii=True), (), None))
            finally:
                handler.close()
    except Exception:
        pass


async def trace_request(request, call_next):
    if not request.url.path.startswith('/api/'):
        return await call_next(request)
    candidate = request.headers.get('X-Diagnostic-ID', '')
    trace_id = candidate if re.fullmatch(r'[a-zA-Z0-9-]{16,80}', candidate) else uuid4().hex
    start = time.monotonic()
    stages = {}
    token = None
    if request.method == 'POST' and request.url.path == '/api/smart-import/preview':
        token = _preview_stages.set((start, stages))
    status, exception_type = 500, None
    try:
        response = await call_next(request)
        status = response.status_code
        response.headers['X-Diagnostic-ID'] = trace_id
        return response
    except Exception as exc:
        exception_type = type(exc).__name__
        raise
    finally:
        elapsed = time.monotonic() - start
        route = request.scope.get('route')
        record = dict(time=time.time(), request_id=trace_id,
            route=getattr(route, 'path', 'unmatched'), method=request.method,
            status=status, exception_type=exception_type,
            elapsed_ms=round(elapsed * 1000),
            version=RELEASE_VERSION['version'], build_id=BUILD_ID)
        if token is not None:
            _preview_stages.reset(token)
            stages.setdefault('before_handler', elapsed)
            stages['other'] = max(0.0, elapsed - sum(stages.values()))
            record['preview_stage_ms'] = {name: round(seconds * 1000, 2) for name, seconds in stages.items()}
        write_diagnostic(record)
