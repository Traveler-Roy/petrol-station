def add_mutation_schema(connection):
    connection.executescript("""
        CREATE TABLE IF NOT EXISTS object_revisions(
            station_name TEXT NOT NULL, business_date TEXT NOT NULL,
            object_key TEXT NOT NULL, revision INTEGER NOT NULL,
            updated_at TEXT NOT NULL DEFAULT '', UNIQUE(station_name,business_date,object_key));
        CREATE TABLE IF NOT EXISTS business_fact_revisions(
            id INTEGER PRIMARY KEY, station_name TEXT NOT NULL,
            business_date TEXT NOT NULL, object_type TEXT NOT NULL,
            object_key TEXT NOT NULL, revision INTEGER NOT NULL,
            action TEXT NOT NULL, source_id TEXT NOT NULL,
            payload_json TEXT NOT NULL, actor TEXT NOT NULL,
            reason TEXT NOT NULL, created_at TEXT NOT NULL);
    """)
