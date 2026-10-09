from __future__ import annotations

import sqlite3


class BusinessDayRepository:
    """Business-day persistence shared by workflow application services."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def ensure_day(self, station_name: str, business_date: str, current: str) -> int:
        self.connection.execute(
            """
            INSERT INTO business_days(station_name, business_date, status, created_at, updated_at)
            VALUES (?, ?, 'open', ?, ?)
            ON CONFLICT(station_name, business_date) DO UPDATE SET updated_at = excluded.updated_at
            """,
            (station_name, business_date, current, current),
        )
        row = self.connection.execute(
            "SELECT id FROM business_days WHERE station_name = ? AND business_date = ?",
            (station_name, business_date),
        ).fetchone()
        return int(row["id"])
