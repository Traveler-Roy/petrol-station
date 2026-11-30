"""Immutable source orders remain separate from confirmed financial documents."""
from __future__ import annotations

import hashlib
import json


FINANCIAL_SCHEMA = """
CREATE TABLE IF NOT EXISTS financial_day_facts (
    business_day_id INTEGER PRIMARY KEY REFERENCES business_days(id),
    payload_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlement_channels (
    station_name TEXT NOT NULL,
    channel_id TEXT NOT NULL,
    label TEXT NOT NULL,
    kind TEXT NOT NULL CHECK(kind IN ('receipt','member','other')),
    display_order INTEGER NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    keywords_json TEXT NOT NULL,
    revision INTEGER NOT NULL,
    PRIMARY KEY(station_name, channel_id)
);
CREATE TABLE IF NOT EXISTS refund_events (
    event_key TEXT PRIMARY KEY,
    station_name TEXT NOT NULL,
    business_day_id INTEGER NOT NULL REFERENCES business_days(id),
    source TEXT NOT NULL,
    source_event_id TEXT,
    original_order_record_id INTEGER REFERENCES order_records(id) ON DELETE RESTRICT,
    refunded_at TEXT,
    amount TEXT,
    channel_id TEXT,
    original_fact_source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL CHECK(status IN ('pending_confirmation','confirmed')),
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS refund_source_identity
ON refund_events(station_name, source, source_event_id) WHERE source_event_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS refunds_business_day ON refund_events(business_day_id);
"""


class FinancialSchemaRepository:
    def __init__(self, connection):
        self.connection = connection

    def install(self):
        connection = self.connection
        connection.executescript(FINANCIAL_SCHEMA)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        # Normal startup supplies these tables; minimal migration fixtures may not.
        if {'lifecycle_revision', 'report_batches'} <= tables:
            for table in ('financial_day_facts', 'refund_events', 'settlement_channels'):
                for event in ('INSERT', 'UPDATE', 'DELETE'):
                    references = ('OLD', 'NEW') if event == 'UPDATE' else (('OLD',) if event == 'DELETE' else ('NEW',))
                    statements = ['UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1;']
                    for ref in references:
                        if table == 'settlement_channels':
                            predicate = f'station_name={ref}.station_name'
                        else:
                            predicate = (f'station_name=(SELECT station_name FROM business_days WHERE id={ref}.business_day_id) '
                                         f'AND business_date >= (SELECT business_date FROM business_days WHERE id={ref}.business_day_id)')
                        statements.append(f'UPDATE report_batches SET needs_regeneration=1 WHERE {predicate};')
                    connection.execute(f"CREATE TRIGGER IF NOT EXISTS lifecycle_{table}_{event.lower()} AFTER {event} ON {table} BEGIN {' '.join(statements)} END")
        if 'station_payment_mappings' not in tables:
            return
        mappings = connection.execute('''SELECT s.station_name, m.source_keyword, m.payment_method
            FROM station_payment_mappings m JOIN station_config_versions v ON v.id=m.config_version_id
            JOIN stations s ON s.id=v.station_id ORDER BY v.version_no''').fetchall()
        values = {}
        for station, keyword, label in mappings:
            values.setdefault((station, label), set()).add(keyword)
        for station, label in values:
            channel_id = 'legacy-' + hashlib.sha256(label.encode('utf-8')).hexdigest()[:20]
            kind = 'member' if label in ('会员卡', '本站会员卡消费', '会员卡消费') else 'receipt'
            connection.execute('INSERT OR IGNORE INTO settlement_channels VALUES (?,?,?,?,?,1,?,0)',
                               (station, channel_id, label, kind, 0, json.dumps(sorted(values[(station,label)]), ensure_ascii=False)))
        if 'stations' in tables:
            for row in connection.execute('SELECT station_name FROM stations').fetchall():
                connection.execute('INSERT OR IGNORE INTO settlement_channels VALUES (?,\'other\',\'其他／待核对\',\'other\',999,1,\'[]\',0)', (row[0],))


def install_financial_schema(connection):
    FinancialSchemaRepository(connection).install()


