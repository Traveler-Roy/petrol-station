import sqlite3

import pytest

from petrol_station_app.station_settings_service import (
    StationSettingsRepository,
    StationSettingsService,
    merged_station_settings,
)


class RecordingConnection:
    def __init__(self):
        self.statements = []

    def execute(self, statement, parameters=()):
        self.statements.append((statement, parameters))
        return self

    def commit(self):
        raise AssertionError("Repository must not commit transactions")


def test_station_settings_repository_only_executes_sql():
    connection = RecordingConnection()
    repository = StationSettingsRepository(connection)

    repository.mark_reports_for_regeneration()
    repository.bump_lifecycle_revision()
    repository.save(merged_station_settings(), "2026-09-15 12:00:00")

    assert len(connection.statements) == 3


def test_station_settings_service_rolls_back_the_whole_save(tmp_path):
    database = tmp_path / "settings.db"
    connection = sqlite3.connect(database)
    connection.executescript(
        """
        CREATE TABLE station_settings(id INTEGER PRIMARY KEY, payload_json TEXT, updated_at TEXT);
        CREATE TABLE report_batches(id INTEGER PRIMARY KEY, needs_regeneration INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE lifecycle_revision(id INTEGER PRIMARY KEY, revision INTEGER NOT NULL);
        INSERT INTO report_batches(id, needs_regeneration) VALUES (1, 0);
        INSERT INTO lifecycle_revision(id, revision) VALUES (1, 7);
        CREATE TRIGGER reject_settings_save BEFORE INSERT ON station_settings
        BEGIN
            SELECT RAISE(ABORT, 'injected failure');
        END;
        """
    )
    connection.close()

    def connect():
        result = sqlite3.connect(database)
        result.row_factory = sqlite3.Row
        return result

    service = StationSettingsService(connect, lambda: "2026-09-15 12:00:00")
    changed = {**merged_station_settings(), "business_day_boundary": "06:30"}

    with pytest.raises(sqlite3.IntegrityError, match="injected failure"):
        service.save(changed)

    verification = connect()
    try:
        report = verification.execute("SELECT needs_regeneration FROM report_batches WHERE id = 1").fetchone()
        revision = verification.execute("SELECT revision FROM lifecycle_revision WHERE id = 1").fetchone()
        stored = verification.execute("SELECT COUNT(*) AS count FROM station_settings").fetchone()
    finally:
        verification.close()

    assert report["needs_regeneration"] == 0
    assert revision["revision"] == 7
    assert stored["count"] == 0
