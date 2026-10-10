from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .database import connect, begin_read
from .import_revision_repository import ImportRevisionRepository
from .file_utils import business_date_text


class OrderImportQueryRepository:
    """Order-import read SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def hashes(self, station_name: str, file_hashes: list[str]) -> set[str]:
        placeholders = ",".join("?" for _ in file_hashes)
        params = (station_name, *file_hashes)
        found: set[str] = set()
        for table in ("order_import_batches", "shift_report_imports"):
            rows = self.connection.execute(
                f"SELECT file_hash FROM {table} WHERE station_name = ? AND file_hash IN ({placeholders})",
                params,
            ).fetchall()
            found.update(str(row["file_hash"]) for row in rows)
        rows = self.connection.execute(
            f"""
            SELECT r.file_hash
            FROM customer_references r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.file_hash IN ({placeholders})
            """,
            params,
        ).fetchall()
        found.update(str(row["file_hash"]) for row in rows)
        return found

    def batches(self, station_name: str) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
        batches = self.connection.execute(
            """
            SELECT id, filename, created_at
            FROM order_import_batches
            WHERE station_name = ?
            ORDER BY created_at DESC, rowid DESC
            """,
            (station_name,),
        ).fetchall()
        counts = self.connection.execute(
            """
            SELECT r.import_batch_id, d.business_date, r.order_type, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ?
            GROUP BY r.import_batch_id, d.business_date, r.order_type
            """,
            (station_name,),
        ).fetchall()
        return batches, counts

    def source_batches(self, station_name: str, business_date: str) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
        order_rows = self.connection.execute(
            """
            SELECT b.id, b.filename, b.created_at, r.order_type, COUNT(*) AS count
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            JOIN order_import_batches b ON b.id = r.import_batch_id
            WHERE d.station_name = ? AND d.business_date = ?
            GROUP BY b.id, r.order_type
            ORDER BY b.created_at, b.rowid
            """,
            (station_name, business_date),
        ).fetchall()
        shift_rows = self.connection.execute(
            """
            SELECT r.id, r.filename, r.shift_date, r.gun_payload_json, r.created_at
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.station_name = ? AND d.business_date = ?
            ORDER BY r.created_at, r.rowid
            """,
            (station_name, business_date),
        ).fetchall()
        return order_rows, shift_rows

    def station_counts(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT d.station_name, COUNT(*) AS count
            FROM business_days d
            WHERE EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            GROUP BY d.station_name
            """
        ).fetchall()

    def metadata(self, station_name: str, file_hashes: list[str]) -> dict[str, list[sqlite3.Row]]:
        placeholders = ",".join("?" for _ in file_hashes)
        params = (station_name, *file_hashes)
        queries = {
            "order": f"""
                SELECT b.file_hash, d.business_date
                FROM order_import_batches b
                LEFT JOIN order_records r ON r.import_batch_id = b.id
                LEFT JOIN business_days d ON d.id = r.business_day_id AND d.station_name = b.station_name
                WHERE b.station_name = ? AND b.file_hash IN ({placeholders})
            """,
            "shift_report": f"""
                SELECT r.file_hash, d.business_date
                FROM shift_report_imports r
                JOIN business_days d ON d.id = r.business_day_id
                WHERE d.station_name = ? AND r.file_hash IN ({placeholders})
            """,
            "reference": f"""
                SELECT r.file_hash, d.business_date
                FROM customer_references r
                JOIN business_days d ON d.id = r.business_day_id
                WHERE d.station_name = ? AND r.file_hash IN ({placeholders})
            """,
        }
        return {kind: self.connection.execute(query, params).fetchall() for kind, query in queries.items()}


class OrderImportQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def existing_hashes(self, file_hashes: list[str], station_name: str) -> set[str]:
        hashes = {str(value) for value in file_hashes if str(value)}
        if len(hashes) > 400:
            ordered = sorted(hashes)
            return set().union(
                *(
                    self.existing_hashes(ordered[start:start + 400], station_name)
                    for start in range(0, len(ordered), 400)
                )
            )
        if not hashes:
            return set()
        with self.connection_factory() as connection:
            return OrderImportQueryRepository(connection).hashes(station_name, sorted(hashes))

    def list_batches(self, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_read(connection)
            batches, rows = OrderImportQueryRepository(connection).batches(station_name)
            revisions = {str(row['id']): ImportRevisionRepository.revision(
                ImportRevisionRepository(connection).snapshot(str(row['id']), station_name, 'order')) for row in batches}
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            batch = grouped.setdefault(
                str(row["import_batch_id"]),
                {"business_dates": set(), "order_counts": {"fuel": 0, "recharge": 0, "store": 0}},
            )
            batch["business_dates"].add(str(row["business_date"]))
            batch["order_counts"][str(row["order_type"])] += int(row["count"])
        result = []
        for row in batches:
            aggregate = grouped.get(
                str(row["id"]),
                {"business_dates": set(), "order_counts": {"fuel": 0, "recharge": 0, "store": 0}},
            )
            order_counts = aggregate["order_counts"]
            result.append(
                {
                    "id": str(row["id"]),
                    "revision": revisions[str(row['id'])],
                    "filename": str(row["filename"]),
                    "created_at": str(row["created_at"]),
                    "business_dates": sorted(aggregate["business_dates"]),
                    "order_counts": {**order_counts, "total": sum(order_counts.values())},
                }
            )
        return result

    def source_batches(self, business_date: str, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_read(connection)
            rows, shift_rows = OrderImportQueryRepository(connection).source_batches(
                station_name, business_date_text(business_date)
            )
            revisions = {str(row['id']): ImportRevisionRepository.revision(
                ImportRevisionRepository(connection).snapshot(str(row['id']), station_name, kind))
                for kind, sources in [('order', rows), ('shift_report', shift_rows)] for row in sources}
        grouped: dict[str, dict[str, Any]] = {}
        for row in rows:
            batch = grouped.setdefault(
                str(row["id"]),
                {
                    "kind": "order",
                    "id": str(row["id"]),
                    "revision": revisions[str(row['id'])],
                    "filename": str(row["filename"]),
                    "created_at": str(row["created_at"]),
                    "order_counts": {"fuel": 0, "recharge": 0, "store": 0},
                },
            )
            batch["order_counts"][str(row["order_type"])] += int(row["count"])
        batches = [
            {**batch, "order_counts": {**batch["order_counts"], "total": sum(batch["order_counts"].values())}}
            for batch in grouped.values()
        ]
        for row in shift_rows:
            try:
                gun_count = len(json.loads(str(row["gun_payload_json"] or "{}")).get("guns") or [])
            except json.JSONDecodeError:
                gun_count = 0
            batches.append(
                {
                    "kind": "shift_report",
                    "id": str(row["id"]),
                    "revision": revisions[str(row['id'])],
                    "filename": str(row["filename"]),
                    "created_at": str(row["created_at"]),
                    "shift_date": str(row["shift_date"]),
                    "gun_count": gun_count,
                }
            )
        return sorted(batches, key=lambda item: str(item["created_at"]))

    def station_counts(self) -> dict[str, int]:
        with self.connection_factory() as connection:
            rows = OrderImportQueryRepository(connection).station_counts()
        return {str(row["station_name"]): int(row["count"]) for row in rows}

    def existing_metadata(self, file_hashes: list[str], station_name: str) -> dict[str, dict[str, Any]]:
        hashes = {str(value) for value in file_hashes if str(value)}
        if len(hashes) > 400:
            ordered = sorted(hashes)
            return {
                key: value
                for start in range(0, len(ordered), 400)
                for key, value in self.existing_metadata(ordered[start:start + 400], station_name).items()
            }
        if not hashes:
            return {}
        with self.connection_factory() as connection:
            grouped_rows = OrderImportQueryRepository(connection).metadata(station_name, sorted(hashes))
        result: dict[str, dict[str, Any]] = {}
        for kind, rows in grouped_rows.items():
            for row in rows:
                item = result.setdefault(str(row["file_hash"]), {"kind": kind, "business_dates": []})
                business_date = row["business_date"]
                if business_date and business_date not in item["business_dates"]:
                    item["business_dates"].append(business_date)
        for item in result.values():
            item["business_dates"].sort()
        return result
