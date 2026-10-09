"""Durable customer identities; never normalize business identifiers numerically."""
from __future__ import annotations

import json
import sqlite3
from uuid import uuid4


IDENTITY_SCHEMA = """
CREATE TABLE IF NOT EXISTS customer_identities (
    customer_key TEXT PRIMARY KEY,
    station_name TEXT NOT NULL,
    phone TEXT NOT NULL CHECK(length(phone) > 0),
    customer_id TEXT NOT NULL CHECK(length(customer_id) > 0),
    manually_excluded INTEGER NOT NULL DEFAULT 0,
    exclusion_reason TEXT NOT NULL DEFAULT '',
    suspected_platform INTEGER NOT NULL DEFAULT 0,
    platform_reason TEXT NOT NULL DEFAULT '',
    revision INTEGER NOT NULL DEFAULT 0,
    identity_verified INTEGER NOT NULL DEFAULT 0,
    verification_reason TEXT NOT NULL DEFAULT '',
    UNIQUE(station_name, phone, customer_id)
);
CREATE INDEX IF NOT EXISTS idx_customer_identity_legacy
ON customer_identities(station_name, customer_id);
CREATE TABLE IF NOT EXISTS customer_identity_observations (
    order_record_id INTEGER PRIMARY KEY,
    station_name TEXT NOT NULL,
    business_date TEXT NOT NULL,
    customer_key TEXT NOT NULL REFERENCES customer_identities(customer_key)
);
CREATE INDEX IF NOT EXISTS idx_customer_identity_observation_date
ON customer_identity_observations(station_name, business_date, customer_key);
CREATE TABLE IF NOT EXISTS customer_daily_metrics_v2 (
    station_name TEXT NOT NULL,
    business_date TEXT NOT NULL,
    customer_key TEXT NOT NULL REFERENCES customer_identities(customer_key),
    customer_id TEXT NOT NULL,
    order_count INTEGER NOT NULL DEFAULT 0,
    paid_amount REAL NOT NULL DEFAULT 0,
    volume_liters REAL NOT NULL DEFAULT 0,
    max_order_amount REAL NOT NULL DEFAULT 0,
    first_payment_time TEXT NOT NULL DEFAULT '',
    last_payment_time TEXT NOT NULL DEFAULT '',
    latest_phone TEXT NOT NULL DEFAULT '',
    latest_card TEXT NOT NULL DEFAULT '',
    latest_plate TEXT NOT NULL DEFAULT '',
    PRIMARY KEY(station_name, business_date, customer_key)
);
CREATE TABLE IF NOT EXISTS customer_identity_revisions (
    id INTEGER PRIMARY KEY,
    station_name TEXT NOT NULL,
    object_type TEXT NOT NULL,
    object_id TEXT NOT NULL,
    revision INTEGER NOT NULL,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    reason TEXT NOT NULL CHECK(length(trim(reason)) > 0),
    created_at TEXT NOT NULL,
    UNIQUE(station_name, object_type, object_id, revision)
);
CREATE TABLE IF NOT EXISTS customer_identity_anomalies (
    order_record_id INTEGER PRIMARY KEY,
    station_name TEXT NOT NULL,
    phone TEXT NOT NULL,
    customer_id TEXT NOT NULL,
    reason TEXT NOT NULL
);
"""


def identity_text(value):
    return '' if value is None else str(value).strip()


class CustomerIdentityConflict(ValueError):
    status_code = 409

    def __init__(self, candidates):
        self.detail = {'code': 'ambiguous_customer_identity',
                       'message': '客户子编号对应多个身份，请明确选择。',
                       'candidates': candidates}
        super().__init__(self.detail['message'])


