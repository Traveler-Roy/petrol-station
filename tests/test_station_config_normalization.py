from __future__ import annotations

import json
import sqlite3

import pytest

from petrol_station_app import database_schema, migrations, paths
from petrol_station_app.report_batch_query_service import ReportBatchQueryService
from petrol_station_app.report_batch_workflow_service import ReportBatchWorkflowService
from petrol_station_app.station_configuration import merged_station_settings
from petrol_station_app.station_settings_service import StationSettingsService


class Clock:
    def __init__(self, value: str = "2026-12-01 12:00:00"):
        self.value = value

    def __call__(self) -> str:
        return self.value


def normalized_service(tmp_path, clock: Clock) -> tuple[StationSettingsService, sqlite3.Connection]:
    database_path = tmp_path / "station-config.db"
    database_schema.apply_base_schema(database_path)
    migrations.ensure_schema_current(database_path, tmp_path / "backups")

    def connection_factory():
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return connection

    return StationSettingsService(connection_factory, clock), connection_factory()


def _payload(boundary: str, density_92: float) -> dict:
    return {
        **merged_station_settings(),
        "business_day_boundary": boundary,
        "density": {"92#": density_92, "95#": 0.75, "0#": 0.835},
        "gun_map": [{"gun_no": 7, "oil": "92#"}],
        "tank_map": [{"tank_no": 9, "oil": "92#"}],
        "payment_mapping": {"旧关键字": "旧渠道"},
        "thresholds": {"tank_difference_liters": 123.0},
    }


def _create_legacy_station_settings(path, payload: dict, updated_at: str = "2026-03-04 05:06:07") -> bytes:
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE station_settings(id INTEGER PRIMARY KEY, payload_json TEXT NOT NULL, updated_at TEXT NOT NULL)"
    )
    connection.execute(
        "INSERT INTO station_settings(id, payload_json, updated_at) VALUES (1, ?, ?)",
        (json.dumps(payload, ensure_ascii=False), updated_at),
    )
    connection.commit()
    connection.close()
    return path.read_bytes()


def test_v8_backfills_legacy_json_into_station_versions_and_typed_children(tmp_path):
    database_path = tmp_path / "data" / "petrol_station.db"
    legacy = _payload("06:45", 0.731)
    legacy["stations"] = ["总站", "东站"]
    legacy["active_station"] = "东站"
    _create_legacy_station_settings(database_path, legacy)

    assert migrations.ensure_schema_current(database_path, tmp_path / "backups") == list(
        range(1, migrations.CURRENT_SCHEMA_VERSION + 1)
    )

    connection = sqlite3.connect(database_path)
    try:
        stations = connection.execute(
            "SELECT station_name FROM stations ORDER BY display_order"
        ).fetchall()
        assert [row[0] for row in stations] == ["总站", "东站"]
        active = connection.execute(
            """
            SELECT s.station_name FROM application_preferences p
            JOIN stations s ON s.id = p.active_station_id WHERE p.id = 1
            """
        ).fetchone()[0]
        assert active == "东站"
        versions = connection.execute(
            """
            SELECT s.station_name, v.version_no, v.effective_at, v.created_at
            FROM station_config_versions v JOIN stations s ON s.id = v.station_id
            ORDER BY s.display_order
            """
        ).fetchall()
        assert [tuple(row) for row in versions] == [
            ("总站", 1, "0001-01-01 00:00:00", "2026-03-04 05:06:07"),
            ("东站", 1, "0001-01-01 00:00:00", "2026-03-04 05:06:07"),
        ]
        version_id = connection.execute(
            "SELECT id FROM station_config_versions WHERE version_no = 1 ORDER BY id LIMIT 1"
        ).fetchone()[0]
        rule = connection.execute(
            "SELECT business_day_boundary, tank_difference_liters FROM station_business_rules WHERE config_version_id = ?",
            (version_id,),
        ).fetchone()
        assert tuple(rule) == ("06:45", 123.0)
        assert connection.execute(
            "SELECT density FROM station_fuel_parameters WHERE config_version_id = ? AND oil = '92#'",
            (version_id,),
        ).fetchone()[0] == 0.731
        assert connection.execute(
            "SELECT oil FROM station_gun_mappings WHERE config_version_id = ? AND gun_no = 7",
            (version_id,),
        ).fetchone()[0] == "92#"
        assert connection.execute(
            "SELECT oil FROM station_tank_mappings WHERE config_version_id = ? AND tank_no = 9",
            (version_id,),
        ).fetchone()[0] == "92#"
        assert connection.execute(
            "SELECT payment_method FROM station_payment_mappings WHERE config_version_id = ? AND source_keyword = '旧关键字'",
            (version_id,),
        ).fetchone()[0] == "旧渠道"
        # The rollback source remains byte-for-byte the original JSON row.
        assert json.loads(connection.execute("SELECT payload_json FROM station_settings WHERE id = 1").fetchone()[0]) == legacy
    finally:
        connection.close()


