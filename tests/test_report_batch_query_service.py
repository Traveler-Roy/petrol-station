import sqlite3
from pathlib import Path

import pytest

from petrol_station_app import paths
from petrol_station_app.report_batch_query_service import ReportBatchQueryService


def _connect(database):
    connection = sqlite3.connect(database)
    connection.row_factory = sqlite3.Row
    return connection


def _service(database, root, monkeypatch):
    monkeypatch.setattr(paths, "application_root", lambda: Path(root))
    return ReportBatchQueryService(lambda: _connect(database))


def test_report_batch_query_service_preserves_history_latest_and_registered_file_selection(tmp_path, monkeypatch):
    database = tmp_path / "reports.db"
    with _connect(database) as connection:
        connection.executescript(
            """
            CREATE TABLE report_batches(
                id INTEGER PRIMARY KEY, upload_id TEXT NOT NULL, filename TEXT NOT NULL,
                business_date TEXT NOT NULL, station_name TEXT NOT NULL, report_basis TEXT NOT NULL,
                needs_regeneration INTEGER NOT NULL, status TEXT NOT NULL, source_revision INTEGER NOT NULL,
                output_dir TEXT NOT NULL, failure_reason TEXT NOT NULL, completed_at TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE report_files(
                id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL, report_type TEXT NOT NULL,
                filename TEXT NOT NULL, file_path TEXT NOT NULL, file_size INTEGER NOT NULL,
                file_sha256 TEXT NOT NULL
            );
            """
        )
        connection.executemany(
            "INSERT INTO report_batches VALUES (?, ?, ?, ?, '站点甲', 'orders', 0, ?, ?, '', '', ?, ?)",
            [
                (1, "old", "旧批次", "2026-09-14", "valid", 2, "2026-09-14 09:00:00", "2026-09-14 09:00:00"),
                (2, "new", "新批次", "2026-09-14", "valid", 3, "2026-09-14 10:00:00", "2026-09-14 10:00:00"),
                (3, "other", "其他日", "2026-09-15", "failed", 4, "2026-09-15 10:00:00", "2026-09-15 10:00:00"),
            ],
        )
        connection.executemany(
            "INSERT INTO report_files VALUES (?, ?, ?, ?, ?, 10, 'hash')",
            [
                (1, 1, "sales_daily", "日报.xlsx", "runtime/reports/old/日报.xlsx"),
                (2, 2, "sales_daily", "日报.xlsx", "runtime/reports/new/日报.xlsx"),
                (3, 3, "sales_daily", "其他.xlsx", "runtime/reports/other/其他.xlsx"),
            ],
        )

    service = _service(database, tmp_path, monkeypatch)
    history = service.history("站点甲")
    assert [item["upload_id"] for item in history] == ["other", "new", "old"]
    assert history[1]["reports"] == {"sales_daily": "日报.xlsx"}
    assert history[1]["folder"] == str(tmp_path / "runtime/reports/new")

    registered, latest = service.registered_file("日报.xlsx", "站点甲", "new", None)
    assert registered is not None
    assert registered["id"] == 2
    assert latest == 2

    latest_reports = service.latest_for_business_days("站点甲", ["2026-09-14", "2026-09-15"])
    assert latest_reports["2026-09-14"]["upload_id"] == "new"
    assert latest_reports["2026-09-15"]["status"] == "failed"
