"""Transaction and durable response receipt for JSON save endpoints."""
import functools
import hashlib
import inspect
import json
import re
from typing import get_type_hints

from fastapi import HTTPException, Request
from fastapi.encoders import jsonable_encoder
from starlette.responses import Response

from .database import atomic_write_scope


class _RejectedResponse(Exception):
    def __init__(self, response):
        self.response = response


def atomic_save_endpoint(endpoint):
    """Run synchronous business writes and response calculation in one transaction.

    The receipt commits with the write, so a lost HTTP response can be replayed
    without running the mutation again. Error Responses must also roll back.
    """
    signature = inspect.signature(endpoint)
    hints = get_type_hints(endpoint)
    parameters = [
        p.replace(annotation=hints.get(p.name, p.annotation))
        for p in signature.parameters.values()
    ]
    parameters.append(inspect.Parameter(
        "_save_request", inspect.Parameter.KEYWORD_ONLY, annotation=Request
    ))

    @functools.wraps(endpoint)
    def wrapped(*args, **kwargs):
        from .routers.context import active_station

        request = kwargs.pop("_save_request", None)
        station = active_station(require_explicit=True)
        key = request.headers.get("X-Save-Request") if request else None
        if key and not re.fullmatch(r"[a-zA-Z0-9-]{16,80}", key):
            raise HTTPException(422, "保存请求编号无效。")
        namespace = "endpoint:" + endpoint.__name__
        digest = hashlib.sha256(json.dumps(
            jsonable_encoder({"args": args, "kwargs": kwargs}),
            sort_keys=True, ensure_ascii=False,
        ).encode()).hexdigest()
        try:
            with atomic_write_scope() as connection:
                if key:
                    previous = connection.execute(
                        "SELECT digest,response FROM report_save_receipts "
                        "WHERE station=? AND day=? AND request_id=?",
                        (station, namespace, key),
                    ).fetchone()
                    if previous:
                        if previous["digest"] != digest:
                            raise HTTPException(409, "同一保存编号不能用于不同内容。")
                        return json.loads(previous["response"])
                result = endpoint(*args, **kwargs)
                if isinstance(result, Response):
                    if result.status_code >= 400:
                        raise _RejectedResponse(result)
                    raise RuntimeError("保存接口必须返回JSON数据。")
                result = jsonable_encoder(result)
                encoded = json.dumps(result, ensure_ascii=False, allow_nan=False)
                if key:
                    connection.execute(
                        "INSERT INTO report_save_receipts"
                        "(station,day,request_id,digest,response) VALUES (?,?,?,?,?)",
                        (station, namespace, key, digest, encoded),
                    )
            return result
        except _RejectedResponse as exc:
            return exc.response

    # FastAPI needs concrete types because wraps preserves the original module's
    # future annotations, while this wrapper has a different globals dictionary.
    wrapped.__signature__ = signature.replace(
        parameters=parameters,
        return_annotation=hints.get("return", signature.return_annotation),
    )
    return wrapped
