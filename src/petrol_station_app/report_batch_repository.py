from __future__ import annotations

import sqlite3
from typing import Any
from .financial_rules import GENERATED_FINANCIAL_RULE_VERSION


class ReportBatchRepository:
    """Report-batch persistence used by source-change workflows."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def invalidate_for_business_days(
        self, station_name: str, business_dates: list[str], reason: str, completed_at: str
    ) -> dict[str, int]:
        dates = list(dict.fromkeys(business_dates))
        if not dates:
            return {"batches": 0, "preserved_files": 0}
        placeholders = ",".join("?" for _ in dates)
        preserved_files = int(
            self.connection.execute(
                f"""
                SELECT COUNT(*) AS count
                FROM report_files f
                JOIN report_batches b ON b.id = f.batch_id
                WHERE b.station_name = ? AND b.business_date IN ({placeholders})
                """,
                (station_name, *dates),
            ).fetchone()["count"]
        )
        batch_count = int(
            self.connection.execute(
                f"""
                SELECT COUNT(*) AS count
                FROM report_batches
                WHERE station_name = ? AND business_date IN ({placeholders}) AND status != 'invalidated'
                """,
                (station_name, *dates),
            ).fetchone()["count"]
        )
        self.connection.execute(
            f"""
            UPDATE report_batches
            SET status = 'invalidated', needs_regeneration = 1, failure_reason = ?, completed_at = ?
            WHERE station_name = ? AND business_date IN ({placeholders})
            """,
            (reason, completed_at, station_name, *dates),
        )
        return {"batches": batch_count, "preserved_files": preserved_files}

    def lifecycle_revision(self) -> int:
        row = self.connection.execute("SELECT revision FROM lifecycle_revision WHERE id = 1").fetchone()
        return int(row["revision"] if isinstance(row, sqlite3.Row) else row[0]) if row else 0

    def supports_config_version_binding(self) -> bool:
        columns = {
            str(row[1])
            for row in self.connection.execute("PRAGMA table_info(report_batches)").fetchall()
        }
        return "station_config_version_id" in columns

    def effective_config_version_id(self, station_name: str, as_of: str) -> int | None:
        """Return the normalized version in force, without borrowing another station.

        The report workflow also runs against a few focused legacy-schema test
        fixtures, so a database without the v8 tables simply has no binding.
        """
        tables = {
            str(row[0])
            for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            ).fetchall()
        }
        if not {"stations", "station_config_versions"} <= tables:
            return None
        row = self.connection.execute(
            """
            SELECT version.id
            FROM stations station
            JOIN station_config_versions version ON version.station_id = station.id
            WHERE station.station_name = ?
              AND version.status = 'published'
              AND version.effective_at <= ?
            ORDER BY version.effective_at DESC, version.version_no DESC
            LIMIT 1
            """,
            (station_name, as_of),
        ).fetchone()
        return int(row["id"] if isinstance(row, sqlite3.Row) else row[0]) if row else None

    def create_batch(
        self,
        values: tuple[Any, ...],
        *,
        status: str,
        completed_at: str,
        station_config_version_id: int | None = None,
        report_mode: str = 'legacy_unverified',
    ) -> int:
        if self.supports_config_version_binding():
            cursor = self.connection.execute(
                """
                INSERT INTO report_batches(
                    upload_id, filename, business_date, station_name, report_basis,
                    station_config_version_id, needs_regeneration, status, source_revision,
                    output_dir, failure_reason, completed_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, '', ?, ?)
                """,
                (
                    *values[:5],
                    station_config_version_id,
                    status,
                    *values[5:7],
                    completed_at,
                    values[7],
                ),
            )
            batch_id = int(cursor.lastrowid)
            self._bind_financial_rule(batch_id, report_mode)
            return batch_id
        cursor = self.connection.execute(
            """
            INSERT INTO report_batches(
                upload_id, filename, business_date, station_name, report_basis,
                needs_regeneration, status, source_revision, output_dir,
                failure_reason, completed_at, created_at
            ) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, '', ?, ?)
            """,
            (*values[:5], status, *values[5:7], completed_at, values[7]),
        )
        batch_id = int(cursor.lastrowid)
        self._bind_financial_rule(batch_id, report_mode)
        return batch_id

    def _bind_financial_rule(self, batch_id: int, report_mode: str) -> None:
        columns = {row[1] for row in self.connection.execute("PRAGMA table_info(report_batches)")}
        if "financial_rule_version" in columns:
            self.connection.execute(
                "UPDATE report_batches SET financial_rule_version = ? WHERE id = ?",
                (GENERATED_FINANCIAL_RULE_VERSION, batch_id),
            )
        if 'report_mode' in columns:
            self.connection.execute('UPDATE report_batches SET report_mode=? WHERE id=?', (report_mode, batch_id))

    def add_files(self, batch_id: int, files: list[tuple[Any, ...]]) -> None:
        self.connection.executemany(
            """
            INSERT INTO report_files(
                batch_id, report_type, filename, file_path, file_size, file_sha256, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            files,
        )

    def batch_state(self, batch_id: int) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT station_name, business_date, status, source_revision FROM report_batches WHERE id = ?", (batch_id,)
        ).fetchone()

    def mark_failed(self, batch_id: int, reason: str, completed_at: str, *, generating_only: bool) -> None:
        predicate = " AND status = 'generating'" if generating_only else ""
        self.connection.execute(
            f"""
            UPDATE report_batches
            SET status = 'failed', failure_reason = ?, completed_at = ?
            WHERE id = ?{predicate}
            """,
            (reason, completed_at, batch_id),
        )

    def mark_valid(self, batch_id: int, output_dir: str, completed_at: str) -> None:
        self.connection.execute(
            """
            UPDATE report_batches
            SET status = 'valid', output_dir = ?, failure_reason = '', completed_at = ?
            WHERE id = ?
            """,
            (output_dir, completed_at, batch_id),
        )

    def mark_identity_failure(self, batch_id: int, reason: str, completed_at: str) -> None:
        self.connection.execute(
            """
            UPDATE report_batches
            SET status = 'failed', needs_regeneration = 1, failure_reason = ?, completed_at = ?
            WHERE id = ? AND status = 'valid'
            """,
            (reason, completed_at, batch_id),
        )
