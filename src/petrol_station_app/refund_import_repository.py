"""Unresolved refund evidence stays separate from dated financial events."""
from __future__ import annotations

import json

from .store_line_identity import order_record_key, identity_text

PENDING_REFUND_SCHEMA = """
CREATE TABLE IF NOT EXISTS pending_refund_evidence (
 evidence_key TEXT PRIMARY KEY,
 station_name TEXT NOT NULL,
 order_type TEXT NOT NULL,
 order_no TEXT NOT NULL,
 source TEXT NOT NULL,
 payload_json TEXT NOT NULL,
 missing_json TEXT NOT NULL,
 resolved_event_key TEXT,
 revision INTEGER NOT NULL DEFAULT 1,
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pending_refund_station ON pending_refund_evidence(station_name,resolved_event_key);
"""


def install_pending_refund_schema(connection):
    PendingRefundSchemaRepository(connection).install()


class PendingRefundSchemaRepository:
    def __init__(self, connection):
        self.connection = connection

    def install(self):
        connection = self.connection
        connection.executescript(PENDING_REFUND_SCHEMA)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {'lifecycle_revision', 'report_batches'} <= tables:
            for event in ('INSERT', 'UPDATE', 'DELETE'):
                ref = 'OLD' if event == 'DELETE' else 'NEW'
                connection.execute(f'''CREATE TRIGGER IF NOT EXISTS lifecycle_pending_refund_{event.lower()}
                    AFTER {event} ON pending_refund_evidence BEGIN
                    UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1;
                    UPDATE report_batches SET needs_regeneration=1 WHERE station_name={ref}.station_name;
                    END''')


class RefundImportRepository:
    def __init__(self, connection):
        self.connection = connection

    def original(self, station, order_type, order_no):
        rows = self.connection.execute('''SELECT r.*,d.business_date FROM order_records r
            JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=?
            AND r.order_type=? AND r.order_no=? ORDER BY r.id''', (station,order_type,order_no)).fetchall()
        if order_type == 'store' and not rows:
            # Legacy store rows used the raw order number. Derive the same item
            # key from their unchanged payload, so no historical rewrite is needed.
            candidates = self.connection.execute('''SELECT r.*,d.business_date FROM order_records r
                JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=?
                AND r.order_type='store' ORDER BY r.id''', (station,)).fetchall()
            rows = [row for row in candidates if
                order_record_key('store',json.loads(row['payload_json'])) == order_no or
                identity_text(json.loads(row['payload_json']).get('订单号')) == order_no]
        return dict(rows[0]) if len(rows) == 1 else None

    def remember(self, key, station, order_type, order_no, source, payload, missing, now):
        self.connection.execute('''INSERT OR IGNORE INTO pending_refund_evidence
            (evidence_key,station_name,order_type,order_no,source,payload_json,missing_json,created_at)
            VALUES (?,?,?,?,?,?,?,?)''',
            (key,station,order_type,order_no,source,json.dumps(payload,ensure_ascii=False),json.dumps(missing,ensure_ascii=False),now))

    def pending(self, station):
        return [{**dict(row),'payload':json.loads(row['payload_json']),'missing_items':json.loads(row['missing_json'])}
                for row in self.connection.execute('''SELECT * FROM pending_refund_evidence
                    WHERE station_name=? AND resolved_event_key IS NULL ORDER BY created_at,evidence_key''',(station,))]

    def resolve(self, station, key, event_key):
        self.connection.execute('''UPDATE pending_refund_evidence SET resolved_event_key=?,revision=revision+1
            WHERE station_name=? AND evidence_key=? AND resolved_event_key IS NULL''',(event_key,station,key))

    def evidence(self, station, key):
        row = self.connection.execute('SELECT * FROM pending_refund_evidence WHERE station_name=? AND evidence_key=?',(station,key)).fetchone()
        return dict(row) if row else None
