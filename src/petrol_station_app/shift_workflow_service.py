from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from typing import Any, Callable

from .business_day_repository import BusinessDayRepository
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text, begin_immediate
from .mutation_guard import require_saved_edit
from .file_utils import business_date_text
from .operation_log_repository import OperationLogRepository
from .revision_service import RevisionService
from .shift_query_service import ShiftQueryService


SHIFT_OBJECT_KEY = "shift"


def nullable_number(value: Any) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


class ShiftWorkflowRepository:
    """Shift workflow SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def ensure_session(self, business_day_id: int, current: str) -> int:
        self.connection.execute(
            """
            INSERT INTO shift_sessions(business_day_id, status, created_at, updated_at)
            VALUES (?, 'draft', ?, ?)
            ON CONFLICT(business_day_id) DO NOTHING
            """,
            (business_day_id, current, current),
        )
        row = self.connection.execute(
            "SELECT id FROM shift_sessions WHERE business_day_id = ?", (business_day_id,)
        ).fetchone()
        return int(row["id"])

    def session_status(self, session_id: int) -> str | None:
        row = self.connection.execute(
            "SELECT status FROM shift_sessions WHERE id = ?", (session_id,)
        ).fetchone()
        return str(row["status"]) if row else None

    def save_draft_session(
        self,
        session_id: int,
        shift_start: str,
        shift_end: str,
        cash_actual: float | None,
        current: str,
    ) -> None:
        self.connection.execute(
            """
            UPDATE shift_sessions
            SET status = CASE WHEN status = 'handover_pending_takeover' THEN status ELSE 'draft' END,
                shift_start = ?, shift_end = ?, cash_actual = ?, updated_at = ?
            WHERE id = ?
            """,
            (shift_start, shift_end, cash_actual, current, session_id),
        )
        self.connection.execute(
            """
            UPDATE business_days
            SET status = CASE WHEN status = 'handover_pending_takeover' THEN status ELSE 'open' END,
                updated_at = ?
            WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)
            """,
            (current, session_id),
        )

    def upsert_draft_gun(
        self,
        session_id: int,
        gun_no: int,
        oil: str,
        start_meter: float | None,
        end_meter: float | None,
        returned_liters: float | None,
        note: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO shift_gun_readings(
                session_id, gun_no, oil, start_meter, end_meter, returned_liters, note, handover_status, takeover_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'draft', 'pending')
            ON CONFLICT(session_id, gun_no) DO UPDATE SET
                oil = excluded.oil, start_meter = excluded.start_meter, end_meter = excluded.end_meter,
                returned_liters = excluded.returned_liters, note = excluded.note,
                handover_status = CASE
                    WHEN shift_gun_readings.handover_status = 'submitted' THEN 'submitted'
                    ELSE 'draft'
                END
            """,
            (session_id, gun_no, oil, start_meter, end_meter, returned_liters, note),
        )

    def replace_tanks(self, session_id: int, rows: list[dict[str, Any]]) -> None:
        self.connection.execute("DELETE FROM shift_tank_readings WHERE session_id = ?", (session_id,))
        for row in rows:
            self.connection.execute(
                """
                INSERT INTO shift_tank_readings(
                    session_id, tank_no, oil, opening_total_height, opening_water_height, opening_liters,
                    incoming_liters, transfer_liters, closing_total_height, closing_liters
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    row["tank_no"],
                    row["oil"],
                    row["opening_total_height"],
                    row["opening_water_height"],
                    row["opening_liters"],
                    row["incoming_liters"],
                    row["transfer_liters"],
                    row["closing_total_height"],
                    row["closing_liters"],
                ),
            )

    def save_handover_session(
        self,
        session_id: int,
        shift_start: str,
        shift_end: str,
        handover_leader: str,
        handover_employee_id: str,
        cash_actual: float | None,
        current: str,
    ) -> None:
        self.connection.execute(
            """
            UPDATE shift_sessions
            SET status = 'handover_pending_takeover', shift_start = ?, shift_end = ?, handover_leader = ?,
                handover_employee_id = ?, cash_actual = ?, return_reason = NULL, updated_at = ?
            WHERE id = ?
            """,
            (
                shift_start,
                shift_end,
                handover_leader,
                handover_employee_id,
                cash_actual,
                current,
                session_id,
            ),
        )
        self.connection.execute(
            """
            UPDATE business_days
            SET status = 'handover_pending_takeover', updated_at = ?
            WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)
            """,
            (current, session_id),
        )

    def upsert_handover_gun(
        self,
        session_id: int,
        gun_no: int,
        oil: str,
        start_meter: float | None,
        end_meter: float | None,
        returned_liters: float | None,
        note: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO shift_gun_readings(
                session_id, gun_no, oil, start_meter, end_meter, returned_liters, note, handover_status, takeover_status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 'submitted', 'pending')
            ON CONFLICT(session_id, gun_no) DO UPDATE SET
                oil = excluded.oil, start_meter = excluded.start_meter, end_meter = excluded.end_meter,
                returned_liters = excluded.returned_liters, note = excluded.note,
                handover_status = 'submitted', takeover_status = 'pending'
            """,
            (session_id, gun_no, oil, start_meter, end_meter, returned_liters, note),
        )

    def upsert_handover_tank(self, session_id: int, row: dict[str, Any]) -> None:
        self.connection.execute(
            """
            INSERT INTO shift_tank_readings(
                session_id, tank_no, oil, opening_total_height, opening_water_height, opening_liters,
                incoming_liters, transfer_liters, closing_total_height, closing_liters
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(session_id, tank_no, oil) DO UPDATE SET
                opening_total_height = excluded.opening_total_height, opening_water_height = excluded.opening_water_height,
                opening_liters = excluded.opening_liters, incoming_liters = excluded.incoming_liters,
                transfer_liters = excluded.transfer_liters, closing_total_height = excluded.closing_total_height,
                closing_liters = excluded.closing_liters
            """,
            (
                session_id,
                row["tank_no"],
                row["oil"],
                row["opening_total_height"],
                row["opening_water_height"],
                row["opening_liters"],
                row["incoming_liters"],
                row["transfer_liters"],
                row["closing_total_height"],
                row["closing_liters"],
            ),
        )

    def eligible_takeover_guns(self, session_id: int, gun_numbers: list[int]) -> list[sqlite3.Row]:
        placeholders = ",".join("?" for _ in gun_numbers)
        return self.connection.execute(
            f"""
            SELECT gun_no FROM shift_gun_readings
            WHERE session_id = ? AND gun_no IN ({placeholders})
              AND handover_status = 'submitted' AND takeover_status = 'pending'
            """,
            (session_id, *gun_numbers),
        ).fetchall()

    def confirm_takeover_guns(self, session_id: int, gun_numbers: list[int]) -> None:
        placeholders = ",".join("?" for _ in gun_numbers)
        self.connection.execute(
            f"""
            UPDATE shift_gun_readings SET takeover_status = 'confirmed'
            WHERE session_id = ? AND gun_no IN ({placeholders})
              AND handover_status = 'submitted' AND takeover_status = 'pending'
            """,
            (session_id, *gun_numbers),
        )

    def takeover_counts(self, session_id: int) -> tuple[int, int]:
        gun_count = self.connection.execute(
            "SELECT COUNT(*) AS count FROM shift_gun_readings WHERE session_id = ?", (session_id,)
        ).fetchone()["count"]
        remaining = self.connection.execute(
            """
            SELECT COUNT(*) AS count FROM shift_gun_readings
            WHERE session_id = ? AND takeover_status != 'confirmed'
            """,
            (session_id,),
        ).fetchone()["count"]
        return int(gun_count), int(remaining)

    def save_takeover(
        self,
        session_id: int,
        takeover_leader: str,
        takeover_employee_id: str,
        status: str,
        current: str,
    ) -> None:
        self.connection.execute(
            """
            UPDATE shift_sessions
            SET takeover_leader = ?, takeover_employee_id = ?, status = ?, updated_at = ?
            WHERE id = ?
            """,
            (takeover_leader, takeover_employee_id, status, current, session_id),
        )
        self.connection.execute(
            """
            UPDATE business_days SET status = ?, updated_at = ?
            WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)
            """,
            (status, current, session_id),
        )

    def existing_guns(self, session_id: int, gun_numbers: list[int]) -> list[sqlite3.Row]:
        placeholders = ",".join("?" for _ in gun_numbers)
        return self.connection.execute(
            f"SELECT gun_no FROM shift_gun_readings WHERE session_id = ? AND gun_no IN ({placeholders})",
            (session_id, *gun_numbers),
        ).fetchall()

    def return_handover_guns(self, session_id: int, gun_numbers: list[int]) -> None:
        placeholders = ",".join("?" for _ in gun_numbers)
        self.connection.execute(
            f"""
            UPDATE shift_gun_readings
            SET handover_status = 'draft', takeover_status = 'returned'
            WHERE session_id = ? AND gun_no IN ({placeholders})
            """,
            (session_id, *gun_numbers),
        )

    def save_return(
        self,
        session_id: int,
        takeover_leader: str,
        takeover_employee_id: str,
        reason: str,
        current: str,
    ) -> None:
        self.connection.execute(
            """
            UPDATE shift_sessions
            SET status = 'draft', takeover_leader = ?, takeover_employee_id = ?,
                return_reason = ?, updated_at = ?
            WHERE id = ?
            """,
            (takeover_leader, takeover_employee_id, reason, current, session_id),
        )
        self.connection.execute(
            """
            UPDATE business_days SET status = 'open', updated_at = ?
            WHERE id = (SELECT business_day_id FROM shift_sessions WHERE id = ?)
            """,
            (current, session_id),
        )


