"""Revisioned operational configuration; repositories never own transactions."""
import json


SCHEMA = '''
CREATE TABLE IF NOT EXISTS monthly_targets (
 station_name TEXT NOT NULL, month TEXT NOT NULL, payload_json TEXT NOT NULL,
 revision INTEGER NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(station_name, month)
);
CREATE TABLE IF NOT EXISTS crew_mappings (
 station_name TEXT NOT NULL, mapping_id TEXT NOT NULL, attendant TEXT NOT NULL,
 crew TEXT NOT NULL, start_date TEXT NOT NULL, end_date TEXT,
 revision INTEGER NOT NULL, updated_at TEXT NOT NULL,
 PRIMARY KEY(station_name, mapping_id)
);
CREATE INDEX IF NOT EXISTS crew_effective_interval ON crew_mappings(station_name, attendant, start_date, end_date);
'''


class AnalysisConfigurationRepository:
    def __init__(self, connection):
        self.connection = connection

    def install(self):
        self.connection.executescript(SCHEMA)
        tables = {row[0] for row in self.connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if {'lifecycle_revision', 'report_batches'} <= tables:
            for table in ('monthly_targets', 'crew_mappings'):
                for event in ('INSERT', 'UPDATE', 'DELETE'):
                    ref = 'OLD' if event == 'DELETE' else 'NEW'
                    self.connection.execute(f'''CREATE TRIGGER IF NOT EXISTS lifecycle_{table}_{event.lower()}
                        AFTER {event} ON {table} BEGIN
                        UPDATE lifecycle_revision SET revision=revision+1 WHERE id=1;
                        UPDATE report_batches SET needs_regeneration=1 WHERE station_name={ref}.station_name;
                        END''')

    def target(self, station, month):
        row = self.connection.execute('SELECT * FROM monthly_targets WHERE station_name=? AND month=?', (station, month)).fetchone()
        return {'data': json.loads(row['payload_json']), 'revision': row['revision'], 'updated_at': row['updated_at']} if row else {'data': None, 'revision': 0, 'updated_at': ''}

    def save_target(self, station, month, data, revision, now):
        self.connection.execute('''INSERT INTO monthly_targets VALUES (?,?,?,?,?)
            ON CONFLICT(station_name,month) DO UPDATE SET payload_json=excluded.payload_json,
            revision=excluded.revision,updated_at=excluded.updated_at''', (station, month, json.dumps(data), revision, now))

    def mappings(self, station, cutoff=None):
        return [dict(row) for row in self.connection.execute('''SELECT * FROM crew_mappings
            WHERE station_name=? AND (? IS NULL OR start_date<=?) ORDER BY attendant,start_date,mapping_id''', (station, cutoff, cutoff))]

    def mapping(self, station, mapping_id):
        row = self.connection.execute('SELECT * FROM crew_mappings WHERE station_name=? AND mapping_id=?', (station, mapping_id)).fetchone()
        return dict(row) if row else None

    def save_mapping(self, station, mapping_id, data, revision, now):
        self.connection.execute('''INSERT INTO crew_mappings VALUES (?,?,?,?,?,?,?,?)
            ON CONFLICT(station_name,mapping_id) DO UPDATE SET attendant=excluded.attendant,crew=excluded.crew,
            start_date=excluded.start_date,end_date=excluded.end_date,revision=excluded.revision,updated_at=excluded.updated_at''',
            (station, mapping_id, data['attendant'], data['crew'], data['start_date'], data['end_date'], revision, now))
