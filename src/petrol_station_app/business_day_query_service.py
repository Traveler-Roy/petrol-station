from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .database import connect
from .business_date_policy import BusinessDatePolicy
from .file_utils import business_date_text
from .store_line_identity import source_order_identity


class BusinessDayQueryRepository:
    """Business-day read SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def state(self, station_name: str, business_date: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT status, shift_report_mode FROM business_days WHERE station_name = ? AND business_date = ?",
            (station_name, business_date),
        ).fetchone()

    def days_with_orders(self, station_name: str, limit: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT business_date, status, updated_at
            FROM business_days d
            WHERE station_name = ?
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (station_name, limit),
        ).fetchall()

    def analytics_days(self, station_name: str, cutoff: str | None) -> list[sqlite3.Row]:
        query = """
            SELECT business_date, status
            FROM business_days d
            WHERE station_name = ?
              AND EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
        """
        params: list[Any] = [station_name]
        if cutoff:
            query += " AND business_date <= ?"
            params.append(cutoff)
        query += " ORDER BY business_date ASC"
        return self.connection.execute(query, params).fetchall()

    def history_metadata(self, station_name: str, limit: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT
                d.business_date,
                d.status,
                d.shift_report_mode,
                d.updated_at,
                (SELECT MIN(r.payment_time) FROM order_records r WHERE r.business_day_id = d.id) AS first_payment_time,
                (SELECT MAX(r.payment_time) FROM order_records r WHERE r.business_day_id = d.id) AS last_payment_time,
                CASE WHEN EXISTS (
                    SELECT 1 FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?
                ) THEN 1 ELSE 0 END AS has_shift_report,
                (SELECT COUNT(DISTINCT r.import_batch_id) FROM order_records r WHERE r.business_day_id = d.id)
                + (SELECT COUNT(*) FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?)
                AS source_count
            FROM business_days d
            WHERE d.station_name = ?
              AND (
                EXISTS (SELECT 1 FROM order_records r WHERE r.business_day_id = d.id)
                OR EXISTS (SELECT 1 FROM shift_report_imports s WHERE s.business_day_id = d.id AND s.station_name = ?)
              )
            ORDER BY d.business_date DESC
            LIMIT ?
            """,
            (station_name, station_name, station_name, station_name, limit),
        ).fetchall()

    def order_identity_rows(self, station_name: str, business_dates: list[str]) -> list[sqlite3.Row]:
        rows = []
        for start in range(0,len(business_dates),400):
            dates = business_dates[start:start+400]
            placeholders = ','.join('?' for _ in dates)
            rows.extend(self.connection.execute(
                f"SELECT r.id,r.order_type,r.payload_json,d.business_date FROM order_records r "
                f"JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? "
                f"AND d.business_date IN ({placeholders})", (station_name,*dates)).fetchall())
        return rows

    def data_flag_dates(self, station_name: str, business_dates: list[str]) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
        placeholders = ",".join("?" for _ in business_dates)
        shift_rows = self.connection.execute(
            f"""
            SELECT DISTINCT d.business_date
            FROM shift_sessions s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date IN ({placeholders})
            """,
            (station_name, *business_dates),
        ).fetchall()
        report_rows = self.connection.execute(
            f"SELECT DISTINCT business_date FROM report_batches WHERE station_name = ? AND business_date IN ({placeholders})",
            (station_name, *business_dates),
        ).fetchall()
        return shift_rows, report_rows

    def fuel_payload_rows(self, station_name: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT d.business_date AS business_date, r.payload_json AS payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE r.order_type = 'fuel' AND d.station_name = ?
            ORDER BY d.business_date, r.id
            """,
            (station_name,),
        ).fetchall()


class BusinessDayQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def state(self, station_name: str, business_date: str) -> dict[str, str]:
        with self.connection_factory() as connection:
            row = BusinessDayQueryRepository(connection).state(station_name, business_date_text(business_date))
        return {
            "status": str(row["status"]) if row else "open",
            "shift_report_mode": str(row["shift_report_mode"]) if row else "pending",
            "mutation_permissions": BusinessDatePolicy().permissions(business_date_text(business_date)),
        }

    def days_with_orders(self, station_name: str, limit: int) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = BusinessDayQueryRepository(connection).days_with_orders(station_name, limit)
        return [dict(row) for row in rows]

    def analytics_days(self, station_name: str, cutoff: str | None = None) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = BusinessDayQueryRepository(connection).analytics_days(
                station_name, business_date_text(cutoff) if cutoff else None
            )
        return [{"business_date": str(row["business_date"]), "status": str(row["status"])} for row in rows]

    def latest_business_day(self, station_name: str) -> str | None:
        days = self.days_with_orders(station_name, 1)
        return str(days[0]["business_date"]) if days else None

    def history_metadata(self, station_name: str, limit: int) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            repository = BusinessDayQueryRepository(connection)
            rows = repository.history_metadata(station_name, limit)
            identities = repository.order_identity_rows(station_name,[str(row['business_date']) for row in rows])
        orders = {}
        for record in identities:
            identity = source_order_identity({**dict(record),'payload':json.loads(record['payload_json'])})
            orders.setdefault(record['business_date'],set()).add(identity)
        return [
            {
                **dict(row),
                "order_count": len(orders.get(row['business_date'],set())),
                "has_shift_report": bool(row["has_shift_report"]),
                "source_count": int(row["source_count"]),
            }
            for row in rows
        ]

    def data_flags(self, station_name: str, business_dates: list[str]) -> dict[str, dict[str, bool]]:
        flags = {business_date_text(day): {"has_shift": False, "has_reports": False} for day in business_dates}
        if len(flags) > 400:
            dates = sorted(flags)
            return {
                day: value
                for start in range(0, len(dates), 400)
                for day, value in self.data_flags(station_name, dates[start:start + 400]).items()
            }
        if not flags:
            return flags
        with self.connection_factory() as connection:
            shift_rows, report_rows = BusinessDayQueryRepository(connection).data_flag_dates(station_name, list(flags))
        for row in shift_rows:
            flags[str(row["business_date"])]["has_shift"] = True
        for row in report_rows:
            flags[str(row["business_date"])]["has_reports"] = True
        return flags

    def fuel_price_tier_history(self, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = BusinessDayQueryRepository(connection).fuel_payload_rows(station_name)
        history = []
        for row in rows:
            try:
                payload = json.loads(str(row["payload_json"]))
            except (TypeError, ValueError):
                continue
            history.append(
                {
                    "business_date": str(row["business_date"]),
                    "oil": payload.get("油号", ""),
                    "volume": payload.get("油量(升)", ""),
                    "tier_price": payload.get("本次优惠价(元/升)") or payload.get("挂牌价(元/升)"),
                    "order_status": payload.get("订单状态", ""),
                    "cancel_status": payload.get("消单状态", ""),
                }
            )
        return history
