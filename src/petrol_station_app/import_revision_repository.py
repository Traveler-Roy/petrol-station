"""Station-scoped revisions of the exact source facts being removed."""
from __future__ import annotations

import hashlib
import json


class ImportRevisionRepository:
    """Read source snapshots; callers own the transaction and date policy."""

    def __init__(self, connection):
        self.connection = connection

    def snapshot(self, batch_id, station_name, kind):
        if kind == 'shift_report':
            row = self.connection.execute('''SELECT r.*, d.business_date, d.status AS day_status,
                d.shift_report_mode, COALESCE(v.revision,0) AS confirmation_revision
                FROM shift_report_imports r JOIN business_days d ON d.id=r.business_day_id
                LEFT JOIN object_revisions v ON v.station_name=d.station_name
                    AND v.business_date=d.business_date AND v.object_key='shift_report_confirmation'
                WHERE r.id=? AND r.station_name=? AND d.station_name=?''',
                (batch_id, station_name, station_name)).fetchone()
            return {'source': dict(row), 'orders': []} if row else None
        row = self.connection.execute('SELECT * FROM order_import_batches WHERE id=? AND station_name=?',
                                      (batch_id, station_name)).fetchone()
        if not row:
            return None
        orders = [dict(item) for item in self.connection.execute('''SELECT r.*, d.business_date
            FROM order_records r JOIN business_days d ON d.id=r.business_day_id
            WHERE r.import_batch_id=? AND d.station_name=? ORDER BY r.id''', (batch_id, station_name))]
        return {'source': dict(row), 'orders': orders}

    @staticmethod
    def revision(snapshot):
        if snapshot is None:
            return None
        encoded = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(',', ':'))
        return hashlib.sha256(encoded.encode('utf-8')).hexdigest()
