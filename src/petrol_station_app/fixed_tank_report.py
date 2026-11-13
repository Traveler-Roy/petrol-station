"""The customer handover sheet has five fixed tank slots, independent of old layouts."""
from copy import deepcopy
from .tank_opening_reference import identity

TANK_SLOTS = ((1, '0#'), (1, '92#'), (2, '92#'), (3, '92#'), (4, '95#'))
SLOT_KEYS = {(str(number), oil) for number, oil in TANK_SLOTS}
READINGS = ('opening_total_height', 'opening_liters', 'incoming_liters',
            'transfer_liters', 'closing_total_height', 'closing_liters')


def fixed_tank_rows(rows):
    matches = {}
    for row in rows or []:
        matches.setdefault(identity(row), []).append(row)
    result = []
    for number, oil in TANK_SLOTS:
        candidates = matches.get((str(number), oil), [])
        # Never transfer a reading to a different oil just because the row or
        # tank number matches. Ambiguous old readings are not guessed.
        original = candidates[0] if len(candidates) == 1 else {}
        result.append({**deepcopy(original), 'tank_no': number, 'oil': oil,
                       **{field: original.get(field) for field in READINGS},
                       'opening_water_height': 0})
    return result


def merge_report_tanks(rows, saved_rows):
    if not isinstance(rows, list) or [identity(r) for r in rows] != [
            (str(n), oil) for n, oil in TANK_SLOTS]:
        raise ValueError('油罐与签字固定为五行，罐号和品种不可修改，请重新读取报表。')
    if any(row.get('opening_water_height') not in (0, '0', '0.0', '0.00') for row in rows):
        raise ValueError('接班水高固定为0，不可修改。')
    # Old non-template physical rows remain stored and audited. A report save
    # must not silently delete them when the five-slot projection is saved.
    extra = [deepcopy(r) for r in saved_rows or [] if identity(r) not in SLOT_KEYS]
    return fixed_tank_rows(rows) + extra