def test_v8_recheck_does_not_duplicate_backfilled_versions_or_mappings(tmp_path):
    database_path = tmp_path / "data" / "petrol_station.db"
    legacy = _payload("06:45", 0.731)
    _create_legacy_station_settings(database_path, legacy)
    migrations.ensure_schema_current(database_path, tmp_path / "backups")
    connection = sqlite3.connect(database_path)
    try:
        migrations._backfill_legacy_station_settings(connection)
        migrations._backfill_legacy_station_settings(connection)
        connection.commit()
        assert connection.execute("SELECT COUNT(*) FROM station_config_versions").fetchone()[0] == 1
        assert connection.execute("SELECT COUNT(*) FROM station_fuel_parameters").fetchone()[0] == len(legacy["density"])
        assert connection.execute("SELECT COUNT(*) FROM station_gun_mappings").fetchone()[0] == len(legacy["gun_map"])
        assert connection.execute("SELECT COUNT(*) FROM station_tank_mappings").fetchone()[0] == len(legacy["tank_map"])
        assert connection.execute("SELECT COUNT(*) FROM station_payment_mappings").fetchone()[0] == len(
            merged_station_settings(legacy)["payment_mapping"]
        )
    finally:
        connection.close()


def test_v8_backfill_failure_leaves_original_database_unchanged(tmp_path, monkeypatch):
    database_path = tmp_path / "data" / "petrol_station.db"
    original = _create_legacy_station_settings(database_path, _payload("06:45", 0.731))
    real_backfill = migrations._backfill_legacy_station_settings

    def fail_after_backfill(connection):
        real_backfill(connection)
        raise RuntimeError("injected v8 backfill failure")

    monkeypatch.setattr(migrations, "_backfill_legacy_station_settings", fail_after_backfill)
    with pytest.raises(migrations.MigrationError, match="injected v8 backfill failure"):
        migrations.ensure_schema_current(database_path, tmp_path / "backups")

    assert database_path.read_bytes() == original
    connection = sqlite3.connect(database_path)
    try:
        names = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        assert names == {"station_settings"}
    finally:
        connection.close()


def test_versions_are_append_only_and_resolve_at_time_boundaries(tmp_path):
    clock = Clock()
    service, verification = normalized_service(tmp_path, clock)
    try:
        first = _payload("08:00", 0.71)
        service.save(first, effective_at="2026-01-01 00:00:00")
        second = {**service.get(), "business_day_boundary": "06:30", "density": {"92#": 0.73, "95#": 0.75, "0#": 0.835}}
        service.save(second, effective_at="2026-02-01 10:00:00")

        assert service.get_for_station("盈曦建北加油站", "2026-02-01 09:59:59")["business_day_boundary"] == "08:00"
        assert service.get_for_station("盈曦建北加油站", "2026-02-01 10:00:00")["business_day_boundary"] == "06:30"
        assert service.get_for_business_date("盈曦建北加油站", "2026-01-31")["density"]["92#"] == 0.71
        history = service.version_history("盈曦建北加油站")
        assert [(row["version_no"], row["effective_at"]) for row in history] == [
            (3, "2026-02-01 10:00:00"),
            (2, "2026-01-01 00:00:00"),
            (1, "0001-01-01 00:00:00"),
        ]
        assert verification.execute("SELECT COUNT(*) FROM station_config_versions").fetchone()[0] == 3
        with pytest.raises(ValueError, match="同一站点"):
            service.save({**second, "business_day_boundary": "05:00"}, effective_at="2026-02-01 10:00:00")
    finally:
        verification.close()

