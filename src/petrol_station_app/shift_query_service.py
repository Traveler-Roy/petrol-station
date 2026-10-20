from __future__ import annotations

import sqlite3
from typing import Any, Callable

from .database import connect


class ShiftQueryRepository:
    """Shift read SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def session_for_business_day(self, station_name: str, business_date: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT s.*, d.status AS business_day_status
            FROM shift_sessions s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            """,
            (station_name, business_date),
        ).fetchone()

    def gun_rows(self, session_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT gun_no, oil, start_meter, end_meter, returned_liters, note,
                   handover_status, takeover_status
            FROM shift_gun_readings
            WHERE session_id = ?
            ORDER BY gun_no
            """,
            (session_id,),
        ).fetchall()

    def tank_rows(self, session_id: int) -> list[sqlite3.Row]:
        # Draft saves insert the complete list in its displayed order. Reading
        # by insertion identity keeps newly inserted rows at their chosen place.
        return self.connection.execute(
            """
            SELECT tank_no, oil, opening_total_height, opening_water_height, opening_liters,
                   incoming_liters, transfer_liters, closing_total_height, closing_liters
            FROM shift_tank_readings
            WHERE session_id = ?
            ORDER BY rowid
            """,
            (session_id,),
        ).fetchall()

    def object_revision(self, station_name: str, business_date: str, object_key: str) -> int:
        row = self.connection.execute(
            """
            SELECT revision
            FROM object_revisions
            WHERE station_name = ? AND business_date = ? AND object_key = ?
            """,
            (station_name, business_date, object_key),
        ).fetchone()
        return int(row["revision"]) if row else 0


class ShiftQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def for_business_day(
        self,
        business_date: str,
        station_name: str,
        object_key: str,
    ) -> dict[str, Any] | None:
        with self.connection_factory() as connection:
            return self.in_connection(connection, business_date, station_name, object_key)

    @staticmethod
    def in_connection(connection, business_date, station_name, object_key):
        repository = ShiftQueryRepository(connection)
        session = repository.session_for_business_day(station_name, business_date)
        if not session:
            return None
        guns = repository.gun_rows(int(session["id"]))
        tanks = repository.tank_rows(int(session["id"]))
        revision = repository.object_revision(station_name, business_date, object_key)
        return {
            "business_date": business_date,
            "status": str(session["status"]),
            "business_day_status": str(session["business_day_status"]),
            "revision": revision,
            "shift_start": session["shift_start"] or "",
            "shift_end": session["shift_end"] or "",
            "handover_leader": session["handover_leader"] or "",
            "handover_employee_id": session["handover_employee_id"] or "",
            "takeover_leader": session["takeover_leader"] or "",
            "takeover_employee_id": session["takeover_employee_id"] or "",
            "cash_actual": session["cash_actual"],
            "return_reason": session["return_reason"] or "",
            "gun_rows": [dict(row) for row in guns],
            "tank_rows": [dict(row) for row in tanks],
        }
