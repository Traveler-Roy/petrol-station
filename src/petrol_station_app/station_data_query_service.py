from __future__ import annotations

import sqlite3
from typing import Any, Callable

from .database import connect
from .order_import_query_service import OrderImportQueryService
from .station_settings_service import StationSettingsService


class StationDataQueryRepository:
    """Cross-domain station data existence queries. No transaction ownership."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def has_data(self, station_name: str) -> bool:
        for table in ("order_import_batches", "shift_report_imports", "report_batches", "customer_followups"):
            if self.connection.execute(
                f"SELECT 1 FROM {table} WHERE station_name = ? LIMIT 1", (station_name,)
            ).fetchone():
                return True
        for table in ("order_records", "shift_sessions", "customer_references", "manual_supplements"):
            if self.connection.execute(
                f"""
                SELECT 1 FROM {table} r JOIN business_days d ON d.id = r.business_day_id
                WHERE d.station_name = ? LIMIT 1
                """,
                (station_name,),
            ).fetchone():
                return True
        return False


class StationDataQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def has_data(self, station_name: str) -> bool:
        with self.connection_factory() as connection:
            return StationDataQueryRepository(connection).has_data(station_name)

    def stations_with_counts(self) -> list[dict[str, Any]]:
        """List configured stations with their order-bearing business-day counts."""
        settings = StationSettingsService(self.connection_factory).get()
        counts = OrderImportQueryService(self.connection_factory).station_counts()
        return [
            {
                "station_name": name,
                "business_day_count": counts.get(name, 0),
                "active": name == settings["active_station"],
            }
            for name in settings["stations"]
        ]
