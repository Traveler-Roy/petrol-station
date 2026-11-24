from __future__ import annotations

import json
import re
import sqlite3
from typing import Any, Callable, Iterable

from .database import connect, now_text
from .customer_identity_repository import CustomerIdentityRepository, identity_text
from .order_status import is_effective_fuel_payload, ORDER_STATUS_RULE_VERSION


class CustomerMetricsRepository:
    """Customer intelligence SQL operations. The application service owns transactions."""

    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection

    def source_signature(self, station_name: str) -> str:
        row = self.connection.execute(
            """
            SELECT COUNT(*) AS count, COALESCE(MAX(r.id), 0) AS max_id,
                   COALESCE(MAX(d.updated_at), '') AS latest_day_update
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ?
            """,
            (station_name,),
        ).fetchone()
        lifecycle = 0
        if self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='lifecycle_revision'").fetchone():
            lifecycle = self.connection.execute("SELECT revision FROM lifecycle_revision WHERE id=1").fetchone()[0]
        return f"identity-v3:{ORDER_STATUS_RULE_VERSION}:{lifecycle}:{int(row['count'])}:{int(row['max_id'])}:{str(row['latest_day_update'])}"

    def delete_metrics(self, station_name: str, business_dates: list[str]) -> None:
        if business_dates:
            placeholders = ",".join("?" for _ in business_dates)
            self.connection.execute(
                f"DELETE FROM customer_daily_metrics_v2 WHERE station_name = ? AND business_date IN ({placeholders})",
                (station_name, *business_dates),
            )
            return
        self.connection.execute("DELETE FROM customer_daily_metrics_v2 WHERE station_name = ?", (station_name,))

    def fuel_orders(self, station_name: str, business_dates: list[str]) -> list[sqlite3.Row]:
        if business_dates:
            placeholders = ",".join("?" for _ in business_dates)
            return self.connection.execute(
                f"""
                SELECT d.business_date, r.payment_time, r.payload_json
                FROM order_records r
                JOIN business_days d ON d.id = r.business_day_id
                WHERE d.station_name = ? AND r.order_type = 'fuel'
                  AND d.business_date IN ({placeholders})
                ORDER BY d.business_date, r.id
                """,
                (station_name, *business_dates),
            ).fetchall()
        return self.connection.execute(
            """
            SELECT d.business_date, r.payment_time, r.payload_json
            FROM order_records r
            JOIN business_days d ON d.id = r.business_day_id
            WHERE d.station_name = ? AND r.order_type = 'fuel'
            ORDER BY d.business_date, r.id
            """,
            (station_name,),
        ).fetchall()

    def add_metrics(self, records: list[tuple[Any, ...]]) -> None:
        if not records:
            return
        self.connection.executemany(
            """
            INSERT INTO customer_daily_metrics_v2(
                station_name, business_date, customer_key, customer_id, order_count, paid_amount,
                volume_liters, max_order_amount, first_payment_time, last_payment_time,
                latest_phone, latest_card, latest_plate
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            records,
        )

    def state_signature(self, station_name: str) -> str | None:
        row = self.connection.execute(
            "SELECT source_signature FROM customer_intelligence_state WHERE station_name = ?",
            (station_name,),
        ).fetchone()
        return str(row["source_signature"]) if row else None

    def save_state(self, station_name: str, source_signature: str, updated_at: str) -> None:
        self.connection.execute(
            """
            INSERT INTO customer_intelligence_state(station_name, source_signature, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(station_name) DO UPDATE SET
                source_signature = excluded.source_signature, updated_at = excluded.updated_at
            """,
            (station_name, source_signature, updated_at),
        )

    def list_metrics(self, station_name: str, cutoff: str | None) -> list[dict[str, Any]]:
        sql = ("SELECT m.*, i.manually_excluded, i.exclusion_reason, i.suspected_platform, i.platform_reason, i.identity_verified "
               "FROM customer_daily_metrics_v2 m JOIN customer_identities i ON i.customer_key = m.customer_key "
               "WHERE m.station_name = ?")
        params: list[Any] = [station_name]
        if cutoff:
            sql += " AND m.business_date <= ?"
            params.append(cutoff)
        sql += " ORDER BY m.business_date, m.customer_key"
        rows = [dict(row) for row in self.connection.execute(sql, params).fetchall()]
        identity_rows = self.connection.execute(
            'SELECT DISTINCT i.customer_key, i.phone, i.customer_id FROM customer_identities i '
            'JOIN customer_identity_observations o ON o.customer_key = i.customer_key '
            'WHERE o.station_name = ? AND (? IS NULL OR o.business_date <= ?)',
            (station_name, cutoff, cutoff)).fetchall()
        phones, numbers = {}, {}
        for identity in identity_rows:
            phones.setdefault(identity['phone'], set()).add(identity['customer_key'])
            numbers.setdefault(identity['customer_id'], set()).add(identity['customer_key'])
        for row in rows:
            ambiguous = len(phones.get(row['latest_phone'], set())) > 1 or len(numbers.get(row['customer_id'], set())) > 1
            row['identity_status'] = 'pending_review' if ambiguous and not row['identity_verified'] else 'identified'
        return rows


class CustomerMetricsStaleError(RuntimeError):
    pass


class CustomerMetricsService:
    """Build and query the compact customer facts used by analytics."""

    def __init__(
        self,
        connection_factory: Callable[[], sqlite3.Connection] | None = None,
        now: Callable[[], str] | None = None,
    ):
        self.connection_factory = connection_factory or connect
        self.now = now or now_text
        self.is_effective_fuel_payload = is_effective_fuel_payload

    @staticmethod
    def _token(value: Any) -> str:
        if value is None:
            return ""
        text = re.sub(r"\.0$", "", str(value).strip())
        return "" if text in {"", "-", "nan", "NaN", "None", "0", "0.0"} else text

    @staticmethod
    def _number(value: Any) -> float:
        try:
            return 0.0 if value in (None, "") else float(value)
        except (TypeError, ValueError):
            return 0.0

    @staticmethod
    def _dates(business_dates: Iterable[str] | None) -> list[str]:
        return sorted({str(value) for value in business_dates or [] if str(value)})

    def refresh_in_connection(
        self,
        connection: sqlite3.Connection,
        station_name: str,
        business_dates: Iterable[str] | None = None,
    ) -> None:
        """Refresh affected facts without committing the caller's transaction."""
        dates = self._dates(business_dates)
        repository = CustomerMetricsRepository(connection)
        identities = CustomerIdentityRepository(connection)
        identities.sync_orders(station_name)
        repository.delete_metrics(station_name, dates)

        metrics: dict[tuple[str, str], dict[str, Any]] = {}
        for row in repository.fuel_orders(station_name, dates):
            try:
                payload = json.loads(str(row["payload_json"]))
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            if not isinstance(payload, dict) or not self.is_effective_fuel_payload(payload):
                continue
            customer_id = identity_text(payload.get("客户子编号"))
            phone = identity_text(payload.get("手机号"))
            customer_key = identities.ensure(station_name, phone, customer_id)
            if not customer_key:
                continue
            business_date = str(row["business_date"])
            item = metrics.setdefault(
                (business_date, customer_key),
                {
                    "customer_id": customer_id,
                    "orders": 0,
                    "paid": 0.0,
                    "volume": 0.0,
                    "max_order": 0.0,
                    "first_time": "",
                    "last_time": "",
                    "phone": phone,
                    "card": "",
                    "plate": "",
                },
            )
            paid = self._number(payload.get("实付金额"))
            payment_time = str(row["payment_time"] or payload.get("支付时间") or "")
            item["orders"] += 1
            item["paid"] += paid
            item["volume"] += self._number(payload.get("油量(升)"))
            item["max_order"] = max(item["max_order"], paid)
            if payment_time and (not item["first_time"] or payment_time < item["first_time"]):
                item["first_time"] = payment_time
            if payment_time and payment_time >= item["last_time"]:
                item["last_time"] = payment_time
                item["phone"] = phone
                item["card"] = self._token(payload.get("加油卡号")) or item["card"]
                item["plate"] = self._token(payload.get("客户车牌号")) or item["plate"]

        repository.add_metrics(
            [
                (
                    station_name,
                    business_date,
                    customer_key,
                    item["customer_id"],
                    item["orders"],
                    item["paid"],
                    item["volume"],
                    item["max_order"],
                    item["first_time"],
                    item["last_time"],
                    item["phone"],
                    item["card"],
                    item["plate"],
                )
                for (business_date, customer_key), item in metrics.items()
            ]
        )
        repository.save_state(station_name, repository.source_signature(station_name), self.now())

    def refresh(self, station_name: str, business_dates: Iterable[str] | None = None) -> None:
        with self.connection_factory() as connection:
            self.refresh_in_connection(connection, station_name, business_dates)

    def ensure_current(self, station_name: str) -> None:
        with self.connection_factory() as connection:
            self._ensure_current(connection, station_name)

    def _ensure_current(self, connection, station_name):
        repository = CustomerMetricsRepository(connection)
        if repository.state_signature(station_name) != repository.source_signature(station_name):
            self.refresh_in_connection(connection, station_name)

    def daily_metrics(self, station_name: str, cutoff: str | None = None, *, snapshot=False) -> list[dict[str, Any]]:
        with self.connection_factory() as connection:
            repository = CustomerMetricsRepository(connection)
            stale = repository.state_signature(station_name) != repository.source_signature(station_name)
            if stale:
                if snapshot:
                    raise CustomerMetricsStaleError('客户指标与当前读取快照不同步。')
                self.refresh_in_connection(connection, station_name)
            return repository.list_metrics(station_name, cutoff)
