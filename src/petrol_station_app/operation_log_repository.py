from __future__ import annotations

import sqlite3
from typing import Any, Callable

from .database import connect, now_text


class OperationLogRepository:
    """Operation-log SQL operations. Callers own the connection transaction."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def add(self, action: str, detail: str, level: str, created_at: str) -> None:
        self.connection.execute(
            "INSERT INTO operation_logs(created_at, action, detail, level) VALUES (?, ?, ?, ?)",
            (created_at, action, detail, level),
        )

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT created_at, action, detail, level
            FROM operation_logs
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [
            {
                "time": str(row["created_at"]),
                "action": str(row["action"]),
                "detail": str(row["detail"]),
                "level": str(row["level"]),
            }
            for row in rows
        ]


class OperationLogService:
    """Operation-log application entry; owns its own connection per call."""

    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    def add(self, action: str, detail: str, level: str = "info") -> dict[str, Any]:
        created_at = self.now()
        with self.connection_factory() as connection:
            OperationLogRepository(connection).add(action, detail, level, created_at)
        return {"time": created_at, "action": action, "detail": detail, "level": level}

    def recent(self, limit: int = 200) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            return OperationLogRepository(connection).recent(limit)
