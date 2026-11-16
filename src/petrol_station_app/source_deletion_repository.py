"""Active source cleanup SQL. Audit rows and transaction ownership stay outside."""


class SourceDeletionRepository:
    CHILD_TABLES = ('shift_gun_readings', 'shift_tank_readings')
    DAY_TABLES = ('shift_sessions', 'manual_supplements', 'financial_day_facts', 'customer_references')

    def __init__(self, connection):
        self.connection = connection
        self.tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def day_id(self, station, day):
        row = self.connection.execute(
            'SELECT id FROM business_days WHERE station_name=? AND business_date=?', (station, day)).fetchone()
        return row[0] if row else None

    def has_sources(self, day_id):
        return any(self.connection.execute(
            f'SELECT 1 FROM {table} WHERE business_day_id=? LIMIT 1', (day_id,)).fetchone()
            for table in ('order_records', 'shift_report_imports') if table in self.tables)

    def object_keys(self, station, day):
        return {r[0] for r in self.connection.execute(
            'SELECT object_key FROM object_revisions WHERE station_name=? AND business_date=?', (station, day))}

    def supplement_keys(self, day_id):
        if 'manual_supplements' not in self.tables:
            return set()
        return {'supplement:' + r[0] for r in self.connection.execute(
            'SELECT category FROM manual_supplements WHERE business_day_id=?', (day_id,))}

    def financial_revision(self, day_id):
        if 'financial_day_facts' not in self.tables:
            return None
        row = self.connection.execute(
            'SELECT revision FROM financial_day_facts WHERE business_day_id=?', (day_id,)).fetchone()
        return row[0] if row else None

    def clear_active_inputs(self, day_id):
        counts = {}
        if 'shift_sessions' in self.tables:
            for table in self.CHILD_TABLES:
                if table in self.tables:
                    counts[table] = self.connection.execute(
                        f'DELETE FROM {table} WHERE session_id IN '
                        '(SELECT id FROM shift_sessions WHERE business_day_id=?)', (day_id,)).rowcount
        for table in self.DAY_TABLES:
            if table in self.tables:
                counts[table] = self.connection.execute(
                    f'DELETE FROM {table} WHERE business_day_id=?', (day_id,)).rowcount
        return counts

    def reopen_day(self, day_id, now):
        columns = {r[1] for r in self.connection.execute('PRAGMA table_info(business_days)')}
        mode = ", shift_report_mode='pending'" if 'shift_report_mode' in columns else ''
        self.connection.execute(f"UPDATE business_days SET status='open'{mode}, updated_at=? WHERE id=?",
                                (now, day_id))
