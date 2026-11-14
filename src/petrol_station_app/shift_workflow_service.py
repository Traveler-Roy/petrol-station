from __future__ import annotations

import sqlite3
from decimal import Decimal, InvalidOperation
from typing import Any, Callable

from .business_day_repository import BusinessDayRepository
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import connect, now_text, begin_immediate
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
        *, reason: str = '',
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            current_value, reason = self._prepare_write(connection, station_name, business_date, expected_revision, reason)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            if repository.session_status(session_id) == "confirmed":
                raise ValueError("已确认接班的班次已锁定；请先退回修改。")
            current = self.now()
            repository.save_draft_session(
                session_id,
                payload.get("shift_start", (current_value or {}).get("shift_start")) or "",
                payload.get("shift_end", (current_value or {}).get("shift_end")) or "",
                nullable_number(payload.get("cash_actual", (current_value or {}).get("cash_actual"))),
                current,
            )
            for row in payload.get("gun_rows", []):
                existing = next((gun for gun in (current_value or {}).get('gun_rows', [])
                                 if int(gun['gun_no']) == int(row['gun_no'])), {})
                row = {**existing, **row}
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
            if tank_rows is None and current_value is None:
                # A first gun-only save must retain the new day's visible
                # inherited tank readings; never replace an existing snapshot.
                from .database import borrow_transaction
                from .station_settings_service import StationSettingsService
                from .shift import default_shift_input
                from .tank_opening_reference import opening_reference
                settings=StationSettingsService(lambda:borrow_transaction(connection)).runtime_settings_for_station(station_name)
                from .fixed_tank_report import fixed_tank_rows
                defaults=fixed_tank_rows(default_shift_input(settings)['tank_rows'])
                inherited=opening_reference(defaults,station_name,business_date,connection=connection,inherit_structure=False)
                if inherited!=defaults:tank_rows=inherited
            if tank_rows is not None and payload.get('fixed_tank_report') is True:
                from .fixed_tank_report import merge_report_tanks
                # Validate only the five submitted slots. Historical rows outside
                # the report remain untouched, including old noncanonical values.
                fixed_rows = self._normalized_tanks(merge_report_tanks(tank_rows, []))
                for row in fixed_rows:
                    repository.upsert_handover_tank(session_id, row)
            elif tank_rows is not None:
                repository.replace_tanks(session_id, self._normalized_tanks(tank_rows))
            self._audit_write(connection, station_name, business_date, current_value, reason, 'draft_saved')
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
        *, reason: str = '',
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            current_value, reason = self._prepare_write(connection, station_name, business_date, expected_revision, reason)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
            if repository.session_status(session_id) == 'confirmed':
                raise ValueError('已确认接班的班次已锁定；请先退回修改。')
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
            for row in self._normalized_tanks(payload.get("tank_rows", [])):
                repository.upsert_handover_tank(session_id, row)
            self._audit_write(connection, station_name, business_date, current_value, reason, 'handover_submitted')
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
        *, reason: str = '',
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        takeover_leader = str(payload.get("takeover_leader") or "").strip()
        takeover_employee_id = str(payload.get("takeover_employee_id") or "").strip()
        if not takeover_leader or not takeover_employee_id:
            raise ValueError("请填写接班人和工号。")
        with self.connection_factory() as connection:
            current_value, reason = self._prepare_write(connection, station_name, business_date, expected_revision, reason)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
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
            self._audit_write(connection, station_name, business_date, current_value, reason, 'takeover_confirmed')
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
        *, reason: str = '',
    ) -> dict[str, Any]:
        business_date = business_date_text(business_date)
        gun_numbers = sorted({int(value) for value in payload.get("gun_numbers", []) if str(value).strip()})
        reason = str(payload.get("return_reason") or reason or "").strip()
        if not gun_numbers:
            raise ValueError("请选择需要退回修改的油枪。")
        if not reason:
            raise ValueError("请填写退回修改原因。")
        with self.connection_factory() as connection:
            current_value, reason = self._prepare_write(connection, station_name, business_date, expected_revision, reason)
            repository = ShiftWorkflowRepository(connection)
            session_id = self._session_id(repository, connection, business_date, station_name)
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
            self._audit_write(connection, station_name, business_date, current_value, reason, 'handover_returned')
            OperationLogRepository(connection).add(
                "shift_handover_returned",
                f"{business_date} {','.join(str(number) for number in gun_numbers)}号枪退回交班修改：{reason}",
                "info",
                self.now(),
            )
        return self.shift_queries.for_business_day(business_date, station_name, SHIFT_OBJECT_KEY) or {}

    def confirm_tank_closing(self, business_date, station_name, expected_revision):
        business_date = business_date_text(business_date)
        from .tank_opening_reference import closing_snapshot
        with self.connection_factory() as connection:
            before, reason = self._prepare_write(connection, station_name, business_date,
                                                 expected_revision, '确认交班油罐读数')
            rows = closing_snapshot((before or {}).get('tank_rows', []))
            if not before or any(row[field] in (None, '') for row in rows
                                 for field in ('closing_total_height', 'closing_liters')):
                raise ValueError('请先填写并保存五个油罐的交班油水总高和交班净油升数，再确认。')
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, SHIFT_OBJECT_KEY)
            self.revisions.append_fact_in_connection(connection, station_name, business_date,
                'shift_session', SHIFT_OBJECT_KEY, 'tank_closing_confirmed',
                {'before': before, 'after': {**before, 'revision': revision}, 'confirmed_tank_closing': rows},
                reason=reason, revision=revision)
        return {'revision': revision, 'confirmed': True}

    def _prepare_write(self, connection, station, day, expected_revision, reason):
        if self.require_active_station:
            begin_station_write(connection, station)
        elif not connection.in_transaction:
            begin_immediate(connection)
        assert_business_dates_writable(connection, station, [day])
        if type(expected_revision) is not int or expected_revision < 0:
            raise ValueError('交接班维护必须提供非负整数修订号。')
        before = self.shift_queries.in_connection(connection, day, station, SHIFT_OBJECT_KEY)
        reason = str(reason or '').strip()
        if len(reason) > 500 or (before and not reason):
            raise ValueError('修改既有交接班资料必须填写原因，且不超过500字。')
        self.revisions.enforce_in_connection(connection, station, day, SHIFT_OBJECT_KEY, expected_revision, before)
        return before, reason

    def _audit_write(self, connection, station, day, before, reason, action):
        from .tank_opening_reference import closing_confirmed, closing_snapshot
        was_confirmed = closing_confirmed(connection, station, day, before)
        revision = self.revisions.bump_in_connection(connection, station, day, SHIFT_OBJECT_KEY)
        after = self.shift_queries.in_connection(connection, day, station, SHIFT_OBJECT_KEY)
        self.revisions.append_fact_in_connection(connection, station, day, 'shift_session', SHIFT_OBJECT_KEY,
            action, {'before': before, 'after': after, **({'confirmed_tank_closing': closing_snapshot(after['tank_rows'])}
                if was_confirmed and closing_snapshot(before['tank_rows']) == closing_snapshot(after['tank_rows']) else {})}, source_id=SHIFT_OBJECT_KEY,
            reason=reason, revision=revision)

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
        for index, row in enumerate(rows, 1):
            raw_number = row.get("tank_no")
            try:
                number = Decimal(str(raw_number).strip())
            except (InvalidOperation, ValueError):
                number = Decimal("NaN")
            if (not number.is_finite() or number <= 0 or number != number.to_integral_value()
                    or number > 9007199254740991):
                raise ValueError(f"第 {index} 行实体油罐编号需填写正整数；请补全编号，或删除不需要的空行。")
            tank_no = int(number)
            oil = str(row.get("oil") or row.get("product") or "").strip()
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