class ShiftWorkflowService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
        *, require_active_station: bool = False,
    ):
        self.require_active_station = require_active_station
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.revisions = RevisionService(self.connection_factory, self.now)
        self.shift_queries = ShiftQueryService(self.connection_factory)

    def save_draft(
        self,
        business_date: str,
        payload: dict[str, Any],
        station_name: str,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            current_value = self._snapshot(connection, station_name, business_date)
            if self.require_active_station:
                begin_station_write(connection, station_name)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            if repository.session_status(session_id) == "confirmed":
                raise ValueError("已确认接班的班次已锁定；请先退回修改。")
            edit_reason = str(payload.get("reason") or payload.get("return_reason") or "").strip()
            if current_value:
                require_saved_edit(connection, self.revisions, station_name, business_date,
                    SHIFT_OBJECT_KEY, expected_revision, edit_reason, current_value)
            self.revisions.enforce_in_connection(
                connection, station_name, business_date, SHIFT_OBJECT_KEY, expected_revision, current_value
            )
            current = self.now()
            repository.save_draft_session(
                session_id,
                payload.get("shift_start") or "",
                payload.get("shift_end") or "",
                nullable_number(payload.get("cash_actual")),
                current,
            )
            for row in payload.get("gun_rows", []):
                repository.upsert_draft_gun(
                    session_id,
                    int(row["gun_no"]),
                    row.get("oil") or row.get("product") or "未知油品",
                    nullable_number(row.get("start_meter")),
                    nullable_number(row.get("end_meter")),
                    nullable_number(row.get("returned_liters")),
                    row.get("note") or "",
                )
            tank_rows = payload.get("tank_rows")
            if tank_rows is not None:
                repository.replace_tanks(session_id, self._normalized_tanks(tank_rows))
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, SHIFT_OBJECT_KEY)
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                "shift", SHIFT_OBJECT_KEY, "updated" if current_value else "created",
                {"before": current_value, "after": self._snapshot(connection, station_name, business_date)},
                source_id=str(session_id), reason=edit_reason,
                actor=str(payload.get("handover_leader") or payload.get("takeover_leader") or ""), revision=revision)
            OperationLogRepository(connection).add(
                "shift_draft_saved", f"{business_date} 交班草稿已保存", "info", self.now()
            )
        return self.shift_queries.for_business_day(business_date, station_name, SHIFT_OBJECT_KEY) or {}

    def save_handover(
        self,
        business_date: str,
        payload: dict[str, Any],
        station_name: str,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            current_value = self._snapshot(connection, station_name, business_date)
            if self.require_active_station:
                begin_station_write(connection, station_name)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            edit_reason = str(payload.get("reason") or payload.get("return_reason") or "").strip()
            if current_value:
                require_saved_edit(connection, self.revisions, station_name, business_date,
                    SHIFT_OBJECT_KEY, expected_revision, edit_reason, current_value)
            self.revisions.enforce_in_connection(
                connection, station_name, business_date, SHIFT_OBJECT_KEY, expected_revision, current_value
            )
            current = self.now()
            repository.save_handover_session(
                session_id,
                payload.get("shift_start") or "",
                payload.get("shift_end") or "",
                payload.get("handover_leader") or "",
                payload.get("handover_employee_id") or "",
                nullable_number(payload.get("cash_actual")),
                current,
            )
            for row in payload.get("gun_rows", []):
                repository.upsert_handover_gun(
                    session_id,
                    int(row["gun_no"]),
                    row.get("oil") or row.get("product") or "未知油品",
                    nullable_number(row.get("start_meter")),
                    nullable_number(row.get("end_meter")),
                    nullable_number(row.get("returned_liters")),
                    row.get("note") or "",
                )
            for row in payload.get("tank_rows", []):
                repository.upsert_handover_tank(session_id, self._tank_values(row))
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, SHIFT_OBJECT_KEY)
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                "shift", SHIFT_OBJECT_KEY, "updated" if current_value else "created",
                {"before": current_value, "after": self._snapshot(connection, station_name, business_date)},
                source_id=str(session_id), reason=edit_reason,
                actor=str(payload.get("handover_leader") or payload.get("takeover_leader") or ""), revision=revision)
            OperationLogRepository(connection).add(
                "shift_handover_submitted", f"{business_date} 交班已提交", "info", self.now()
            )
        return self.shift_queries.for_business_day(business_date, station_name, SHIFT_OBJECT_KEY) or {}

    def confirm_takeover(
        self,
        business_date: str,
        payload: dict[str, Any],
        station_name: str,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        takeover_leader = str(payload.get("takeover_leader") or "").strip()
        takeover_employee_id = str(payload.get("takeover_employee_id") or "").strip()
        if not takeover_leader or not takeover_employee_id:
            raise ValueError("请填写接班人和工号。")
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            current_value = self._snapshot(connection, station_name, business_date)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            edit_reason = str(payload.get("reason") or payload.get("return_reason") or "").strip()
            if current_value:
                require_saved_edit(connection, self.revisions, station_name, business_date,
                    SHIFT_OBJECT_KEY, expected_revision, edit_reason, current_value)
            self.revisions.enforce_in_connection(
                connection, station_name, business_date, SHIFT_OBJECT_KEY, expected_revision, current_value
            )
            gun_numbers = sorted({int(value) for value in payload.get("gun_numbers", [])})
            if gun_numbers:
                if len(repository.eligible_takeover_guns(session_id, gun_numbers)) != len(gun_numbers):
                    raise ValueError("所选油枪尚未提交交班或已经完成接班确认。")
                repository.confirm_takeover_guns(session_id, gun_numbers)
            gun_count, remaining = repository.takeover_counts(session_id)
            status = "draft" if gun_count == 0 else ("confirmed" if remaining == 0 else "handover_pending_takeover")
            repository.save_takeover(
                session_id, takeover_leader, takeover_employee_id, status, self.now()
            )
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, SHIFT_OBJECT_KEY)
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                "shift", SHIFT_OBJECT_KEY, "updated" if current_value else "created",
                {"before": current_value, "after": self._snapshot(connection, station_name, business_date)},
                source_id=str(session_id), reason=edit_reason,
                actor=str(payload.get("handover_leader") or payload.get("takeover_leader") or ""), revision=revision)
            OperationLogRepository(connection).add(
                "shift_takeover_confirmed", f"{business_date} 接班复核已保存", "info", self.now()
            )
        return self.shift_queries.for_business_day(business_date, station_name, SHIFT_OBJECT_KEY) or {}

    def return_handover(
        self,
        business_date: str,
        payload: dict[str, Any],
        station_name: str,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        gun_numbers = sorted({int(value) for value in payload.get("gun_numbers", []) if str(value).strip()})
        reason = str(payload.get("return_reason") or "").strip()
        if not gun_numbers:
            raise ValueError("请选择需要退回修改的油枪。")
        if not reason:
            raise ValueError("请填写退回修改原因。")
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_immediate(connection)
            current_value = self._snapshot(connection, station_name, business_date)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            edit_reason = str(payload.get("reason") or payload.get("return_reason") or "").strip()
            if current_value:
                require_saved_edit(connection, self.revisions, station_name, business_date,
                    SHIFT_OBJECT_KEY, expected_revision, edit_reason, current_value)
            self.revisions.enforce_in_connection(
                connection, station_name, business_date, SHIFT_OBJECT_KEY, expected_revision, current_value
            )
            if len(repository.existing_guns(session_id, gun_numbers)) != len(gun_numbers):
                raise ValueError("所选油枪尚未提交交班，不能退回修改。")
            current = self.now()
            repository.return_handover_guns(session_id, gun_numbers)
            repository.save_return(
                session_id,
                payload.get("takeover_leader") or "",
                payload.get("takeover_employee_id") or "",
                reason,
                current,
            )
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, SHIFT_OBJECT_KEY)
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                "shift", SHIFT_OBJECT_KEY, "updated" if current_value else "created",
                {"before": current_value, "after": self._snapshot(connection, station_name, business_date)},
                source_id=str(session_id), reason=edit_reason,
                actor=str(payload.get("handover_leader") or payload.get("takeover_leader") or ""), revision=revision)
            OperationLogRepository(connection).add(
                "shift_handover_returned",
                f"{business_date} {','.join(str(number) for number in gun_numbers)}号枪退回交班修改：{reason}",
                "info",
                self.now(),
            )
        return self.shift_queries.for_business_day(business_date, station_name, SHIFT_OBJECT_KEY) or {}

    @staticmethod
    def _snapshot(connection: sqlite3.Connection, station_name: str, business_date: str) -> dict[str, Any] | None:
        return ShiftQueryService(lambda: nullcontext(connection)).for_business_day(
            business_date, station_name, SHIFT_OBJECT_KEY)

    def _session_id(
        self,
        repository: ShiftWorkflowRepository,
        connection: sqlite3.Connection,
        business_date: str,
        station_name: str,
    ) -> int:
        assert_business_dates_writable(connection, station_name, [business_date])
        business_day_id = BusinessDayRepository(connection).ensure_day(station_name, business_date, self.now())
        return repository.ensure_session(business_day_id, self.now())

    def _normalized_tanks(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        normalized = []
        seen_tanks: set[tuple[int, str]] = set()
        for row in rows:
            tank_no = int(row["tank_no"])
            oil = str(row.get("oil") or row.get("product") or "").strip()
            if tank_no <= 0:
                raise ValueError("实体油罐罐号需为正整数。")
            if oil not in {"92#", "95#", "0#"}:
                raise ValueError("实体油罐品种需为 92#、95# 或 0#。")
            key = (tank_no, oil)
            if key in seen_tanks:
                raise ValueError(f"实体油罐 {tank_no}号罐·{oil} 重复。")
            seen_tanks.add(key)
            normalized.append(self._tank_values({**row, "tank_no": tank_no, "oil": oil}))
        return normalized

    def _tank_values(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "tank_no": int(row["tank_no"]),
            "oil": row.get("oil") or row.get("product") or "未知油品",
            "opening_total_height": nullable_number(row.get("opening_total_height")),
            "opening_water_height": nullable_number(row.get("opening_water_height")),
            "opening_liters": nullable_number(row.get("opening_liters", row.get("opening_net_liters"))),
            "incoming_liters": nullable_number(row.get("incoming_liters", row.get("delivery_liters"))),
            "transfer_liters": nullable_number(row.get("transfer_liters")),
            "closing_total_height": nullable_number(row.get("closing_total_height")),
            "closing_liters": nullable_number(row.get("closing_liters", row.get("closing_net_liters"))),
        }
