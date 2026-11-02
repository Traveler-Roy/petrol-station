"""Clear active day inputs when its last imported source is removed.

The caller owns the source deletion transaction and its permission checks.
Audit history and invalidated report artifacts remain evidence only.
"""
from .revision_service import RevisionRepository


def clear_sourceless_days(connection, station, dates, revisions, reason):
    tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    cleared = []
    for day in sorted(set(dates)):
        row = connection.execute(
            'SELECT id FROM business_days WHERE station_name=? AND business_date=?',
            (station, day)).fetchone()
        if row is None:
            continue
        day_id = row[0]
        if any(connection.execute(f'SELECT 1 FROM {table} WHERE business_day_id=? LIMIT 1',
                                  (day_id,)).fetchone()
               for table in ('order_records', 'shift_report_imports') if table in tables):
            continue

        counts = {}
        # Keep revision numbers even though the values are physically removed.
        # Otherwise an old tab can recreate deleted data using revision zero,
        # or overwrite the first newly saved document using a reused revision.
        if 'object_revisions' in tables:
            from .manual_supplement_service import SUPPLEMENT_CATEGORIES
            keys = {r[0] for r in connection.execute(
                'SELECT object_key FROM object_revisions WHERE station_name=? AND business_date=?',
                (station, day))}
            keys |= {'shift', 'shift_report_confirmation', 'financial_facts'}
            keys |= {'supplement:' + category for category in SUPPLEMENT_CATEGORIES | {'daily_prices', 'daily_returns'}}
            if 'manual_supplements' in tables:
                keys |= {'supplement:' + r[0] for r in connection.execute(
                    'SELECT category FROM manual_supplements WHERE business_day_id=?', (day_id,))}
            if 'financial_day_facts' in tables:
                facts = connection.execute('SELECT revision FROM financial_day_facts WHERE business_day_id=?',
                                           (day_id,)).fetchone()
                if facts:
                    repository = RevisionRepository(connection)
                    previous = repository.object_revision(station, day, 'financial_facts')
                    repository.save_object_revision(station, day, 'financial_facts',
                                                    max(previous, facts[0]), revisions.now())
            for key in sorted(keys):
                revisions.bump_in_connection(connection, station, day, key)

        if 'shift_sessions' in tables:
            for table in ('shift_gun_readings', 'shift_tank_readings'):
                if table in tables:
                    counts[table] = connection.execute(
                        f'DELETE FROM {table} WHERE session_id IN '
                        '(SELECT id FROM shift_sessions WHERE business_day_id=?)', (day_id,)).rowcount
        for table in ('shift_sessions', 'manual_supplements', 'financial_day_facts', 'customer_references'):
            if table in tables:
                counts[table] = connection.execute(
                    f'DELETE FROM {table} WHERE business_day_id=?', (day_id,)).rowcount
        columns = {r[1] for r in connection.execute('PRAGMA table_info(business_days)')}
        mode = ", shift_report_mode='pending'" if 'shift_report_mode' in columns else ''
        connection.execute(f"UPDATE business_days SET status='open'{mode}, updated_at=? WHERE id=?",
                           (revisions.now(), day_id))
        revisions.append_fact_in_connection(connection, station, day, 'business_day_reset', 'daily',
            'cleared', {'removed_records': counts, 'after': None}, reason=reason)
        cleared.append(day)
    return cleared
