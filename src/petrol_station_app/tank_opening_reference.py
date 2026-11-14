"""Yesterday's closing readings are references for an unsaved new day only."""
import json
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from .shift_query_service import ShiftQueryService
from .database import connect, begin_read, borrow_transaction


READINGS = ('opening_total_height','opening_water_height','opening_liters',
            'incoming_liters','transfer_liters','closing_total_height','closing_liters')


def identity(row):
    try:
        number=Decimal(str(row.get('tank_no')))
        if not number.is_finite() or number<1 or number!=number.to_integral_value():return None
        oil=row.get('oil')
        return (str(int(number)),oil) if oil else None
    except InvalidOperation:
        return None


def closing_snapshot(rows):
    from .fixed_tank_report import fixed_tank_rows
    return [{key: row.get(key) for key in ('tank_no', 'oil', 'closing_total_height', 'closing_liters')}
            for row in fixed_tank_rows(rows)]


def closing_confirmed(connection, station, business_date, saved):
    if not saved:
        return False
    record = connection.execute(
        "SELECT payload_json FROM business_fact_revisions WHERE station_name=? AND business_date=? "
        "AND object_type='shift_session' AND object_key='shift' ORDER BY id DESC LIMIT 1",
        (station, business_date)).fetchone()
    if not record:
        return False
    payload = json.loads(record['payload_json'])
    return payload.get('confirmed_tank_closing') == closing_snapshot(saved.get('tank_rows', []))


def previous_closing(station, business_date):
    from .fixed_tank_report import fixed_tank_rows
    previous = (date.fromisoformat(business_date) - timedelta(days=1)).isoformat()
    with connect() as connection:
        begin_read(connection)
        saved = ShiftQueryService.in_connection(connection, previous, station, 'shift')
        confirmed = closing_confirmed(connection, station, previous, saved)
        rows = opening_reference(fixed_tank_rows([]), station, business_date,
                                 connection=connection, inherit_structure=False)
    return {'business_date': previous, 'confirmed': confirmed, 'tank_rows': rows}


def opening_reference(rows, station, business_date, *, connection=None, inherit_structure=True):
    if connection is None:
        with connect() as snapshot:
            begin_read(snapshot)
            return opening_reference(rows,station,business_date,connection=snapshot,inherit_structure=inherit_structure)
    previous = (date.fromisoformat(business_date) - timedelta(days=1)).isoformat()
    saved = ShiftQueryService.in_connection(connection, previous, station, 'shift')
    result = deepcopy(rows)
    saved_rows=(saved or {}).get('tank_rows',[]) if closing_confirmed(connection, station, previous, saved) else []
    saved_keys=[identity(row) for row in saved_rows]
    # A saved physical layout supersedes the unchanged default template.
    # Explicit new configuration or already-entered current readings still win.
    if inherit_structure and saved_rows and all(saved_keys) and len(set(saved_keys))==len(saved_keys):
        from .station_settings_service import StationSettingsService
        from .shift import default_shift_input
        settings=StationSettingsService(lambda:borrow_transaction(connection)).configuration_snapshot_for_station(station,previous+' 12:00:00')['settings']
        previous_template=default_shift_input(settings)['tank_rows']
        unchanged=[identity(row) for row in rows]==[identity(row) for row in previous_template]
        blank=all(row.get(field) in (None,'') for row in rows for field in READINGS)
        if unchanged and blank:
            result=[dict(tank_no=row['tank_no'],oil=row['oil'],**{field:None for field in READINGS}) for row in saved_rows]
    matches = {}
    for row in saved_rows:
        matches.setdefault(identity(row), []).append(row)
    for row in result:
        candidates = matches.get(identity(row), []) if identity(row) is not None else []
        if len(candidates) != 1:
            continue
        for opening, closing in (('opening_total_height', 'closing_total_height'),
                                 ('opening_liters', 'closing_liters')):
            value = candidates[0].get(closing)
            if row.get(opening) in (None, '') and value not in (None, ''):
                row[opening] = value
    return result
