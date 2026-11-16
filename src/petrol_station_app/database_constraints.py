"""SQLite constraint policy shared by runtime writes and migration audits.

Business connections retain legacy FK compatibility: historical report artifacts
may refer to removed sources and must remain readable. Do not silently repair or
cascade these records. Configuration writes enforce FK constraints; nested
writes validate their delta because SQLite ignores PRAGMA changes in a transaction.
"""
import contextlib
import sqlite3


CONFIGURATION_TABLES = (
    "application_preferences", "station_config_versions", "station_business_rules",
    "station_fuel_parameters", "station_gun_mappings", "station_tank_mappings", "station_payment_mappings",
)


def foreign_key_violations(connection, tables=None):
    """Structural identifiers only; do not include business payloads."""
    if tables is None:
        rows = connection.execute('PRAGMA foreign_key_check').fetchall()
    else:
        existing = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        rows = []
        for table in tables:
            if table in existing:
                quoted = '"' + table.replace('"', '""') + '"'
                rows.extend(connection.execute('PRAGMA foreign_key_check(' + quoted + ')').fetchall())
    return {tuple(str(value) for value in row) for row in rows}


def set_foreign_keys(connection, *, enabled):
    wanted = int(enabled)
    current = int(connection.execute('PRAGMA foreign_keys').fetchone()[0])
    if connection.in_transaction and current != wanted:
        raise RuntimeError('不能在事务内切换外键策略。')
    connection.execute('PRAGMA foreign_keys=' + str(wanted))
    if int(connection.execute('PRAGMA foreign_keys').fetchone()[0]) != wanted:
        raise RuntimeError('数据库外键策略未生效。')


@contextlib.contextmanager
def configuration_write_connection(connection_factory):
    """Never commit borrowed transactions or silently ignore constraint requests.

    Standalone writes retain immediate FK enforcement. In an existing transaction
    compare before/after violations; legacy violations survive, new ones reject
    the enclosing write. The connection context owns rollback on rejection.
    """
    with connection_factory() as connection:
        nested = connection.in_transaction
        if nested:
            baseline = foreign_key_violations(connection, CONFIGURATION_TABLES)
        else:
            set_foreign_keys(connection, enabled=True)
        yield connection
        if nested and foreign_key_violations(connection, CONFIGURATION_TABLES) - baseline:
            raise sqlite3.IntegrityError('配置写入产生新的外键违规，已拒绝本次事务。')
