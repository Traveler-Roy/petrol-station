"""Bounded local request metadata; never log payloads or concrete URL parameters."""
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
        route = request.scope.get('route')
        write_diagnostic(dict(time=time.time(), request_id=trace_id,
            route=getattr(route, 'path', 'unmatched'), method=request.method,
            status=status, exception_type=exception_type,
            elapsed_ms=round((time.monotonic()-start)*1000),
            version=RELEASE_VERSION['version'], build_id=BUILD_ID))
