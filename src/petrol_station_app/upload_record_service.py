from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .database import connect, now_text
from .file_utils import business_date_text, relative_path
from .operation_log_repository import OperationLogRepository


class UploadRecordRepository:
    """Upload-record SQL operations. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def find(self, upload_id: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT upload_id, filename, stored_path, business_date, validation_json, summary_json, created_at "
            "FROM upload_batches WHERE upload_id = ?",
            (upload_id,),
        ).fetchone()

    def latest_id(self) -> str | None:
        row = self.connection.execute(
            "SELECT upload_id FROM upload_batches ORDER BY business_date DESC, created_at DESC, rowid DESC LIMIT 1"
        ).fetchone()
        return str(row["upload_id"]) if row else None

    def latest_id_for_date(self, business_date: str) -> str | None:
        row = self.connection.execute(
            "SELECT upload_id FROM upload_batches WHERE business_date = ? ORDER BY created_at DESC, rowid DESC LIMIT 1",
            (business_date,),
        ).fetchone()
        return str(row["upload_id"]) if row else None

    def latest_day_rows(self, limit: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT business_date, upload_id, filename, created_at
            FROM upload_batches
            WHERE rowid IN (SELECT MAX(rowid) FROM upload_batches GROUP BY business_date)
            ORDER BY business_date DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    def dashboard_rows(self, limit: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT upload_id, business_date, summary_json
            FROM upload_batches
            ORDER BY business_date DESC, created_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()

    def save(
        self,
        upload_id: str,
        filename: str,
        stored_path: str,
        business_date: str,
        validation: dict[str, Any],
        summary: dict[str, Any],
        created_at: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT OR REPLACE INTO upload_batches(
                upload_id, filename, stored_path, business_date, validation_json, summary_json, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                upload_id,
                filename,
                stored_path,
                business_date,
                json.dumps(validation, ensure_ascii=False),
                json.dumps(summary, ensure_ascii=False),
                created_at,
            ),
        )


class UploadRecordService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    @staticmethod
    def _record(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if not row:
            return None
        data = dict(row)
        for key in ("validation_json", "summary_json"):
            try:
                data[key.replace("_json", "")] = json.loads(str(data.get(key) or "{}"))
            except json.JSONDecodeError:
                data[key.replace("_json", "")] = {}
        return data

    def get(self, upload_id: str) -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            return self._record(UploadRecordRepository(connection).find(upload_id))

    def latest(self) -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            repository = UploadRecordRepository(connection)
            upload_id = repository.latest_id()
            return self._record(repository.find(upload_id)) if upload_id else None

    def for_business_date(self, business_date: str) -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            repository = UploadRecordRepository(connection)
            upload_id = repository.latest_id_for_date(business_date_text(business_date))
            return self._record(repository.find(upload_id)) if upload_id else None

    def days(self, limit: int = 120) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = UploadRecordRepository(connection).latest_day_rows(limit)
        return [
            {
                "business_date": str(row["business_date"]),
                "upload_id": str(row["upload_id"]),
                "filename": str(row["filename"]),
                "time": str(row["created_at"]),
            }
            for row in rows
        ]

    def dashboard_history(self, limit: int = 30) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = UploadRecordRepository(connection).dashboard_rows(limit)
        records = []
        for row in rows:
            try:
                summary = json.loads(str(row["summary_json"] or "{}"))
            except json.JSONDecodeError:
                summary = {}
            records.append(
                {"upload_id": str(row["upload_id"]), "business_date": str(row["business_date"]), "summary": summary}
            )
        return list(reversed(records))

    def history_records(self, limit: int = 120) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            repository = UploadRecordRepository(connection)
            rows = repository.latest_day_rows(limit)
            return [
                record
                for row in rows
                for record in [self._record(repository.find(str(row["upload_id"]))) ]
                if record
            ]

    def record(
        self,
        upload_id: str,
        filename: str | None,
        stored_path: Any,
        business_date: Any,
        validation: dict[str, Any],
        summary: dict[str, Any] | None = None,
    ) -> None:
        stored_text = relative_path(stored_path) if isinstance(stored_path, Path) else str(stored_path)
        with self.connection_factory() as connection:
            repository = UploadRecordRepository(connection)
            repository.save(
                upload_id,
                filename or "",
                stored_text,
                business_date_text(business_date),
                validation,
                summary or {},
                self.now(),
            )
            OperationLogRepository(connection).add(
                "order_upload_validated",
                f"订单明细已校验通过：{filename or upload_id}",
                "info",
                self.now(),
            )
