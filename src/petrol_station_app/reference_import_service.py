from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any, Callable

from .business_day_repository import BusinessDayRepository
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text
from .file_utils import business_date_text, relative_path
from .operation_log_repository import OperationLogRepository


class ReferenceImportRepository:
    """Customer-reference SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def upsert(
        self,
        business_day_id: int,
        report_type: str,
        filename: str,
        file_hash: str,
        stored_path: str,
        summary: dict[str, Any],
        imported_at: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO customer_references(
                business_day_id, report_type, filename, file_hash, stored_path, summary_json, imported_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(business_day_id, report_type, file_hash) DO UPDATE SET
                filename = excluded.filename,
                stored_path = excluded.stored_path,
                summary_json = excluded.summary_json,
                imported_at = excluded.imported_at
            """,
            (
                business_day_id,
                report_type,
                filename,
                file_hash,
                stored_path,
                json.dumps(summary, ensure_ascii=False),
                imported_at,
            ),
        )

    def for_business_day(self, station_name: str, business_date: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT r.report_type, r.filename, r.stored_path, r.summary_json, r.imported_at
            FROM customer_references r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY r.id DESC
            """,
            (station_name, business_date),
        ).fetchall()


class ReferenceImportService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    def record(
        self,
        business_date: str,
        filename: str,
        file_hash: str,
        stored_path: Path,
        reference: dict[str, Any],
        station_name: str,
        require_active_station: bool = False,
    ) -> None:
        report_type = str(reference["report_type"])
        summary = dict(reference["summary"])
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            if require_active_station:
                begin_station_write(connection, station_name)
            assert_business_dates_writable(connection, station_name, [business_date], allow_initial=not require_active_station)
            business_day_id = BusinessDayRepository(connection).ensure_day(station_name, business_date, self.now())
            ReferenceImportRepository(connection).upsert(
                business_day_id,
                report_type,
                filename,
                file_hash,
                relative_path(stored_path),
                summary,
                self.now(),
            )
            OperationLogRepository(connection).add(
                "customer_reference_imported",
                f"{business_date} 导入只读{report_type}对照表",
                "info",
                self.now(),
            )

    def for_business_day(self, business_date: str, station_name: str) -> dict[str, dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = ReferenceImportRepository(connection).for_business_day(
                station_name, business_date_text(business_date)
            )
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            report_type = str(row["report_type"])
            if report_type in result:
                continue
            result[report_type] = {
                "filename": str(row["filename"]),
                "stored_path": str(row["stored_path"]),
                "imported_at": str(row["imported_at"]),
                "summary": json.loads(str(row["summary_json"])),
                "read_only": True,
            }
        return result
