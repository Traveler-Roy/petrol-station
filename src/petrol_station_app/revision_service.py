from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from .database import connect, now_text
from .file_utils import business_date_text


class RevisionConflictError(ValueError):
    """A client attempted to overwrite an object using a stale revision."""

    def __init__(self, message: str, *, current_revision: int, current_value: Any):
        super().__init__(message)
        self.current_revision = int(current_revision)
        self.current_value = current_value


class RevisionRepository:
    """Object and business-fact revision SQL. This repository owns no transaction."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def object_revision(self, station_name: str, business_date: str, object_key: str) -> int:
        row = self.connection.execute(
            "SELECT revision FROM object_revisions WHERE station_name = ? AND business_date = ? AND object_key = ?",
            (station_name, business_date, object_key),
        ).fetchone()
        return int(row["revision"]) if row else 0

    def save_object_revision(
        self, station_name: str, business_date: str, object_key: str, revision: int, updated_at: str
    ) -> None:
        self.connection.execute(
            """
            INSERT INTO object_revisions(station_name, business_date, object_key, revision, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(station_name, business_date, object_key) DO UPDATE SET
                revision = excluded.revision, updated_at = excluded.updated_at
            """,
            (station_name, business_date, object_key, revision, updated_at),
        )

    def next_fact_revision(
        self, station_name: str, business_date: str, object_type: str, object_key: str
    ) -> int:
        row = self.connection.execute(
            """
            SELECT COALESCE(MAX(revision), 0) AS revision
            FROM business_fact_revisions
            WHERE station_name=? AND business_date=? AND object_type=? AND object_key=?
            """,
            (station_name, business_date, object_type, object_key),
        ).fetchone()
        return int(row["revision"]) + 1

    def add_fact_revision(self, values: tuple[Any, ...]) -> None:
        self.connection.execute(
            """
            INSERT INTO business_fact_revisions(
                station_name, business_date, object_type, object_key, revision,
                action, source_id, payload_json, actor, reason, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            values,
        )

    def latest_fact(self, station_name, business_date, object_type, object_key):
        row = self.connection.execute(
            'SELECT payload_json FROM business_fact_revisions WHERE station_name=? AND business_date=? '
            'AND object_type=? AND object_key=? ORDER BY id DESC LIMIT 1',
            (station_name, business_date, object_type, object_key)).fetchone()
        return json.loads(row['payload_json']) if row else None

    def fact_history(self, station_name: str, business_date: str) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT object_type, object_key, revision, action, source_id,
                   payload_json, actor, reason, created_at
            FROM business_fact_revisions
            WHERE station_name=? AND business_date=?
            ORDER BY id DESC
            """,
            (station_name, business_date),
        ).fetchall()


class RevisionService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    def object_revision_in_connection(
        self, connection: sqlite3.Connection, station_name: str, business_date: str, object_key: str
    ) -> int:
        return RevisionRepository(connection).object_revision(
            station_name, business_date_text(business_date), object_key
        )

    def object_revision(self, station_name: str, business_date: str, object_key: str) -> int:
        with self.connection_factory() as connection:
            return self.object_revision_in_connection(connection, station_name, business_date, object_key)

    def bump_in_connection(
        self, connection: sqlite3.Connection, station_name: str, business_date: str, object_key: str
    ) -> int:
        business_date = business_date_text(business_date)
        repository = RevisionRepository(connection)
        revision = repository.object_revision(station_name, business_date, object_key) + 1
        repository.save_object_revision(station_name, business_date, object_key, revision, self.now())
        return revision

    def append_fact_in_connection(
        self,
        connection: sqlite3.Connection,
        station_name: str,
        business_date: str,
        object_type: str,
        object_key: str,
        action: str,
        payload: dict[str, Any],
        *,
        source_id: str = "",
        actor: str = "",
        reason: str = "",
        revision: int | None = None,
    ) -> int:
        repository = RevisionRepository(connection)
        business_date = business_date_text(business_date)
        current_revision = revision if revision is not None else repository.next_fact_revision(
            station_name, business_date, object_type, object_key
        )
        repository.add_fact_revision(
            (
                station_name, business_date, object_type, object_key, int(current_revision), action,
                str(source_id), json.dumps(payload, ensure_ascii=False), str(actor).strip(),
                str(reason).strip(), self.now(),
            )
        )
        return int(current_revision)

    def fact_history(self, station_name: str, business_date: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            rows = RevisionRepository(connection).fact_history(station_name, business_date_text(business_date))
        return [
            {
                "object_type": row["object_type"], "object_key": row["object_key"],
                "revision": int(row["revision"]), "action": row["action"],
                "source_id": row["source_id"], "data": json.loads(row["payload_json"]),
                "actor": row["actor"], "reason": row["reason"], "created_at": row["created_at"],
            }
            for row in rows
        ]

    def enforce_in_connection(
        self,
        connection: sqlite3.Connection,
        station_name: str,
        business_date: str,
        object_key: str,
        expected_revision: int | None,
        current_value: Any,
    ) -> int:
        current = self.object_revision_in_connection(connection, station_name, business_date, object_key)
        if expected_revision is not None and int(expected_revision) != current:
            raise RevisionConflictError(
                "该记录已被其他标签页或窗口修改，请刷新后重试；已保留你的未保存内容。",
                current_revision=current,
                current_value=current_value,
            )
        return current
