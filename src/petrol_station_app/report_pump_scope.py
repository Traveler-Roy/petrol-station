"""Select current report pumps by explicit links, without removing old records.

For an oil whose current tiers are fully linked, current rows supersede old
independent records. Mixed/legacy bases remain active until unambiguous.
"""
from copy import deepcopy


def active_pump_indices(data):
    pumps = data.get('pumps') or []
    pairs = {(row.get('report_row_id'), row.get('oil'))
             for row in data.get('price_tiers', []) if row.get('report_row_id')}
    linked = {index for index, row in enumerate(pumps)
              if row.get('report_reference_only') is not True and row.get('report_row_id') and (row['report_row_id'], row.get('oil')) in pairs}
    linked_oils = {pumps[index].get('oil') for index in linked}
    known_pairs={(pumps[index]['report_row_id'],pumps[index].get('oil')) for index in linked}
    linked_oils -= {row.get('oil') for row in data.get('price_tiers',[])
                    if (row.get('report_row_id'),row.get('oil')) not in known_pairs}
    return {index for index, row in enumerate(pumps)
            if row.get('report_reference_only') is not True and (index in linked or row.get('oil') not in linked_oils)}


def active_pumps(data):
    indices = active_pump_indices(data)
    return [row for index, row in enumerate(data.get('pumps') or []) if index in indices]


def with_pump_roles(data):
    """Annotate a detached view; callers persist it only during an explicit save."""
    if data is None:return None
    result=deepcopy(data);active=active_pump_indices(result)
    for index,row in enumerate(result.get('pumps') or []):
        if index not in active:row['report_reference_only']=True
    return result
