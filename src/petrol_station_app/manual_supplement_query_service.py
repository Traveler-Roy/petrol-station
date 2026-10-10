from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .business_day_repository import BusinessDayRepository
from .station_write_service import begin_station_write
from .business_date_policy import assert_business_dates_writable
from .database import begin_immediate, begin_read, connect, now_text
from .file_utils import business_date_text
from .operation_log_repository import OperationLogRepository
from .revision_service import RevisionService


class SupplementMutationValidationError(ValueError):
    pass


def validate_supplement_mutation(expected_revision, reason, *, existing):
    if expected_revision is not None and (type(expected_revision) is not int or expected_revision < 0):
        raise SupplementMutationValidationError('补录修订号必须为非负整数。')
    if existing and expected_revision is None:
        raise SupplementMutationValidationError('修改或删除既有补录必须提供读取时的修订号。')
    if len(reason) > 500 or (existing and not reason):
        raise SupplementMutationValidationError('修改或删除既有补录必须填写本次原因，最多500字。')


class ManualSupplementQueryRepository:
    """Manual-supplement read SQL. This repository never owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def supplements_for_business_day(self, station_name: str, business_date: str) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
        rows = self.connection.execute(
            """
            SELECT s.category, s.payload_json, s.recorded_by, s.reason, s.created_at, s.updated_at
            FROM manual_supplements s
            JOIN business_days d ON d.id = s.business_day_id
            WHERE d.station_name = ? AND d.business_date = ?
            ORDER BY s.category
            """,
            (station_name, business_date),
        ).fetchall()
        revision_rows = self.connection.execute(
            "SELECT object_key, revision FROM object_revisions WHERE station_name = ? AND business_date = ?",
            (station_name, business_date),
        ).fetchall()
        return rows, revision_rows


class ManualSupplementQueryService:
    def __init__(self, connection_factory: Callable[[], sqlite3.Connection] | None = None):
        self.connection_factory = connection_factory or connect

    def snapshot(self, station_name: str, business_date: str) -> dict[str, Any]:
        with self.connection_factory() as connection:
            if not connection.in_transaction:
                begin_read(connection)
            rows, revision_rows = ManualSupplementQueryRepository(connection).supplements_for_business_day(
                station_name,
                business_date_text(business_date),
            )
        revisions = {str(row["object_key"]): int(row["revision"]) for row in revision_rows}
        supplements = {
            str(row["category"]): {
                "category": str(row["category"]),
                "data": json.loads(str(row["payload_json"])),
                "recorded_by": str(row["recorded_by"]),
                "reason": str(row["reason"]),
                "created_at": str(row["created_at"]),
                "updated_at": str(row["updated_at"]),
                "revision": revisions.get(f"supplement:{str(row['category'])}", 0),
            }
            for row in rows
        }
        return {'supplements':supplements, 'supplement_revisions':{
            key[len('supplement:'):]:value for key,value in revisions.items() if key.startswith('supplement:')}}

    def supplements_for_business_day(self, station_name: str, business_date: str) -> dict[str, dict[str, Any]]:
        return self.snapshot(station_name, business_date)['supplements']


class ManualSupplementWriteRepository:
    """Manual-supplement write SQL. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def payload_for_category(self, business_day_id: int, category: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT payload_json, recorded_by, reason FROM manual_supplements WHERE business_day_id = ? AND category = ?",
            (business_day_id, category),
        ).fetchone()

    def upsert(
        self,
        business_day_id: int,
        category: str,
        data: dict[str, Any],
        recorded_by: str,
        reason: str,
        current: str,
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO manual_supplements(
                business_day_id, category, payload_json, recorded_by, reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(business_day_id, category) DO UPDATE SET
                payload_json = excluded.payload_json,
                recorded_by = excluded.recorded_by,
                reason = excluded.reason,
                updated_at = excluded.updated_at
            """,
            (
                business_day_id,
                category,
                json.dumps(data, ensure_ascii=False),
                recorded_by,
                reason,
                current,
                current,
            ),
        )

    def existing_for_delete(self, station_name: str, business_date: str, category: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT s.payload_json, s.recorded_by, s.reason
            FROM manual_supplements s JOIN business_days d ON d.id=s.business_day_id
            WHERE d.station_name=? AND d.business_date=? AND s.category=?
            """,
            (station_name, business_date, category),
        ).fetchone()

    def delete(self, station_name: str, business_date: str, category: str) -> bool:
        cursor = self.connection.execute(
            """
            DELETE FROM manual_supplements
            WHERE business_day_id = (
                SELECT id FROM business_days WHERE station_name = ? AND business_date = ?
            )
              AND category = ?
            """,
            (station_name, business_date, category),
        )
        return cursor.rowcount > 0


class ManualSupplementWriteService:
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

    def save(
        self,
        business_date: str,
        category: str,
        data: dict[str, Any],
        recorded_by: str,
        reason: str,
        station_name: str,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        category_text = str(category).strip()
        if not category_text:
            raise ValueError("补录分类不能为空")
        business_date = business_date_text(business_date)
        current = self.now()
        object_key = f"supplement:{category_text}"
        clean_recorded_by = str(recorded_by).strip()
        clean_reason = str(reason).strip()
        with self.connection_factory() as connection:
            if self.require_active_station:
                begin_station_write(connection, station_name)
            elif not connection.in_transaction:
                begin_immediate(connection)
            assert_business_dates_writable(connection, station_name, [business_date])
            business_day_id = BusinessDayRepository(connection).ensure_day(station_name, business_date, current)
            repository = ManualSupplementWriteRepository(connection)
            existing = repository.payload_for_category(business_day_id, category_text)
            current_value = json.loads(str(existing["payload_json"])) if existing else None
            previous_revision = self.revisions.object_revision_in_connection(
                connection, station_name, business_date, object_key)
            validate_supplement_mutation(expected_revision, clean_reason, existing=bool(existing) or previous_revision > 0)
            self.revisions.enforce_in_connection(
                connection,
                station_name,
                business_date,
                object_key,
                expected_revision,
                current_value,
            )
            repository.upsert(
                business_day_id,
                category_text,
                data,
                clean_recorded_by,
                clean_reason,
                current,
            )
            revision = self.revisions.bump_in_connection(connection, station_name, business_date, object_key)
            self.revisions.append_fact_in_connection(
                connection,
                station_name,
                business_date,
                "supplement",
                category_text,
                "updated" if existing else "created",
                {"before": {"data": current_value, "recorded_by": str(existing['recorded_by']),
                            "reason": str(existing['reason'])} if existing else None,
                 "after": {"data": data, "recorded_by": clean_recorded_by, "reason": clean_reason}},
                source_id=f'manual:{category_text}',
                actor=recorded_by,
                reason=reason,
                revision=revision,
            )
            OperationLogRepository(connection).add(
                "manual_supplement_saved",
                f"{business_date} 保存{category_text}补录",
                "info",
                self.now(),
            )
        return ManualSupplementQueryService(self.connection_factory).supplements_for_business_day(
            station_name,
            business_date,
        )[category_text]

    def delete(self, business_date: str, category: str, station_name: str, *, expected_revision=None, reason='') -> bool:
        category_text = str(category).strip()
        business_date = business_date_text(business_date)
        with self.connection_factory() as connection:
            if self.require_active_station:
                begin_station_write(connection, station_name)
            elif not connection.in_transaction:
                begin_immediate(connection)
            repository = ManualSupplementWriteRepository(connection)
            existing = repository.existing_for_delete(station_name, business_date, category_text)
            assert_business_dates_writable(connection, station_name, [business_date])
            clean_reason = str(reason or '').strip()
            validate_supplement_mutation(expected_revision, clean_reason, existing=True)
            if existing is None:
                return False
            self.revisions.enforce_in_connection(connection, station_name, business_date,
                f'supplement:{category_text}', expected_revision,
                json.loads(str(existing['payload_json'])) if existing else None)
            deleted = repository.delete(station_name, business_date, category_text)
            if deleted:
                revision = self.revisions.bump_in_connection(
                    connection,
                    station_name,
                    business_date,
                    f"supplement:{category_text}",
                )
                self.revisions.append_fact_in_connection(
                    connection,
                    station_name,
                    business_date,
                    "supplement",
                    category_text,
                    "deleted",
                    {
                        "before": {"data": json.loads(str(existing["payload_json"])),
                                   "recorded_by": str(existing["recorded_by"]),
                                   "reason": str(existing["reason"])},
                        "after": None,
                    },
                    source_id=f'manual:{category_text}',
                    actor=str(existing["recorded_by"]),
                    reason=clean_reason,
                    revision=revision,
                )
                OperationLogRepository(connection).add(
                    "manual_supplement_deleted",
                    f"{business_date} 删除{category_text}补录",
                    "warning",
                    self.now(),
                )
        return deleted
