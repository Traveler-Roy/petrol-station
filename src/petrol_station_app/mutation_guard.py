"""Shared policy for explicit, auditable modifications to saved business facts."""
from __future__ import annotations

import sqlite3
from typing import Any

from .revision_service import RevisionConflictError, RevisionService


def require_saved_edit(connection: sqlite3.Connection, revisions: RevisionService,
                       station_name: str, business_date: str, object_key: str,
                       expected_revision: int | None, reason: str,
                       current_value: Any) -> str:
    clean_reason = str(reason or "").strip()
    if not clean_reason:
        raise ValueError("修改已保存数据必须填写本次修改原因。")
    if expected_revision is None:
        raise RevisionConflictError(
            "修改已保存数据必须提供当前修订号，请刷新后重试。",
            current_revision=revisions.object_revision_in_connection(
                connection, station_name, business_date, object_key),
            current_value=current_value,
        )
    revisions.enforce_in_connection(connection, station_name, business_date,
                                    object_key, expected_revision, current_value)
    return clean_reason
