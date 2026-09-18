from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Callable

from . import paths
from .database import connect, now_text
from .file_identity import file_sha256
from .file_utils import business_date_text
from .report_batch_repository import ReportBatchRepository
from .report_batch_workflow_service import ReportBatchWorkflowService


class ReportBatchQueryRepository:
    """Report-batch read SQL. This repository owns no transaction."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def history_batches(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT id, upload_id, filename, business_date, report_basis, needs_regeneration,
                   status, source_revision, failure_reason, completed_at, created_at
            FROM report_batches WHERE station_name = ? ORDER BY id DESC LIMIT 100
            """,
            (station_name,),
        ).fetchall()

    def history_files(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT batch_id, report_type, filename, file_path FROM report_files
            WHERE batch_id IN (
                SELECT id FROM report_batches WHERE station_name = ? ORDER BY id DESC LIMIT 100
            ) ORDER BY id
            """,
            (station_name,),
        ).fetchall()

    def matching_files(
        self, station_name: str, filename: str, upload_id: str | None
    ) -> list[sqlite3.Row]:
        clauses = ["b.station_name = ?", "f.filename = ?"]
        params: list[Any] = [station_name, filename]
        if upload_id is not None:
            clauses.append("b.upload_id = ?")
            params.append(upload_id)
        return self.connection.execute(
            f"""
            SELECT b.id, b.business_date, b.needs_regeneration, b.status,
                   f.file_path, f.file_size, f.file_sha256
            FROM report_batches b JOIN report_files f ON f.batch_id = b.id
            WHERE {' AND '.join(clauses)} ORDER BY b.id DESC, f.id DESC
            """,
            params,
        ).fetchall()

    def latest_batch_id(self, station_name: str, business_date: str) -> int | None:
        row = self.connection.execute(
            "SELECT MAX(id) AS id FROM report_batches WHERE station_name = ? AND business_date = ?",
            (station_name, business_date),
        ).fetchone()
        return int(row["id"]) if row and row["id"] is not None else None

    def latest_batches(self, station_name: str, business_dates: list[str]) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
        placeholders = ",".join("?" for _ in business_dates)
        params = (station_name, *business_dates)
        batches = self.connection.execute(
            f"""
            SELECT * FROM report_batches WHERE id IN (
                SELECT MAX(id) FROM report_batches
                WHERE station_name = ? AND business_date IN ({placeholders})
                GROUP BY business_date
            )
            """,
            params,
        ).fetchall()
        files = self.connection.execute(
            f"""
            SELECT f.* FROM report_files f JOIN report_batches b ON b.id = f.batch_id
            WHERE b.id IN (
                SELECT MAX(id) FROM report_batches
                WHERE station_name = ? AND business_date IN ({placeholders})
                GROUP BY business_date
            )
            """,
            params,
        ).fetchall()
        return batches, files

    def source_paths(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT stored_path AS path FROM order_import_batches WHERE station_name = ?
            UNION SELECT r.stored_path FROM shift_report_imports r
              JOIN business_days d ON d.id = r.business_day_id WHERE d.station_name = ?
            UNION SELECT r.stored_path FROM customer_references r
              JOIN business_days d ON d.id = r.business_day_id WHERE d.station_name = ?
            """,
            (station_name,) * 3,
        ).fetchall()

    def latest_valid_report_files(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT b.id, f.file_path AS path, f.file_size, f.file_sha256
            FROM report_files f JOIN report_batches b ON b.id = f.batch_id
            WHERE b.station_name = ? AND b.needs_regeneration = 0 AND b.status = 'valid'
              AND b.id = (
                SELECT MAX(b2.id) FROM report_batches b2
                WHERE b2.station_name = b.station_name AND b2.business_date = b.business_date
              )
            """,
            (station_name,),
        ).fetchall()


class ReportBatchQueryService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    def source_revision(self) -> int:
        """Return the transaction revision used as the report-generation consistency fence."""
        with self.connection_factory() as connection:
            return ReportBatchRepository(connection).lifecycle_revision()

    def history(self, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            batches = ReportBatchQueryRepository(connection).history_batches(station_name)
            files = ReportBatchQueryRepository(connection).history_files(station_name)
        grouped: dict[int, dict[str, str]] = {}
        grouped_paths: dict[int, dict[str, str]] = {}
        for row in files:
            grouped.setdefault(int(row["batch_id"]), {})[str(row["report_type"])] = str(row["filename"])
            grouped_paths.setdefault(int(row["batch_id"]), {})[str(row["report_type"])] = str(row["file_path"])
        return [
            {
                "upload_id": str(row["upload_id"]), "filename": str(row["filename"]),
                "business_date": str(row["business_date"]), "report_basis": str(row["report_basis"]),
                "needs_regeneration": bool(row["needs_regeneration"]), "status": str(row["status"]),
                "source_revision": int(row["source_revision"]), "failure_reason": str(row["failure_reason"]),
                "completed_at": str(row["completed_at"]), "time": str(row["created_at"]),
                "reports": grouped.get(int(row["id"]), {}),
                "report_paths": grouped_paths.get(int(row["id"]), {}),
                "folder": str((paths.application_root() / next(iter(grouped_paths.get(int(row["id"]), {}).values()), "")).parent)
                if grouped_paths.get(int(row["id"])) else "",
            }
            for row in batches
        ]

    def registered_file(
        self, filename: str, station_name: str, batch_id: str | int | None, upload_id: str | None
    ) -> tuple[dict[str, Any] | None, int | None]:
        with self.connection_factory() as connection:
            repository = ReportBatchQueryRepository(connection)
            rows = repository.matching_files(station_name, filename, upload_id)
            if batch_id is not None:
                rows = [
                    row for row in rows
                    if (
                        row["id"] == batch_id
                        if isinstance(batch_id, int)
                        else Path(str(row["file_path"])).parent.name == str(batch_id)
                    )
                ]
            if not rows:
                return None, None
            row = rows[0]
            latest = repository.latest_batch_id(station_name, str(row["business_date"]))
        return dict(row), latest

    def latest_for_business_days(self, station_name: str, business_dates: list[str]) -> dict[str, dict[str, Any]]:
        dates = sorted({business_date_text(day) for day in business_dates})
        if len(dates) > 400:
            return {
                day: value
                for start in range(0, len(dates), 400)
                for day, value in self.latest_for_business_days(station_name, dates[start:start + 400]).items()
            }
        if not dates:
            return {}
        with self.connection_factory() as connection:
            batches, files = ReportBatchQueryRepository(connection).latest_batches(station_name, dates)
        grouped: dict[int, list[sqlite3.Row]] = {}
        for row in files:
            grouped.setdefault(int(row["batch_id"]), []).append(row)
        result: dict[str, dict[str, Any]] = {}
        for row in batches:
            batch_files = grouped.get(int(row["id"]), [])
            report_paths = {str(item["report_type"]): str(item["file_path"]) for item in batch_files}
            result[str(row["business_date"])] = {
                "upload_id": row["upload_id"], "filename": row["filename"], "business_date": row["business_date"],
                "report_basis": row["report_basis"], "needs_regeneration": bool(row["needs_regeneration"]),
                "status": row["status"], "source_revision": int(row["source_revision"]),
                "failure_reason": row["failure_reason"], "completed_at": row["completed_at"],
                "time": row["created_at"], "reports": {str(item["report_type"]): item["filename"] for item in batch_files},
                "report_paths": report_paths,
                "folder": str((paths.application_root() / next(iter(report_paths.values()))).parent) if report_paths else "",
            }
        return result

    def _validate_file_identity(self, row: dict[str, Any], path: Path) -> str:
        expected_size = int(row["file_size"])
        expected_hash = str(row["file_sha256"] or "")
        if expected_size < 0 or not expected_hash:
            return "报表文件没有已登记的身份信息，请重新生成。"
        if not path.is_file():
            return "报表文件已缺失，请重新生成。"
        if path.stat().st_size != expected_size or file_sha256(path) != expected_hash:
            return "报表文件已被外部修改，拒绝按原批次下载，请重新生成。"
        return ""

    def _persist_identity_failure(self, batch_id: int, reason: str) -> None:
        ReportBatchWorkflowService(self.connection_factory, self.now).fail_identity(batch_id, reason)

    def registered_report_file(
        self,
        filename: str,
        station_name: str,
        batch_id: str | int | None = None,
        upload_id: str | None = None,
    ) -> Path | None:
        """Resolve registered report downloads; a stale match is an explicit conflict.

        batch_id is the output folder basename used by existing download URLs (or
        the numeric database batch id). No filesystem glob or cross-station fallback.
        """
        row, latest = self.registered_file(filename, station_name, batch_id, upload_id)
        if row is None:
            return None
        if row['needs_regeneration'] or row['status'] != 'valid' or row['id'] != latest:
            raise ValueError('报表来源已变更或已有新版本，请重新生成后下载。')
        path = (paths.application_root() / str(row['file_path'])).resolve()
        reason = self._validate_file_identity(row, path)
        if reason:
            self._persist_identity_failure(int(row['id']), reason)
            raise ValueError(reason)
        return path

    def resolve_registered_file(self, file_path: str | Path, station_name: str) -> Path | None:
        """Only registered station sources and current, non-stale report files are public."""
        candidate = (paths.application_root() / str(file_path)).resolve()
        roots = (paths.uploads_dir().resolve(), paths.reports_dir().resolve())
        if not any(root in candidate.parents for root in roots):
            return None
        source_rows, report_rows = self.file_candidates(station_name)
        if any((paths.application_root() / row['path']).resolve() == candidate for row in source_rows):
            return candidate if candidate.is_file() else None
        report_row = next(
            (row for row in report_rows if (paths.application_root() / row['path']).resolve() == candidate),
            None,
        )
        if report_row is None:
            return None
        reason = self._validate_file_identity(report_row, candidate)
        if reason:
            self._persist_identity_failure(int(report_row['id']), reason)
            return None
        return candidate

    def file_candidates(self, station_name: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        with self.connection_factory() as connection:
            repository = ReportBatchQueryRepository(connection)
            return (
                [dict(row) for row in repository.source_paths(station_name)],
                [dict(row) for row in repository.latest_valid_report_files(station_name)],
            )
