"""Yesterday's closing readings are references for an unsaved new day only."""
from copy import deepcopy
from datetime import date, timedelta

from .shift_query_service import ShiftQueryService


def opening_reference(rows, station, business_date, *, connection=None):
    previous = (date.fromisoformat(business_date) - timedelta(days=1)).isoformat()
    saved = (ShiftQueryService.in_connection(connection, previous, station, 'shift') if connection is not None
             else ShiftQueryService().for_business_day(previous, station, 'shift'))
    result = deepcopy(rows)
    matches = {}
    for row in (saved or {}).get('tank_rows', []):
        matches.setdefault((str(row.get('tank_no')), row.get('oil')), []).append(row)
    for row in result:
        candidates = matches.get((str(row.get('tank_no')), row.get('oil')), [])
        if len(candidates) != 1:
            continue
        for opening, closing in (('opening_total_height', 'closing_total_height'),
                                 ('opening_liters', 'closing_liters')):
            value = candidates[0].get(closing)
            if row.get(opening) in (None, '') and value not in (None, ''):
                row[opening] = value
    return result
