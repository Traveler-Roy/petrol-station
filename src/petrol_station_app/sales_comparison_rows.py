"""Read-only previous-only rows supplement, but never become, owned sales."""
from .confirmed_report_models import numeric, total


def tier_key(row):
    price = numeric(row.get('unit_price'))
    return (row.get('oil'), price) if price is not None else None


def comparison_rows(owned, history, *, complete_previous=False):
    result = list(enumerate(owned))
    # An explicitly cleared current table stays cleared. Do not resurrect rows
    # or present a missing current sales document as a confirmed zero-sale day.
    if not owned or complete_previous:
        return result
    current = {tier_key(row) for row in owned}
    # Only an explicit prior-day volume can stand in for consumed price rows.
    # Handover merges supply the current day's prices and provenance alone.
    current.update(tier_key({'oil': row['oil'], **source}) for row in owned
                   if numeric(row.get('report_previous_volume')) is not None
                   for source in row.get('report_merge_sources', []))
    groups = {}
    for row in history:
        key = tier_key(row)
        if key is not None and key not in current:
            groups.setdefault(key, []).append(row)
    for (oil, price), rows in groups.items():
        item = (None, dict(oil=oil, unit_price=format(price, 'f'),
                         net_liters='0', report_previous_volume=total(r.get('net_liters') for r in rows)))
        # Keep editor indices and manual row order when inserting old prices.
        position = next((i for i, (_, row) in enumerate(result)
                         if row.get('oil') == oil and tier_key(row) is not None
                         and tier_key(row)[1] > price), len(result))
        result.insert(position, item)
    return result