class CustomerIdentityRepository:
    def __init__(self, connection: sqlite3.Connection):
        self.connection = connection
        self._keys = {}

    def ensure(self, station_name, phone, customer_id):
        phone, customer_id = identity_text(phone), identity_text(customer_id)
        if not phone or not customer_id:
            return None
        identity = (station_name, phone, customer_id)
        if identity in self._keys:
            return self._keys[identity]
        self.connection.execute(
            'INSERT OR IGNORE INTO customer_identities(customer_key, station_name, phone, customer_id) '
            'VALUES (?, ?, ?, ?)', (uuid4().hex, station_name, phone, customer_id))
        customer_key = self.connection.execute(
            'SELECT customer_key FROM customer_identities '
            'WHERE station_name = ? AND phone = ? AND customer_id = ?',
            (station_name, phone, customer_id)).fetchone()[0]
        self._keys[identity] = customer_key
        return customer_key

    def resolve(self, station_name, identifier, cutoff=None):
        cutoff_filter = (' AND EXISTS(SELECT 1 FROM customer_identity_observations m '
                         'WHERE m.customer_key = customer_identities.customer_key AND m.business_date <= ?)') if cutoff else ''
        params = (station_name, identifier, cutoff) if cutoff else (station_name, identifier)
        cursor = self.connection.execute(
            'SELECT * FROM customer_identities WHERE station_name = ? AND customer_key = ?' + cutoff_filter,
            params)
        row = cursor.fetchone()
        if row:
            return dict(zip([c[0] for c in cursor.description], row))
        cursor = self.connection.execute(
            'SELECT * FROM customer_identities WHERE station_name = ? AND customer_id = ?' + cutoff_filter +
            ' ORDER BY customer_key', (station_name, identity_text(identifier), cutoff) if cutoff else (station_name, identity_text(identifier)))
        names = [c[0] for c in cursor.description]
        candidates = [dict(zip(names, row)) for row in cursor.fetchall()]
        if len(candidates) > 1:
            raise CustomerIdentityConflict(candidates)
        return candidates[0] if candidates else None

    def status(self, customer_key):
        row = self.connection.execute(
            'SELECT EXISTS(SELECT 1 FROM customer_identities b WHERE b.station_name = a.station_name '
            'AND b.customer_key != a.customer_key AND (b.phone = a.phone OR b.customer_id = a.customer_id)) '
            'FROM customer_identities a WHERE a.customer_key = ?', (customer_key,)).fetchone()
        return 'pending_review' if row and row[0] else 'identified' if row else 'missing'

    def sync_orders(self, station_name=None):
        tables = {r[0] for r in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {'order_records', 'business_days'} <= tables:
            return
        if station_name is None:
            self.connection.execute('DELETE FROM customer_identity_anomalies')
            self.connection.execute('DELETE FROM customer_identity_observations')
        else:
            self.connection.execute('DELETE FROM customer_identity_anomalies WHERE station_name = ?', (station_name,))
            self.connection.execute('DELETE FROM customer_identity_observations WHERE station_name = ?', (station_name,))
        sql = ('SELECT r.id, d.station_name, d.business_date, r.payload_json FROM order_records r '
               'JOIN business_days d ON d.id = r.business_day_id')
        params = ()
        if station_name is not None:
            sql += ' WHERE d.station_name = ?'
            params = (station_name,)
        for order_id, station, business_date, raw in self.connection.execute(sql, params):
            try:
                payload = json.loads(raw)
            except (TypeError, ValueError):
                payload = {}
            if not isinstance(payload, dict):
                payload = {}
            phone = identity_text(payload.get('手机号'))
            customer_id = identity_text(payload.get('客户子编号'))
            customer_key = self.ensure(station, phone, customer_id)
            if customer_key is None:
                self.connection.execute(
                    'INSERT OR REPLACE INTO customer_identity_anomalies VALUES (?, ?, ?, ?, ?)',
                    (order_id, station, phone, customer_id, 'missing_identity_fields'))
            else:
                self.connection.execute('INSERT INTO customer_identity_observations VALUES (?, ?, ?, ?)',
                                        (order_id, station, business_date, customer_key))

    def backfill(self):
        self.sync_orders()
        for record_id, station, customer_id in self.connection.execute(
            'SELECT id, station_name, customer_id FROM customer_followups WHERE customer_key IS NULL').fetchall():
            try:
                identity = self.resolve(station, customer_id)
            except CustomerIdentityConflict:
                identity = None
            if identity:
                self.connection.execute(
                    "UPDATE customer_followups SET customer_key = ?, identity_status = 'linked' WHERE id = ?",
                    (identity['customer_key'], record_id))


    def pending(self, station_name, query=''):
        return {
            'limit': 200,
            'all_identities': [dict(row) for row in self.connection.execute(
                'SELECT * FROM customer_identities WHERE station_name = ? '
                'AND (instr(customer_id, ?) > 0 OR instr(phone, ?) > 0) ORDER BY customer_id, phone LIMIT 200',
                (station_name, query, query))],
            'followups': [dict(row) for row in self.connection.execute(
                'SELECT * FROM customer_followups WHERE station_name = ? AND customer_key IS NULL ORDER BY id LIMIT 200',
                (station_name,))],
            'orders': [dict(row) for row in self.connection.execute(
                'SELECT * FROM customer_identity_anomalies WHERE station_name = ? ORDER BY order_record_id LIMIT 200',
                (station_name,))],
            'identities': [dict(row) for row in self.connection.execute(
                'SELECT a.* FROM customer_identities a WHERE a.station_name = ? AND EXISTS('
                'SELECT 1 FROM customer_identities b WHERE b.station_name = a.station_name '
                'AND b.customer_key != a.customer_key AND (b.phone = a.phone OR b.customer_id = a.customer_id))',
                (station_name,))],
        }

    def followup(self, station_name, followup_id):
        row = self.connection.execute(
            'SELECT * FROM customer_followups WHERE station_name = ? AND id = ?',
            (station_name, followup_id)).fetchone()
        return dict(row) if row else None

    def link_followup(self, station_name, followup_id, customer_key):
        self.connection.execute(
            "UPDATE customer_followups SET customer_key = ?, identity_status = 'linked', "
            'identity_revision = identity_revision + 1 WHERE id = ? AND station_name = ?',
            (customer_key, followup_id, station_name))
        return self.followup(station_name, followup_id)

    def record_revision(self, station_name, followup_id, revision, before, after, reason, created_at, object_type="followup"):
        self.connection.execute(
            'INSERT INTO customer_identity_revisions(station_name, object_type, object_id, revision, '
            'before_json, after_json, reason, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
            (station_name, object_type, str(followup_id), revision,
             json.dumps(before, ensure_ascii=False), json.dumps(after, ensure_ascii=False), reason, created_at))

    def update_flags(self, station_name, customer_key, manually_excluded, suspected_platform, reason, identity_verified=False):
        current = self.resolve(station_name, customer_key)
        exclusion_reason = (current['exclusion_reason'] if current['manually_excluded'] else reason) if manually_excluded else ''
        platform_reason = (current['platform_reason'] if current['suspected_platform'] else reason) if suspected_platform else ''
        verification_reason = (current['verification_reason'] if current['identity_verified'] else reason) if identity_verified else ''
        self.connection.execute(
            'UPDATE customer_identities SET manually_excluded = ?, exclusion_reason = ?, '
            'suspected_platform = ?, platform_reason = ?, identity_verified = ?, verification_reason = ?, revision = revision + 1 '
            'WHERE station_name = ? AND customer_key = ?',
            (int(manually_excluded), exclusion_reason, int(suspected_platform),
             platform_reason, int(identity_verified), verification_reason, station_name, customer_key))
        self.connection.execute('DELETE FROM customer_intelligence_state WHERE station_name = ?', (station_name,))
        # Invalidate all dependent date/cutoff caches, including historical comparisons.
        self.connection.execute('UPDATE lifecycle_revision SET revision = revision + 1 WHERE id = 1')
        return self.resolve(station_name, customer_key)
