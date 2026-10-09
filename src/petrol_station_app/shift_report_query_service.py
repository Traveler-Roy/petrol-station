from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .database import connect, begin_read
from .import_revision_repository import ImportRevisionRepository
from .file_utils import business_date_text


class ShiftReportQueryRepository:
    """Shift-report read SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def for_business_day(self, station_name: str, business_date: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT r.*, d.business_date, COALESCE(v.revision,0) AS confirmation_revision
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            LEFT JOIN object_revisions v ON v.station_name=d.station_name AND v.business_date=d.business_date
                AND v.object_key='shift_report_confirmation'
            WHERE d.station_name = ? AND d.business_date = ?
            """,
            (station_name, business_date),
        ).fetchone()

    def for_business_days(self, station_name: str, business_dates: list[str]) -> list[sqlite3.Row]:
        placeholders = ",".join("?" for _ in business_dates)
        return self.connection.execute(
            f"""
            SELECT r.*, d.business_date, COALESCE(v.revision,0) AS confirmation_revision
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            LEFT JOIN object_revisions v ON v.station_name=d.station_name AND v.business_date=d.business_date
                AND v.object_key='shift_report_confirmation'
            WHERE d.station_name = ? AND r.station_name = ?
              AND d.business_date IN ({placeholders})
            """,
            (station_name, station_name, *business_dates),
        ).fetchall()

    def import_rows(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT r.id, r.filename, r.shift_label, r.shift_date, r.gun_payload_json,
                   r.created_at, d.business_date
            FROM shift_report_imports r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.station_name = ?
            ORDER BY r.created_at DESC, r.rowid DESC
            """,
            (station_name,),
        ).fetchall()


def shift_report_from_row(row: sqlite3.Row, business_date: str) -> dict[str, Any]:
    gun_payload = json.loads(str(row["gun_payload_json"] or "{}"))
    oil_payload = json.loads(str(row["oil_payload_json"] or "{}"))
    tank_payload = json.loads(str(row["tank_payload_json"] or "{}"))
    finance_payload = json.loads(str(row["finance_payload_json"] or "{}"))
    return {
        "id": str(row["id"]),
        "business_date": business_date,
        "station_name": str(row["station_name"]),
        "filename": str(row["filename"]),
        "file_hash": str(row["file_hash"]),
        "stored_path": str(row["stored_path"]),
        "shift_label": str(row["shift_label"]),
        "shift_date": str(row["shift_date"]),
        "shift_start": str(row["shift_start"]),
        "shift_end": str(row["shift_end"]),
        "report_station_name": str(row["report_station_name"]),
        "guns": gun_payload.get("guns") or [],
        "gun_total": gun_payload.get("total") or {},
        "oils": oil_payload.get("oils") or [],
        "oil_total": oil_payload.get("total") or {},
        "tanks": tank_payload.get("tanks") or [],
        "tank_total": tank_payload.get("total") or {},
        "finance": finance_payload.get("rows") or [],
        "finance_total": finance_payload.get("total") or {},
        "warnings": json.loads(str(row["warnings_json"] or "[]")),
        "created_at": str(row["created_at"]),
        "confirmation_revision": int(row['confirmation_revision']) if 'confirmation_revision' in row.keys() else 0,
    }


class ShiftReportQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def for_business_day(self, business_date: str, station_name: str) -> dict[str, Any] | None:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            row = ShiftReportQueryRepository(connection).for_business_day(station_name, business_date)
        return shift_report_from_row(row, business_date) if row else None

    def replacement_for_business_day(self, business_date: str, station_name: str) -> dict | None:
        with self.connection_factory() as connection:
            begin_read(connection)
            row=ShiftReportQueryRepository(connection).for_business_day(station_name,business_date)
            if row is None:return None
            snapshot=ImportRevisionRepository(connection).snapshot(row['id'],station_name,'shift_report')
            return {'source_id':row['id'],'filename':row['filename'],'business_date':business_date,
                'expected_revision':ImportRevisionRepository.revision(snapshot),
                'confirmation_revision':row['confirmation_revision']}

    def for_business_days(self, business_dates: list[str], station_name: str) -> dict[str, dict[str, Any]]:
        dates = sorted({business_date_text(day) for day in business_dates})
        if len(dates) > 400:
            return {
                day: value
                for start in range(0, len(dates), 400)
                for day, value in self.for_business_days(dates[start:start + 400], station_name).items()
            }
        if not dates:
            return {}
        with self.connection_factory() as connection:
            rows = ShiftReportQueryRepository(connection).for_business_days(station_name, dates)
        return {str(row["business_date"]): shift_report_from_row(row, str(row["business_date"])) for row in rows}

    def list_imports(self, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_read(connection)
            rows = ShiftReportQueryRepository(connection).import_rows(station_name)
            revisions = {str(row['id']): ImportRevisionRepository.revision(
                ImportRevisionRepository(connection).snapshot(str(row['id']), station_name, 'shift_report')) for row in rows}
        result = []
        for row in rows:
            try:
                gun_count = len(json.loads(str(row["gun_payload_json"] or "{}")).get("guns") or [])
            except json.JSONDecodeError:
                gun_count = 0
            result.append(
                {
                    "id": str(row["id"]),
                    "revision": revisions[str(row['id'])],
                    "filename": str(row["filename"]),
                    "business_date": str(row["business_date"]),
                    "shift_date": str(row["shift_date"]),
                    "shift_label": str(row["shift_label"]),
                    "gun_count": gun_count,
                    "created_at": str(row["created_at"]),
                }
            )
        return result
