from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

import pandas as pd

from .database import connect
from .file_utils import business_date_text
from .models import OrderWorkbook


class OrderRecordQueryRepository:
    """Read-only order-record SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def records_for_business_day(self, station_name: str, business_date: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT r.order_type, r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY r.id
            """,
            (station_name, business_date),
        ).fetchall()


class OrderRecordQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def load_business_day_workbook(self, station_name: str, business_date: str) -> OrderWorkbook | None:
        with self.connection_factory() as connection:
            rows = OrderRecordQueryRepository(connection).records_for_business_day(
                station_name, business_date_text(business_date)
            )
        if not rows:
            return None
        frames: dict[str, list[dict[str, Any]]] = {"fuel": [], "recharge": [], "store": []}
        for row in rows:
            frames[str(row["order_type"])].append(json.loads(str(row["payload_json"])))
        return OrderWorkbook(
            path=f"sqlite://{station_name}/{business_date}",
            fuel=pd.DataFrame(frames["fuel"]),
            recharge=pd.DataFrame(frames["recharge"]),
            store=pd.DataFrame(frames["store"]),
            sheet_names=["油品", "加油卡充值", "便利店"],
        )
