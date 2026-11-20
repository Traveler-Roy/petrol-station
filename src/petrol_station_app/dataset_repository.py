"""Read-only dataset identity, stored inside SQLite so backups retain it."""
from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

from .migrations import schema_version

DATASET_APPLICATION_ID = 0x50535432


class DatasetRepository:
    def inspect(self, path: Path) -> dict:
        if not path.exists():
            return {"exists": False, "application_id": None, "schema": 0}
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as conn:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            identity = conn.execute("PRAGMA application_id").fetchone()[0]
            objects = conn.execute("SELECT COUNT(*) FROM sqlite_master").fetchone()[0]
            legacy_tables = False
            if objects and identity == 0:
                names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                legacy_tables = ({"upload_batches", "report_files"} <= names
                                 or {"business_days", "order_records"} <= names)
            return {"exists": bool(objects or identity), "legacy_tables": legacy_tables,
                    "application_id": identity,
                    "schema": schema_version(conn)}

    def mark_new(self, path: Path) -> None:
        with closing(sqlite3.connect(path)) as conn:
            conn.execute(f"PRAGMA application_id={DATASET_APPLICATION_ID}")
