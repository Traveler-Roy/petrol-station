from __future__ import annotations

import sqlite3
from typing import Any, Callable

from .station_write_service import begin_station_write
from .database import connect, now_text
from .operation_log_repository import OperationLogRepository


FOLLOWUP_LABELS = {
    "followup": "记录跟进",
    "reminder": "设置提醒",
    "postpone": "暂缓跟进",
}


class CustomerFollowupRepository:
    """Customer-followup SQL operations. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def list_for_customer(self, station_name: str, customer_id: str, limit: int) -> list[dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT id, action_type, note, reminder_at, created_at
            FROM customer_followups
            WHERE station_name = ? AND customer_id = ?
            ORDER BY id DESC
            LIMIT ?
            """,
            (station_name, customer_id, limit),
        ).fetchall()
        return [dict(row) for row in rows]

    def latest_by_customer(self, station_name: str) -> dict[str, dict[str, Any]]:
        rows = self.connection.execute(
            """
            SELECT f.customer_id, f.action_type, f.note, f.reminder_at, f.created_at
            FROM customer_followups f
            JOIN (
                SELECT customer_id, MAX(id) AS latest_id
                FROM customer_followups
                WHERE station_name = ?
                GROUP BY customer_id
            ) latest ON latest.latest_id = f.id
            WHERE f.station_name = ?
            """,
            (station_name, station_name),
        ).fetchall()
        return {str(row["customer_id"]): dict(row) for row in rows}

    def add(
        self,
        station_name: str,
        customer_id: str,
        action_type: str,
        note: str,
        reminder_at: str,
        created_at: str,
    ) -> int:
        cursor = self.connection.execute(
            """
            INSERT INTO customer_followups(station_name, customer_id, action_type, note, reminder_at, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (station_name, customer_id, action_type, note, reminder_at, created_at),
        )
        return int(cursor.lastrowid)

class CustomerFollowupService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
        *, require_active_station: bool = False,
    ):
        self.require_active_station = require_active_station
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    @staticmethod
    def _validated_input(
        customer_id: str,
        action_type: str,
        note: str,
        reminder_at: str,
    ) -> tuple[str, str, str, str]:
        if action_type not in FOLLOWUP_LABELS:
            raise ValueError("不支持的客户运营操作。")
        clean_customer = str(customer_id or "").strip()
        clean_note = str(note or "").strip()
        clean_reminder = str(reminder_at or "").strip()
        if not clean_customer:
            raise ValueError("缺少客户标识。")
        if len(clean_note) > 500:
            raise ValueError("跟进内容不能超过 500 个字符。")
        if action_type == "followup" and not clean_note:
            raise ValueError("请填写本次跟进记录。")
        if action_type == "reminder" and not clean_reminder:
            raise ValueError("请设置提醒时间。")
        return clean_customer, action_type, clean_note, clean_reminder

    def list_for_customer(self, station_name: str, customer_id: str, limit: int = 30) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            return CustomerFollowupRepository(connection).list_for_customer(
                station_name,
                customer_id,
                max(1, min(int(limit), 100)),
            )

    def latest_by_customer(self, station_name: str) -> dict[str, dict[str, Any]]:
        with self.connection_factory() as connection:
            return CustomerFollowupRepository(connection).latest_by_customer(station_name)

    def record(
        self,
        station_name: str,
        customer_id: str,
        action_type: str,
        note: str = "",
        reminder_at: str = "",
    ) -> dict[str, Any]:
        clean_customer, action_type, clean_note, clean_reminder = self._validated_input(
            customer_id,
            action_type,
            note,
            reminder_at,
        )
        created_at = self.now()
        with self.connection_factory() as connection:
            if self.require_active_station:
                begin_station_write(connection, station_name)
            repository = CustomerFollowupRepository(connection)
            record_id = repository.add(
                station_name,
                clean_customer,
                action_type,
                clean_note,
                clean_reminder,
                created_at,
            )
            OperationLogRepository(connection).add(
                "customer_" + action_type,
                f"{FOLLOWUP_LABELS[action_type]}：{clean_customer}",
                "info",
                self.now(),
            )
        return {
            "id": record_id,
            "action_type": action_type,
            "note": clean_note,
            "reminder_at": clean_reminder,
            "created_at": created_at,
        }