class FinancialFactRepository:
    def __init__(self, connection):
        self.connection = connection

    def day(self, station, day):
        row = self.connection.execute('SELECT id FROM business_days WHERE station_name=? AND business_date=?', (station,day)).fetchone()
        return int(row['id']) if row else None

    def seed_station_channels(self, station_id, payment_mapping):
        if not self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='settlement_channels'").fetchone():
            return
        station = self.connection.execute('SELECT station_name FROM stations WHERE id=?',(station_id,)).fetchone()[0]
        if self.connection.execute('SELECT 1 FROM settlement_channels WHERE station_name=? LIMIT 1',(station,)).fetchone():
            return
        grouped = {}
        for keyword,label in payment_mapping.items():
            grouped.setdefault(label,[]).append(keyword)
        for position,(label,keywords) in enumerate(grouped.items()):
            channel_id = 'legacy-' + hashlib.sha256(label.encode('utf-8')).hexdigest()[:20]
            kind = 'member' if label in ('会员卡','本站会员卡消费','会员卡消费') else 'other' if '其他' in label else 'receipt'
            self.save_channel(station,channel_id,{'label':label,'kind':kind,'active':True,'display_order':position,'keywords':keywords},0)
        self.save_channel(station,'other',{'label':'其他／待核对','kind':'other','active':True,'display_order':999,'keywords':[]},0)

    def facts(self, day_id):
        row = self.connection.execute('SELECT payload_json,revision,updated_at FROM financial_day_facts WHERE business_day_id=?', (day_id,)).fetchone()
        if row:
            return {'data':json.loads(row['payload_json']), 'revision':row['revision'], 'updated_at':row['updated_at']}
        deleted = self.connection.execute('''SELECT v.revision,v.updated_at FROM object_revisions v
            JOIN business_days d ON d.station_name=v.station_name AND d.business_date=v.business_date
            WHERE d.id=? AND v.object_key='financial_facts' ''', (day_id,)).fetchone()
        return {'data':None, 'revision':deleted['revision'] if deleted else 0,
                'updated_at':deleted['updated_at'] if deleted else ''}

    def order_source_rows(self, day_id):
        return self.connection.execute('''SELECT r.id,r.import_batch_id,b.file_hash,r.payload_json
            FROM order_records r JOIN order_import_batches b ON b.id=r.import_batch_id
            WHERE r.business_day_id=? ORDER BY r.id''', (day_id,))

    def confirmed_order_ids(self, day_id, expected_hash):
        """Verify the old source as an unchanged prefix after append-only imports.

        Order IDs determine source-hash order; imported additions get later IDs.
        Hash every field used by source_bindings, including recharge rows and
        batch provenance. No prefix is trusted unless its complete hash matches.
        Incremental hashing keeps recovery linear in source size.
        """
        digest = hashlib.sha256(b'[')
        identifiers = set()
        for row in self.order_source_rows(day_id):
            if identifiers:
                digest.update(b',')
            digest.update(json.dumps(dict(row), ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode('utf-8'))
            identifiers.add(row['id'])
            complete = digest.copy()
            complete.update(b']')
            if complete.hexdigest() == expected_hash:
                return identifiers
        return set()

    def source_bindings(self, day_id):
        records = [dict(row) for row in self.order_source_rows(day_id)]
        # Bind the actual persisted before-values, including controlled edits;
        # names and aggregate/average prices are never used as identities.
        order_hash=hashlib.sha256(json.dumps(records,ensure_ascii=False,sort_keys=True,
            separators=(',',':')).encode('utf-8')).hexdigest()
        shifts=[dict(row) for row in self.connection.execute(
            'SELECT id,file_hash FROM shift_report_imports WHERE business_day_id=? ORDER BY id',(day_id,))]
        result = {'order_facts_sha256':order_hash,'shift_sources':shifts}
        prices = self.connection.execute("SELECT payload_json FROM manual_supplements WHERE business_day_id=? AND category='daily_prices'", (day_id,)).fetchone()
        if prices:
            from .daily_prices import price_signature
            result['daily_prices_sha256'] = price_signature(json.loads(prices[0]))
        return result

    def save_facts(self, day_id, data, revision, now):
        self.connection.execute('''INSERT INTO financial_day_facts VALUES (?,?,?,?)
            ON CONFLICT(business_day_id) DO UPDATE SET payload_json=excluded.payload_json,revision=excluded.revision,updated_at=excluded.updated_at''',
            (day_id,json.dumps(data,ensure_ascii=False),revision,now))

    def channels(self, station):
        rows = self.connection.execute('SELECT * FROM settlement_channels WHERE station_name=? ORDER BY display_order,channel_id', (station,)).fetchall()
        return [{**dict(row), 'active':bool(row['active']), 'keywords':json.loads(row['keywords_json'])} for row in rows]

    def report_channels(self, station, day_id):
        from .source_payment_channels import source_channels
        return source_channels(self, day_id, self.channels(station))

    def save_channel(self, station, channel_id, data, revision):
        self.connection.execute('''INSERT INTO settlement_channels VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(station_name,channel_id) DO UPDATE SET label=excluded.label,kind=excluded.kind,
            display_order=excluded.display_order,active=excluded.active,keywords_json=excluded.keywords_json,revision=excluded.revision''',
            (station,channel_id,data['label'],data['kind'],data['display_order'],int(data['active']),json.dumps(data['keywords'],ensure_ascii=False),revision))

    def order_count(self, day_id):
        return self.connection.execute('SELECT COUNT(*) FROM order_records WHERE business_day_id=?', (day_id,)).fetchone()[0]

    def report_confirmation(self, day_id):
        row = self.connection.execute('''SELECT d.status,
            EXISTS(SELECT 1 FROM shift_report_imports s WHERE s.business_day_id=d.id) AS has_report,
            EXISTS(SELECT 1 FROM shift_sessions s WHERE s.business_day_id=d.id AND s.status='confirmed') AS saved_confirmed
            FROM business_days d WHERE d.id=?''', (day_id,)).fetchone()
        return dict(row) if row else {'status':'open','has_report':False,'saved_confirmed':False}

    def sales_orders(self, day_id):
        """Source order records, excluding recharge from sales composition."""
        return [{'id':row['id'], 'import_batch_id':row['import_batch_id'], 'order_type': row['order_type'], 'data': json.loads(row['payload_json'])} for row in self.connection.execute(
            "SELECT id,import_batch_id,order_type,payload_json FROM order_records WHERE business_day_id=? AND order_type IN ('fuel','store')", (day_id,))]

    def financial_history(self, station, day):
        return self.connection.execute("""SELECT id,revision,reason,payload_json FROM business_fact_revisions
            WHERE station_name=? AND business_date=? AND object_type='financial_facts'
            AND id > COALESCE((SELECT MAX(id) FROM business_fact_revisions
                WHERE station_name=? AND business_date=? AND object_type='business_day_reset'),0)
            ORDER BY id""", (station,day,station,day)).fetchall()

    def report_revision_markers(self, station, day):
        rows = self.connection.execute("""SELECT revision,payload_json FROM business_fact_revisions
            WHERE station_name=? AND business_date=? AND object_type='financial_facts'
            AND id > COALESCE((SELECT MAX(id) FROM business_fact_revisions
                WHERE station_name=? AND business_date=? AND object_type='business_day_reset'),0)
            ORDER BY id""", (station,day,station,day)).fetchall()
        result = {'sales':0, 'payment':0, 'handover':0}
        for row in rows:
            scope = json.loads(row['payload_json']).get('report_scope')
            for key in result:
                if scope not in result or key == scope:
                    result[key] = max(result[key], row['revision'])
        return result

    def channel_history_after(self, station, cursor):
        return self.connection.execute("""SELECT id,object_key,payload_json FROM business_fact_revisions
            WHERE station_name=? AND object_type='settlement_channel' AND id>? ORDER BY id DESC""",
            (station,cursor)).fetchall()

    def channel_revision_cursor(self, station):
        return self.connection.execute("""SELECT COALESCE(MAX(id),0) FROM business_fact_revisions
            WHERE station_name=? AND object_type='settlement_channel'""", (station,)).fetchone()[0]

    def fuel_orders(self, day_id):
        return [json.loads(row[0]) for row in self.connection.execute(
            "SELECT payload_json FROM order_records WHERE business_day_id=? AND order_type='fuel'", (day_id,))]

    def current_formal_batch(self, station, day):
        return self.connection.execute('''SELECT id, output_dir, source_revision FROM report_batches
            WHERE station_name=? AND business_date=? AND report_mode='formal'
              AND status='valid' AND needs_regeneration=0 ORDER BY id DESC LIMIT 1''', (station, day)).fetchone()

    def financial_days(self, station, cutoff):
        return [row[0] for row in self.connection.execute('''SELECT DISTINCT d.business_date
            FROM business_days d WHERE d.station_name=? AND d.business_date<=?
            AND (EXISTS(SELECT 1 FROM order_records r WHERE r.business_day_id=d.id)
                 OR EXISTS(SELECT 1 FROM financial_day_facts f WHERE f.business_day_id=d.id))
            ORDER BY d.business_date''', (station, cutoff))]

    def report_history_days(self, station, cutoff):
        """Include legacy/import-only report sources without widening analytics."""
        return [row[0] for row in self.connection.execute('''SELECT d.business_date
            FROM business_days d WHERE d.station_name=? AND d.business_date<=?
            AND (EXISTS(SELECT 1 FROM order_records r WHERE r.business_day_id=d.id)
                 OR EXISTS(SELECT 1 FROM financial_day_facts f WHERE f.business_day_id=d.id)
                 OR EXISTS(SELECT 1 FROM shift_report_imports s WHERE s.business_day_id=d.id)
                 OR EXISTS(SELECT 1 FROM manual_supplements m WHERE m.business_day_id=d.id
                           AND m.category IN ('classified_sales','price_detail')))
            ORDER BY d.business_date''', (station, cutoff))]

    def refunds(self, day_id):
        rows = self.connection.execute('''SELECT e.*, o.order_type AS original_order_type,
            o.payload_json AS original_order_payload
            FROM refund_events e LEFT JOIN order_records o ON o.id=e.original_order_record_id
            WHERE e.business_day_id=? ORDER BY e.event_key''', (day_id,))
        result = []
        for row in rows:
            record = dict(row)
            payload = record.pop('original_order_payload')
            # Python 3.8's Windows SQLite may be built without JSON1.
            record['original_order_no'] = json.loads(payload).get('订单号') if payload else None
            result.append(record)
        return result

    def recharge_order_ids(self, station, order_no):
        """Resolve an exact recharge identity without requiring SQLite JSON1.

        Two matches are sufficient to reject an ambiguous order number.
        Keep station/type filtering in SQL and stream the candidate payloads.
        """
        matches = []
        rows = self.connection.execute('''SELECT r.id,r.payload_json FROM order_records r
            JOIN business_days d ON d.id=r.business_day_id
            WHERE d.station_name=? AND r.order_type='recharge' ''', (station,))
        for row in rows:
            if json.loads(row['payload_json']).get('订单号') == order_no:
                matches.append(row['id'])
                if len(matches) == 2:
                    break
        return matches

    def refund(self, station, event_key):
        row = self.connection.execute('''SELECT r.*,d.business_date FROM refund_events r
            JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.event_key=?''', (station,event_key)).fetchone()
        return dict(row) if row else None

    def refund_by_source(self, station, source, source_event_id):
        return [dict(row) for row in self.connection.execute('''SELECT r.*,d.business_date FROM refund_events r
            JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.source=? AND r.source_event_id=?''', (station,source,source_event_id))]

    def order(self, station, record_id):
        row = self.connection.execute('''SELECT r.*,d.business_date FROM order_records r
            JOIN business_days d ON d.id=r.business_day_id WHERE d.station_name=? AND r.id=?''', (station,record_id)).fetchone()
        return dict(row) if row else None

    def save_refund(self, station, key, day_id, data, revision, now):
        self.connection.execute('''INSERT INTO refund_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(event_key) DO UPDATE SET business_day_id=excluded.business_day_id,source=excluded.source,
            source_event_id=excluded.source_event_id,original_order_record_id=excluded.original_order_record_id,
            refunded_at=excluded.refunded_at,amount=excluded.amount,channel_id=excluded.channel_id,original_fact_source=excluded.original_fact_source,status=excluded.status,
            revision=excluded.revision,updated_at=excluded.updated_at''',
            (key,station,day_id,data['source'],data['source_event_id'],data['original_order_record_id'],data['refunded_at'],data['amount'],data['channel_id'],data['original_fact_source'],data['status'],revision,now))

    def source_revision(self):
        return int(self.connection.execute('SELECT revision FROM lifecycle_revision WHERE id=1').fetchone()[0])
