"""One local-system policy shared by every station in this database."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS history_protection (
    id INTEGER PRIMARY KEY CHECK(id=1),
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1)),
    revision INTEGER NOT NULL,
    updated_at TEXT NOT NULL,
    backup_path TEXT NOT NULL
);
INSERT OR IGNORE INTO history_protection VALUES (1,1,0,'','');
"""


class HistoryProtectionRepository:
    def __init__(self, connection):
        self.connection = connection

    def snapshot(self):
        # Minimal domain fixtures and pre-migration readers fail closed.
        if not self.connection.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_protection'").fetchone():
            return {'enabled': True, 'revision': 0, 'updated_at': '', 'backup_path': ''}
        row = self.connection.execute('SELECT enabled,revision,updated_at,backup_path FROM history_protection WHERE id=1').fetchone()
        return {'enabled': bool(row[0]), 'revision': row[1], 'updated_at': row[2], 'backup_path': row[3]}

    def save(self, enabled, revision, updated_at, backup_path):
        self.connection.execute('UPDATE history_protection SET enabled=?,revision=?,updated_at=?,backup_path=? WHERE id=1',
                                (int(enabled), revision, updated_at, backup_path))


def protection_snapshot(connection=None):
    if connection is not None:
        return HistoryProtectionRepository(connection).snapshot()
    from .database import connect
    with connect() as current:
        return HistoryProtectionRepository(current).snapshot()