def test_station_configurations_and_active_preference_are_strictly_isolated(tmp_path):
    clock = Clock()
    service, verification = normalized_service(tmp_path, clock)
    try:
        service.create_next_version("甲站", _payload("08:00", 0.71), "2026-01-01 00:00:00")
        service.create_next_version("乙站", _payload("06:00", 0.79), "2026-01-01 00:00:00")
        # This first full compatibility save only establishes the directory preference.
        service.save({**service.get(), "stations": [*service.get()["stations"], "甲站", "乙站"], "active_station": "甲站"})
        before_a = service.version_history("甲站")
        before_b = service.version_history("乙站")

        switched = service.save({**service.get(), "active_station": "乙站"})
        assert switched["active_station"] == "乙站"
        assert switched["business_day_boundary"] == "06:00"
        assert service.get_for_station("甲站", "2026-12-01 12:00:00")["density"]["92#"] == 0.71
        assert service.get_for_station("乙站", "2026-12-01 12:00:00")["density"]["92#"] == 0.79
        assert service.version_history("甲站") == before_a
        assert service.version_history("乙站") == before_b

        service.create_next_version("乙站", _payload("05:30", 0.81), "2026-06-01 00:00:00")
        assert service.get_for_station("甲站", "2026-12-01 12:00:00")["business_day_boundary"] == "08:00"
        assert service.get_for_station("乙站", "2026-12-01 12:00:00")["business_day_boundary"] == "05:30"
        assert verification.execute("PRAGMA foreign_key_check").fetchall() == []
    finally:
        verification.close()


def test_v9_report_batches_bind_generation_version_and_expire_when_scheduled_version_is_due(tmp_path):
    clock = Clock("2026-01-01 12:00:00")
    service, verification = normalized_service(tmp_path, clock)
    database_path = tmp_path / "station-config.db"
    station = "盈曦建北加油站"

    def connection_factory():
        connection = sqlite3.connect(database_path)
        connection.row_factory = sqlite3.Row
        return connection

    report = paths.reports_dir() / "configuration-binding" / "report.xlsx"
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_bytes(b"configuration-binding")
    try:
        service.create_next_version(station, _payload("08:00", 0.71), "2026-01-01 00:00:00")
        service.create_next_version(station, _payload("06:00", 0.79), "2026-01-02 00:00:00")

        batch_id = ReportBatchWorkflowService(connection_factory, clock).record(
            "2026-01-01", {"sales": report}, station, "orders_only"
        )
        bound_version = verification.execute(
            "SELECT station_config_version_id FROM report_batches WHERE id = ?", (batch_id,)
        ).fetchone()[0]
        first_version = verification.execute(
            """
            SELECT id FROM station_config_versions
            WHERE effective_at = '2026-01-01 00:00:00'
            """
        ).fetchone()[0]
        assert bound_version == first_version

        query = ReportBatchQueryService(connection_factory, clock)
        assert query.history(station)[0]["configuration_stale"] is False
        assert query.registered_report_file(report.name, station, batch_id=report.parent.name) == report

        clock.value = "2026-01-02 00:00:00"
        latest = query.latest_for_business_days(station, ["2026-01-01"])["2026-01-01"]
        assert latest["configuration_stale"] is True
        assert latest["needs_regeneration"] is True
        with pytest.raises(ValueError, match="配置版本已到期"):
            query.registered_report_file(report.name, station, batch_id=report.parent.name)
        assert query.resolve_registered_file(report, station) is None

        # Simulate a v8 batch and prove v9 fills the immutable generation binding
        # once, then recognizes the migration as already applied on recheck.
        verification.execute("UPDATE report_batches SET station_config_version_id = NULL WHERE id = ?", (batch_id,))
        verification.execute("DELETE FROM schema_migrations WHERE version >= 9")
        verification.commit()
    finally:
        verification.close()

    assert migrations.ensure_schema_current(database_path, tmp_path / "backups") == list(range(9, migrations.CURRENT_SCHEMA_VERSION + 1))
    assert migrations.ensure_schema_current(database_path, tmp_path / "backups") == []
    connection = connection_factory()
    try:
        assert connection.execute(
            "SELECT station_config_version_id FROM report_batches WHERE id = ?", (batch_id,)
        ).fetchone()[0] == first_version
    finally:
        connection.close()


def test_compatibility_save_retires_missing_station_without_deleting_history(tmp_path):
    clock = Clock()
    service, verification = normalized_service(tmp_path, clock)
    station = "待删除站"
    try:
        original = service.get()
        service.save({**original, "stations": [*original["stations"], station]})
        before = service.version_history(station)
        before_config = service.get_for_station(station)

        retired = service.save(original)

        assert service.version_history(station) == before
        assert station not in retired["stations"]
        assert service.get_for_station(station) == before_config
        assert verification.execute(
            "SELECT retired_at FROM stations WHERE station_name = ?", (station,)
        ).fetchone()[0]

        restored = service.save({**original, "stations": [*original["stations"], station]})
        assert station in restored["stations"]
        removed = service.remove_station(station)
        assert station not in removed["stations"]
    finally:
        verification.close()
