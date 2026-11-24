"""Retain the legacy history-protection table in its original migration."""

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
