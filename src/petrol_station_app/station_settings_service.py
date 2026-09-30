"""Versioned, station-scoped configuration with a legacy HTTP compatibility view."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from typing import Any, Callable

from .database import begin_immediate, begin_read, connect, now_text
from .station_configuration import (
    BUSINESS_SETTING_KEYS,
    business_setting_changes,
    DEFAULT_STATION_NAME,
    DEFAULT_STATION_SETTINGS,
    merged_station_settings,
    validate_business_settings,
    validate_station_settings,
)


# Kept as a public compatibility name for callers that previously imported it.
GENERATION_SETTING_KEYS = BUSINESS_SETTING_KEYS
_EARLIEST_EFFECTIVE_AT = "0001-01-01 00:00:00"


class ConfigurationConflict(ValueError):
    def __init__(self, revision: int):
        super().__init__("配置已被其他页面修改，请刷新最新配置并重新确认；当前草稿尚未保存。")
        self.revision = revision


class StationSettingsRepository:
    """Station-settings SQL operations. Transaction ownership stays with the service."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def has_versioned_schema(self) -> bool:
        required = {"stations", "application_preferences", "station_config_versions"}
        rows = self.connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        ).fetchall()
        return required <= {str(row[0]) for row in rows}

    def enable_foreign_keys(self) -> None:
        """SQLite applies foreign-key enforcement per connection."""
        self.connection.execute("PRAGMA foreign_keys = ON")

    def revision(self) -> int:
        return int(self.connection.execute("SELECT revision FROM configuration_revision WHERE id = 1").fetchone()[0])

    # Retained only as a read/fallback adapter for pre-v8 databases. New code
    # never writes station_settings after the normalized schema is present.
    def payload_json(self) -> str | None:
        row = self.connection.execute("SELECT payload_json FROM station_settings WHERE id = 1").fetchone()
        return str(row["payload_json"]) if row else None

    def save(self, payload: dict[str, Any], updated_at: str) -> None:
        """Legacy-table writer used solely when a caller supplies an unmigrated DB."""
        self.connection.execute(
            """
            INSERT INTO station_settings(id, payload_json, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET payload_json = excluded.payload_json, updated_at = excluded.updated_at
            """,
            (json.dumps(payload, ensure_ascii=False), updated_at),
        )

    def station_rows(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT id, station_name, display_order, retired_at
            FROM stations WHERE retired_at = '' ORDER BY display_order, id
            """
        ).fetchall()

    def all_station_rows(self) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT id, station_name, display_order, retired_at FROM stations ORDER BY display_order, id"
        ).fetchall()

    def station(self, station_name: str) -> sqlite3.Row | None:
        return self.connection.execute(
            "SELECT id, station_name, display_order, retired_at FROM stations WHERE station_name = ?",
            (station_name,),
        ).fetchone()

    def ensure_station(self, station_name: str, display_order: int, created_at: str) -> sqlite3.Row:
        self.connection.execute(
            """
            INSERT OR IGNORE INTO stations(station_name, display_order, created_at)
            VALUES (?, ?, ?)
            """,
            (station_name, display_order, created_at),
        )
        self.connection.execute(
            "UPDATE stations SET display_order = ?, retired_at = '' WHERE station_name = ?",
            (display_order, station_name),
        )
        row = self.station(station_name)
        if row is None:
            raise RuntimeError("站点目录写入后无法读取站点。")
        return row

    def delete_station(self, station_name: str) -> None:
        self.connection.execute("DELETE FROM stations WHERE station_name = ?", (station_name,))

    def retire_station(self, station_name: str, retired_at: str) -> None:
        self.connection.execute(
            "UPDATE stations SET retired_at = ? WHERE station_name = ? AND retired_at = ''",
            (retired_at, station_name),
        )

    def active_station_name(self) -> str | None:
        row = self.connection.execute(
            """
            SELECT s.station_name
            FROM application_preferences p
            JOIN stations s ON s.id = p.active_station_id
            WHERE p.id = 1
            """
        ).fetchone()
        return str(row["station_name"]) if row else None

    def set_active_station(self, station_id: int, updated_at: str) -> None:
        self.connection.execute(
            """
            INSERT INTO application_preferences(id, active_station_id, updated_at)
            VALUES (1, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                active_station_id = excluded.active_station_id,
                updated_at = excluded.updated_at
            """,
            (station_id, updated_at),
        )

    def next_version_number(self, station_id: int) -> int:
        row = self.connection.execute(
            "SELECT COALESCE(MAX(version_no), 0) + 1 AS next_version FROM station_config_versions WHERE station_id = ?",
            (station_id,),
        ).fetchone()
        return int(row["next_version"])

    def version_at(self, station_id: int, effective_at: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT id, station_id, version_no, effective_at, created_at, status
            FROM station_config_versions
            WHERE station_id = ? AND effective_at = ?
            """,
            (station_id, effective_at),
        ).fetchone()

    def effective_version(self, station_id: int, as_of: str) -> sqlite3.Row | None:
        return self.connection.execute(
            """
            SELECT id, station_id, version_no, effective_at, created_at, status
            FROM station_config_versions
            WHERE station_id = ? AND status = 'published' AND effective_at <= ?
            ORDER BY effective_at DESC, version_no DESC
            LIMIT 1
            """,
            (station_id, as_of),
        ).fetchone()

    def version_history(self, station_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT version_no, effective_at, created_at, status
            FROM station_config_versions
            WHERE station_id = ?
            ORDER BY effective_at DESC, version_no DESC
            """,
            (station_id,),
        ).fetchall()

    def create_version(
        self, station_id: int, version_no: int, effective_at: str, created_at: str
    ) -> int:
        cursor = self.connection.execute(
            """
            INSERT INTO station_config_versions(station_id, version_no, effective_at, created_at, status)
            VALUES (?, ?, ?, ?, 'published')
            """,
            (station_id, version_no, effective_at, created_at),
        )
        return int(cursor.lastrowid)

    def insert_business_rules(self, version_id: int, settings: dict[str, Any]) -> None:
        self.connection.execute(
            """
            INSERT INTO station_business_rules(config_version_id, business_day_boundary, tank_difference_liters)
            VALUES (?, ?, ?)
            """,
            (
                version_id,
                str(settings["business_day_boundary"]),
                float(settings["thresholds"]["tank_difference_liters"]),
            ),
        )

    def insert_fuel_parameters(self, version_id: int, density: dict[str, float]) -> None:
        self.connection.executemany(
            """
            INSERT INTO station_fuel_parameters(config_version_id, oil, density)
            VALUES (?, ?, ?)
            """,
            [(version_id, oil, float(value)) for oil, value in density.items()],
        )

    def insert_gun_mappings(self, version_id: int, mappings: list[dict[str, Any]]) -> None:
        self.connection.executemany(
            """
            INSERT INTO station_gun_mappings(config_version_id, gun_no, oil)
            VALUES (?, ?, ?)
            """,
            [(version_id, int(item["gun_no"]), str(item["oil"])) for item in mappings],
        )

    def insert_tank_mappings(self, version_id: int, mappings: list[dict[str, Any]]) -> None:
        self.connection.executemany(
            """
            INSERT INTO station_tank_mappings(config_version_id, tank_no, oil)
            VALUES (?, ?, ?)
            """,
            [(version_id, int(item["tank_no"]), str(item["oil"])) for item in mappings],
        )

    def insert_payment_mappings(self, version_id: int, mappings: dict[str, str]) -> None:
        self.connection.executemany(
            """
            INSERT INTO station_payment_mappings(config_version_id, source_keyword, payment_method)
            VALUES (?, ?, ?)
            """,
            [(version_id, keyword, value) for keyword, value in mappings.items()],
        )

    def business_rules(self, version_id: int) -> sqlite3.Row:
        row = self.connection.execute(
            """
            SELECT business_day_boundary, tank_difference_liters
            FROM station_business_rules WHERE config_version_id = ?
            """,
            (version_id,),
        ).fetchone()
        if row is None:
            raise RuntimeError("配置版本缺少业务规则。")
        return row

    def fuel_parameters(self, version_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT oil, density FROM station_fuel_parameters WHERE config_version_id = ? ORDER BY oil",
            (version_id,),
        ).fetchall()

    def gun_mappings(self, version_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT gun_no, oil FROM station_gun_mappings WHERE config_version_id = ? ORDER BY gun_no",
            (version_id,),
        ).fetchall()

    def tank_mappings(self, version_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            "SELECT tank_no, oil FROM station_tank_mappings WHERE config_version_id = ? ORDER BY tank_no, oil",
            (version_id,),
        ).fetchall()

    def payment_mappings(self, version_id: int) -> list[sqlite3.Row]:
        return self.connection.execute(
            """
            SELECT source_keyword, payment_method FROM station_payment_mappings
            WHERE config_version_id = ? ORDER BY source_keyword
            """,
            (version_id,),
        ).fetchall()

    def mark_reports_for_regeneration(self, station_name: str | None = None) -> None:
        if station_name is None:
            self.connection.execute("UPDATE report_batches SET needs_regeneration = 1 WHERE needs_regeneration = 0")
            return
        self.connection.execute(
            """
            UPDATE report_batches SET needs_regeneration = 1
            WHERE station_name = ? AND needs_regeneration = 0
            """,
            (station_name,),
        )

    def bump_lifecycle_revision(self) -> None:
        self.connection.execute("UPDATE lifecycle_revision SET revision = revision + 1 WHERE id = 1")


class StationSettingsService:
    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text

    @staticmethod
    def _decode(payload_json: str | None) -> dict[str, Any]:
        if payload_json is None:
            return merged_station_settings()
        try:
            return validate_station_settings(json.loads(payload_json))
        except (json.JSONDecodeError, TypeError, ValueError):
            return merged_station_settings()

    @staticmethod
    def _normalise_effective_at(value: str) -> str:
        candidate = str(value or "").strip().replace("T", " ")
        try:
            return datetime.strptime(candidate, "%Y-%m-%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            try:
                return datetime.strptime(candidate, "%Y-%m-%d %H:%M:%S.%f").strftime("%Y-%m-%d %H:%M:%S.%f")
            except ValueError as exc:
                raise ValueError("生效时间必须是 YYYY-MM-DD HH:MM:SS。") from exc

    def _now(self) -> str:
        return self._normalise_effective_at(self.now())

    def _lookup_now(self) -> str:
        """Include automatic sub-second versions written during the current second."""
        current = self._now()
        return current if "." in current else f"{current}.999999"

    @staticmethod
    def _business_from_version(
        repository: StationSettingsRepository, version: sqlite3.Row | None
    ) -> dict[str, Any]:
        if version is None:
            return validate_business_settings({})
        version_id = int(version["id"])
        rules = repository.business_rules(version_id)
        return validate_business_settings(
            {
                "business_day_boundary": str(rules["business_day_boundary"]),
                "density": {str(row["oil"]): float(row["density"]) for row in repository.fuel_parameters(version_id)},
                "gun_map": [
                    {"gun_no": int(row["gun_no"]), "oil": str(row["oil"])}
                    for row in repository.gun_mappings(version_id)
                ],
                "tank_map": [
                    {"tank_no": int(row["tank_no"]), "oil": str(row["oil"])}
                    for row in repository.tank_mappings(version_id)
                ],
                "payment_mapping": {
                    str(row["source_keyword"]): str(row["payment_method"])
                    for row in repository.payment_mappings(version_id)
                },
                "thresholds": {"tank_difference_liters": float(rules["tank_difference_liters"])},
            }
        )

    def _business_for_station(
        self, repository: StationSettingsRepository, station_name: str, as_of: str
    ) -> dict[str, Any]:
        station = repository.station(station_name)
        if station is None:
            raise ValueError(f"站点“{station_name}”不存在。")
        return self._business_from_version(repository, repository.effective_version(int(station["id"]), as_of))

    def _compatibility_settings(
        self, repository: StationSettingsRepository, as_of: str
    ) -> dict[str, Any]:
        rows = repository.station_rows()
        if not rows:
            return merged_station_settings()
        stations = [str(row["station_name"]) for row in rows]
        active = repository.active_station_name() or stations[0]
        business = self._business_for_station(repository, active, as_of)
        return validate_station_settings({**business, "stations": stations, "active_station": active})

    @staticmethod
    def _write_business_version(
        repository: StationSettingsRepository,
        station_id: int,
        settings: dict[str, Any],
        effective_at: str,
        created_at: str,
        allow_same_second: bool = False,
    ) -> int:
        candidate_effective_at = effective_at
        if repository.version_at(station_id, candidate_effective_at) is not None:
            if not allow_same_second:
                raise ValueError("同一站点在同一生效时间只能有一个配置版本。")
            for microsecond in range(1, 1000000):
                candidate_effective_at = f"{effective_at}.{microsecond:06d}"
                if repository.version_at(station_id, candidate_effective_at) is None:
                    break
            else:
                raise ValueError("同一秒内配置保存过于频繁，请指定稍后的生效时间。")
        version_id = repository.create_version(
            station_id, repository.next_version_number(station_id), candidate_effective_at, created_at
        )
        repository.insert_business_rules(version_id, settings)
        repository.insert_fuel_parameters(version_id, settings["density"])
        repository.insert_gun_mappings(version_id, settings["gun_map"])
        repository.insert_tank_mappings(version_id, settings["tank_map"])
        repository.insert_payment_mappings(version_id, settings["payment_mapping"])
        from .financial_fact_repository import FinancialFactRepository
        FinancialFactRepository(repository.connection).seed_station_channels(station_id,settings['payment_mapping'])
        return version_id

    def get(self) -> dict[str, Any]:
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            if not repository.has_versioned_schema():
                return self._decode(repository.payload_json())
            return self._compatibility_settings(repository, self._lookup_now())

    def get_for_station(self, station_name: str, effective_at: str | None = None) -> dict[str, Any]:
        """Resolve one station's business configuration at an explicit wall-clock time."""
        return self.configuration_snapshot_for_station(station_name, effective_at)["settings"]

    def configuration_snapshot_for_station(
        self, station_name: str, effective_at: str | None = None
    ) -> dict[str, Any]:
        """Resolve one immutable configuration snapshot for a configured station.

        Callers which consume more than one setting must retain both returned
        values for the duration of their work.  In particular, report
        generation stores ``version_id`` alongside output produced with
        ``settings``; it must not resolve the two at different wall-clock
        times around a scheduled configuration change.
        """
        as_of = self._normalise_effective_at(effective_at) if effective_at else self._lookup_now()
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            if not repository.has_versioned_schema():
                legacy = self._decode(repository.payload_json())
                if station_name not in legacy["stations"]:
                    raise ValueError(f"站点“{station_name}”不存在。")
                return {
                    "version_id": None,
                    "settings": {key: legacy[key] for key in BUSINESS_SETTING_KEYS},
                }
            station = repository.station(station_name)
            if station is None:
                raise ValueError(f"站点“{station_name}”不存在。")
            version = repository.effective_version(int(station["id"]), as_of)
            return {
                "version_id": int(version["id"]) if version is not None else None,
                "settings": self._business_from_version(repository, version),
            }

    def runtime_configuration_snapshot_for_station(self, station_name: str) -> dict[str, Any]:
        """Return a current snapshot, retaining static-default compatibility.

        Pure report helpers historically accept an unprovisioned text station.
        That case has no normalized version to bind and deliberately receives
        static defaults instead of another station's persisted configuration.
        """
        try:
            return self.configuration_snapshot_for_station(station_name)
        except ValueError:
            return {"version_id": None, "settings": validate_business_settings({})}

    def runtime_settings_for_station(self, station_name: str) -> dict[str, Any]:
        """Return a provisioned station's current rules, or static defaults.

        This is for pure calculation helpers that are also used in isolated unit
        tests before a station has been provisioned. It never borrows another
        station's saved configuration; request workflows provision their station
        before invoking business operations.
        """
        return self.runtime_configuration_snapshot_for_station(station_name)["settings"]

    def legacy_compatible_settings_for_station(self, station_name: str) -> dict[str, Any]:
        """Resolve a configured station, preserving old free-text import behavior.

        Older import callers may send a station name before it has been added to
        the configuration directory. That legacy case keeps the former active
        configuration until the station is explicitly configured; configured
        stations never fall back to another station's version.
        """
        try:
            return self.get_for_station(station_name)
        except ValueError:
            settings = self.get()
            return {key: settings[key] for key in BUSINESS_SETTING_KEYS}

    def ensure_station(self, station_name: str) -> dict[str, Any]:
        """Provision a legacy text-addressed station with its own initial version.

        Historical callers can submit a station name before it was added through
        the settings page. Preserve that entry point by snapshotting the current
        active configuration once, rather than resolving later work through a
        different station's configuration.
        """
        name = str(station_name or "").strip()
        if not name:
            raise ValueError("站点名称不能为空。")
        current = self._now()
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            repository.enable_foreign_keys()
            if not repository.has_versioned_schema():
                legacy = self._decode(repository.payload_json())
                return {key: legacy[key] for key in BUSINESS_SETTING_KEYS}
            existing = repository.station(name)
            if existing is not None:
                return self._business_from_version(
                    repository, repository.effective_version(int(existing["id"]), self._lookup_now())
                )
            begin_immediate(connection)
            rows = repository.station_rows()
            active = repository.active_station_name()
            baseline = (
                self._business_for_station(repository, active, current)
                if active is not None and repository.station(active) is not None
                else validate_business_settings({})
            )
            station = repository.ensure_station(name, len(rows), current)
            self._write_business_version(repository, int(station["id"]), baseline, current, current)
            return baseline

    def get_for_business_date(self, station_name: str, business_date: str) -> dict[str, Any]:
        """Resolve the version in force at the end of an ISO business date."""
        return self.get_for_station(station_name, f"{business_date} 23:59:59.999999")

    def version_history(self, station_name: str) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            if not repository.has_versioned_schema():
                return []
            station = repository.station(station_name)
            if station is None:
                raise ValueError(f"站点“{station_name}”不存在。")
            return [dict(row) for row in repository.version_history(int(station["id"]))]

    def create_next_version(
        self, station_name: str, payload: dict[str, Any], effective_at: str | None = None
    ) -> dict[str, Any]:
        """Append a business version without changing application preferences."""
        business = validate_business_settings(payload)
        current = self._now()
        effect = self._normalise_effective_at(effective_at) if effective_at else current
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            repository.enable_foreign_keys()
            if not repository.has_versioned_schema():
                raise RuntimeError("数据库尚未升级到站点配置版本化结构。")
            begin_immediate(connection)
            station = repository.station(station_name)
            if station is None:
                station = repository.ensure_station(station_name, len(repository.station_rows()), current)
                if effect > current:
                    self._write_business_version(
                        repository, int(station["id"]), validate_business_settings({}), _EARLIEST_EFFECTIVE_AT, current
                    )
            previous = repository.effective_version(int(station["id"]), current)
            previous_business = self._business_from_version(repository, previous)
            self._write_business_version(
                repository,
                int(station["id"]),
                business,
                effect,
                current,
                allow_same_second=effective_at is None,
            )
            if effect <= current and previous_business != business:
                repository.mark_reports_for_regeneration(station_name)
                repository.bump_lifecycle_revision()
        resolved_at = effect if effective_at is not None else f"{current}.999999"
        return self.get_for_station(station_name, resolved_at)

    save_for_station = create_next_version

    def remove_station(
        self,
        station_name: str,
        on_removed: Callable[[sqlite3.Connection, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Delete an empty, non-active station through the protected lifecycle path.

        Compatibility saves intentionally cannot remove a station.  The
        application service performs the business-data guard before reaching
        this method; these directory guards keep the persistence operation from
        being accidentally reused as a general settings update.
        """
        name = str(station_name or "").strip()
        if not name:
            raise ValueError("站点名称不能为空。")
        current = self._now()
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            repository.enable_foreign_keys()
            if not repository.has_versioned_schema():
                raise RuntimeError("数据库尚未升级到站点配置版本化结构。")
            begin_immediate(connection)
            station = repository.station(name)
            if station is None:
                raise ValueError("站点不存在。")
            if repository.active_station_name() == name:
                raise ValueError("当前站点不可删除，请先切换到其他站点。")
            if len(repository.station_rows()) <= 1:
                raise ValueError("至少保留一个站点。")
            from .station_data_query_service import StationDataQueryRepository
            if StationDataQueryRepository(connection).has_data(name):
                raise ValueError("该站点已有业务日数据，不能删除。")
            repository.delete_station(name)
            settings = self._compatibility_settings(repository, self._lookup_now())
            if on_removed is not None:
                on_removed(connection, settings)
            return settings

    def save(
        self,
        payload: dict[str, Any],
        effective_at: str | None = None,
        on_saved: Callable[[sqlite3.Connection, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Save the legacy full JSON shape without overwriting a config version."""
        normalized = validate_station_settings(payload)
        current = self._now()
        effect = self._normalise_effective_at(effective_at) if effective_at else current
        business = {key: normalized[key] for key in BUSINESS_SETTING_KEYS}
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            repository.enable_foreign_keys()
            if not repository.has_versioned_schema():
                begin_immediate(connection)
                previous = self._decode(repository.payload_json())
                if any(previous.get(key) != normalized.get(key) for key in BUSINESS_SETTING_KEYS):
                    repository.mark_reports_for_regeneration()
                    repository.bump_lifecycle_revision()
                repository.save(normalized, current)
                if on_saved is not None:
                    on_saved(connection, normalized)
                return normalized

            begin_immediate(connection)
            existing_rows = repository.station_rows()
            existing_names = {str(row["station_name"]) for row in existing_rows}
            all_existing_names = {
                str(row["station_name"]) for row in repository.all_station_rows()
            }
            previous_active = repository.active_station_name()
            previous_active_business = (
                self._business_for_station(repository, previous_active, current)
                if previous_active in existing_names
                else validate_business_settings({})
            )
            target = normalized["active_station"]
            for index, name in enumerate(normalized["stations"]):
                station = repository.ensure_station(name, index, current)
                if name not in all_existing_names and name != target:
                    self._write_business_version(
                        repository, int(station["id"]), previous_active_business, current, current
                    )

            target_row = repository.station(target)
            if target_row is None:
                raise RuntimeError("当前站点目录写入后无法读取。")
            target_id = int(target_row["id"])
            target_current_version = repository.effective_version(target_id, current)
            target_current = self._business_from_version(repository, target_current_version)
            selection_only = (
                target != previous_active
                and target_current_version is not None
                and business == previous_active_business
            )
            business_changed = business != target_current
            if target_current_version is None:
                if effect > current:
                    self._write_business_version(repository, target_id, previous_active_business, _EARLIEST_EFFECTIVE_AT, current)
                self._write_business_version(
                    repository, target_id, business, effect, current, allow_same_second=effective_at is None
                )
                business_changed = business != previous_active_business
            elif not selection_only and business_changed:
                self._write_business_version(
                    repository, target_id, business, effect, current, allow_same_second=effective_at is None
                )

            repository.set_active_station(target_id, current)
            # Preserve compatibility with old full JSON clients while avoiding
            # the former ON DELETE CASCADE loss of configuration history.  A
            # later save that re-adds this name restores the same station row
            # and all of its immutable versions.
            for name in existing_names - set(normalized["stations"]):
                repository.retire_station(name, current)

            if business_changed and not selection_only and effect <= current:
                # The legacy full-settings API historically invalidated all
                # generated reports. Preserve that conservative compatibility
                # behavior even though only one station receives a new version.
                repository.mark_reports_for_regeneration()
                repository.bump_lifecycle_revision()

            settings = self._compatibility_settings(repository, self._lookup_now())
            if on_saved is not None:
                on_saved(connection, settings)
            return settings


    def snapshot(self, station_name: str | None = None) -> dict[str, Any]:
        """Read the configuration and its CAS revision in one SQLite snapshot."""
        with self.connection_factory() as connection:
            begin_read(connection)
            repository = StationSettingsRepository(connection)
            return self._snapshot_in_connection(repository, station_name)

    def _snapshot_in_connection(self, repository: StationSettingsRepository, station_name: str | None) -> dict[str, Any]:
        settings = self._compatibility_settings(repository, self._lookup_now())
        if station_name:
            if station_name not in settings["stations"]:
                raise ValueError("站点不存在或已停用，请刷新页面。")
            settings.update(self._business_for_station(repository, station_name, self._lookup_now()))
            settings["active_station"] = station_name
        return {"settings": settings, "revision": repository.revision()}

    def mutate_configuration(
        self, action: str, station_name: str, expected_revision: int,
        payload: dict[str, Any] | None = None,
        response_station: str | None = None,
    ) -> dict[str, Any]:
        """CAS-protected HTTP writes; directory changes are explicit operations."""
        from .station_data_query_service import StationDataQueryRepository
        from .operation_log_repository import OperationLogRepository
        current = self._now()
        name = str(station_name or "").strip()
        if not name:
            raise ValueError("站点名称不能为空。")
        with self.connection_factory() as connection:
            repository = StationSettingsRepository(connection)
            repository.enable_foreign_keys()
            begin_immediate(connection)
            revision = repository.revision()
            if revision != expected_revision:
                raise ConfigurationConflict(revision)
            before = self._compatibility_settings(repository, self._lookup_now())
            station = repository.station(name)
            if action == "add":
                if station is not None and not station["retired_at"]:
                    raise ValueError("站点已存在。")
                station = repository.ensure_station(name, len(before["stations"]), current)
                if repository.effective_version(int(station["id"]), self._lookup_now()) is None:
                    self._write_business_version(repository, int(station["id"]),
                        {key: before[key] for key in BUSINESS_SETTING_KEYS}, current, current)
            else:
                if station is None or station["retired_at"]:
                    raise ValueError("站点不存在或已停用。")
                if action == "delete":
                    if name == before["active_station"]:
                        raise ValueError("当前站点不可删除，请先切换到其他站点。")
                    if len(before["stations"]) <= 1:
                        raise ValueError("至少保留一个站点。")
                    if StationDataQueryRepository(connection).has_data(name):
                        raise ValueError("该站点已有业务日数据，不能删除。")
                    repository.delete_station(name)
                elif action == "activate":
                    repository.set_active_station(int(station["id"]), current)
                elif action == "save":
                    incoming = dict(payload or {})
                    if ("stations" in incoming and incoming["stations"] != before["stations"]) or ("active_station" in incoming and incoming["active_station"] != name):
                        raise ValueError("请通过站点目录或站点切换接口修改站点。")
                    business = validate_business_settings(incoming)
                    old = self._business_for_station(repository, name, self._lookup_now())
                    if business != old:
                        self._write_business_version(repository, int(station["id"]), business, current, current, allow_same_second=True)
                        repository.mark_reports_for_regeneration(name)
                        repository.bump_lifecycle_revision()
                else:
                    raise ValueError("不支持的配置操作。")
            detail = {"schema": "station-configuration-audit/v2", "action": action, "station": name,
                      "previous_revision": revision, "revision": repository.revision()}
            log_action = "station_configuration_" + action
            changed = repository.revision() != revision
            if action == "save":
                changes = business_setting_changes(old, business)
                categories = []
                if "business_day_boundary" in changes:
                    categories.append("business_day_boundary")
                if any(key.startswith("payment_mapping.") for key in changes):
                    categories.append("payment_mapping")
                if any(key != "business_day_boundary" and not key.startswith("payment_mapping.") for key in changes):
                    categories.append("other_business_settings")
                detail.update({"schema": "station-settings-audit/v1", "changes": changes, "categories": categories})
                log_action = "station_settings_saved"
            elif action == "activate":
                detail.update({"schema": "station-switch-audit/v1", "from_station": before["active_station"], "to_station": name})
                log_action = "station_switched"
            else:
                detail.update({"schema": "station-directory-audit/v1", "added": [name] if action == "add" else [], "removed": [name] if action == "delete" else []})
                log_action = "station_directory_changed"
            if changed:
                OperationLogRepository(connection).add(log_action,
                    json.dumps(detail, ensure_ascii=False, sort_keys=True), "info", current)
            selected = name if action == "activate" else response_station
            if selected == name and action == "delete":
                selected = None
            return self._snapshot_in_connection(repository, selected)
