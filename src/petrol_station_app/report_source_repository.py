"""Raw report inputs, read on the caller's connection without transactions.

No price grouping, channel matching or reference precedence belongs here.
"""
import json


class ReportSourceRepository:
    def __init__(self, connection):
        self.connection = connection

    def orders(self, day_id):
        return self.connection.execute(
            'SELECT id,import_batch_id,order_type,payload_json FROM order_records '
            'WHERE business_day_id=? ORDER BY id', (day_id,)).fetchall()

    def day(self, day_id):
        return self.connection.execute(
            'SELECT station_name,business_date FROM business_days WHERE id=?', (day_id,)).fetchone()

    def shifts(self, day_id):
        return self.connection.execute(
            'SELECT gun_payload_json,oil_payload_json,finance_payload_json FROM shift_report_imports '
            'WHERE business_day_id=?', (day_id,)).fetchall()

    def shift(self, day_id):
        rows = self.shifts(day_id)
        return rows[0] if rows else None

    def supplement(self, day_id, category):
        row = self.connection.execute(
            'SELECT payload_json FROM manual_supplements WHERE business_day_id=? AND category=?',
            (day_id, category)).fetchone()
        return json.loads(row[0]) if row else None

    def supplements(self, day_id):
        return {r['category']: json.loads(r['payload_json']) for r in self.connection.execute(
            'SELECT category,payload_json FROM manual_supplements WHERE business_day_id=?', (day_id,))}

    def previous_supplement(self, station, day, category):
        row = self.connection.execute(
            'SELECT d.business_date,s.payload_json FROM manual_supplements s '
            'JOIN business_days d ON d.id=s.business_day_id '
            'WHERE d.station_name=? AND d.business_date<? AND s.category=? '
            'ORDER BY d.business_date DESC LIMIT 1', (station, day, category)).fetchone()
        return {'business_date': row[0], 'config': json.loads(row[1])} if row else None
