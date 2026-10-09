"""Transaction boundary for HTTP import workflows and station lifecycle checks."""
from __future__ import annotations

import sqlite3

from .database import begin_immediate
from .station_settings_service import StationSettingsRepository


def begin_station_write(connection: sqlite3.Connection, station_name: str) -> None:
    if not connection.in_transaction:
        begin_immediate(connection)
    station = StationSettingsRepository(connection).station(station_name)
    if station is None or station["retired_at"]:
        raise ValueError("站点不存在或已停用，请刷新页面后重试。")
