"""SQL storage for station targets and effective-dated team membership."""
from __future__ import annotations

import json

OPERATING_ANALYSIS_SCHEMA = """
CREATE TABLE IF NOT EXISTS monthly_operating_targets (
    station_name TEXT NOT NULL,
    month TEXT NOT NULL,
    sales_settlement_target TEXT,
    net_liters_target TEXT,
    source TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    PRIMARY KEY(station_name, month)
);
CREATE TABLE IF NOT EXISTS attendant_team_mappings (
    mapping_key TEXT PRIMARY KEY,
    station_name TEXT NOT NULL,
    attendant TEXT NOT NULL,
    team_name TEXT NOT NULL,
    effective_from TEXT NOT NULL,
    effective_to TEXT,
    source TEXT NOT NULL,
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS attendant_team_effective
ON attendant_team_mappings(station_name, attendant, effective_from);
"""


class OperatingAnalysisSchemaRepository:
    def __init__(self, connection):
        self.connection = connection

    def install(self):
        connection = self.connection
        connection.executescript(OPERATING_ANALYSIS_SCHEMA)
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {'lifecycle_revision', 'report_batches'} <= tables:
            for table in ('monthly_operating_targets', 'attendant_team_mappings'):
                for event in ('INSERT', 'UPDATE', 'DELETE'):
                    refs = ('OLD', 'NEW') if event == 'UPDATE' else (('OLD',) if event == 'DELETE' else ('NEW',))
                    statements = ['UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1;']
                    for ref in refs:
                        statements.append(f'UPDATE report_batches SET needs_regeneration=1 WHERE station_name={ref}.station_name;')
                    connection.execute(f"CREATE TRIGGER IF NOT EXISTS lifecycle_{table}_{event.lower()} AFTER {event} ON {table} BEGIN {' '.join(statements)} END")

def install_operating_analysis_schema(connection):
    """Called only by versioned database migration, never by a read/write service."""
    OperatingAnalysisSchemaRepository(connection).install()


class OperatingAnalysisRepository:
    def __init__(self, connection):
        self.connection = connection

    def target(self, station, month):
        row = self.connection.execute('SELECT * FROM monthly_operating_targets WHERE station_name=? AND month=?', (station, month)).fetchone()
        return dict(row) if row else None

    def save_target(self, station, month, data, revision, now):
        self.connection.execute('''INSERT INTO monthly_operating_targets VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(station_name,month) DO UPDATE SET sales_settlement_target=excluded.sales_settlement_target,
            net_liters_target=excluded.net_liters_target,source=excluded.source,revision=excluded.revision,updated_at=excluded.updated_at''',
            (station, month, data['sales_settlement_target'], data['net_liters_target'], data['source'], revision, now))

    def mappings(self, station):
        return [dict(row) for row in self.connection.execute('SELECT * FROM attendant_team_mappings WHERE station_name=? ORDER BY attendant,effective_from,mapping_key', (station,))]

    def mapping(self, station, key):
        row = self.connection.execute('SELECT * FROM attendant_team_mappings WHERE station_name=? AND mapping_key=?', (station,key)).fetchone()
        return dict(row) if row else None

    def save_mapping(self, station, key, data, revision, now):
        self.connection.execute('''INSERT INTO attendant_team_mappings VALUES (?,?,?,?,?,?,?,?,?)
            ON CONFLICT(mapping_key) DO UPDATE SET team_name=excluded.team_name,attendant=excluded.attendant,
            effective_from=excluded.effective_from,effective_to=excluded.effective_to,source=excluded.source,
            revision=excluded.revision,updated_at=excluded.updated_at''',
            (key, station, data['attendant'], data['team_name'], data['effective_from'], data['effective_to'], data['source'],revision,now))

    def days(self, station, dates):
        if not dates:
            return {}
        rows = self.connection.execute('SELECT id,business_date FROM business_days WHERE station_name=? AND business_date BETWEEN ? AND ?', (station,min(dates),max(dates)))
        wanted = set(dates)
        return {row['business_date']:row['id'] for row in rows if row['business_date'] in wanted}

    def orders(self, station, dates):
        if not dates:
            return []
        rows = self.connection.execute('''SELECT r.id,r.order_type,r.order_no,r.payload_json,d.business_date
            FROM order_records r JOIN business_days d ON d.id=r.business_day_id
            WHERE d.station_name=? AND d.business_date BETWEEN ? AND ? ORDER BY d.business_date,r.id''',
            (station,min(dates),max(dates)))
        wanted = set(dates)
        return [{**dict(row),'payload':json.loads(row['payload_json'])} for row in rows if row['business_date'] in wanted]

    def source_revision(self):
        return int(self.connection.execute('SELECT revision FROM lifecycle_revision WHERE id=1').fetchone()[0])
