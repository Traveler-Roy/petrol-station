"""Local startup decisions; no business data is exposed before initialization."""
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, StrictBool, Field

from ..data_lifecycle import prepare_startup, perform_startup_action

router = APIRouter()


class StartupAction(BaseModel):
    action: str
    expected_token: str = Field(..., min_length=64, max_length=64)
    confirmed: StrictBool = False


@router.get("/api/startup")
def get_startup() -> dict:
    return prepare_startup()


@router.post("/api/startup")
def change_startup(payload: StartupAction, request: Request) -> dict:
    origin = request.headers.get("origin")
    if (request.headers.get("sec-fetch-site") == "cross-site"
            or not origin or urlsplit(origin).netloc != request.headers.get("host")):
        raise HTTPException(403, "请在本机程序的启动页操作。")
    if not payload.confirmed:
        raise HTTPException(422, "请先确认已关闭其他版本程序，并了解本次操作范围。")
    try:
        return perform_startup_action(payload.action, payload.expected_token)
    except Exception as exc:
        raise HTTPException(409, str(exc)) from exc
