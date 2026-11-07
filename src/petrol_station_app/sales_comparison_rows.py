"""Read-only previous-only rows supplement, but never become, owned sales."""
from .confirmed_report_models import numeric, total


def tier_key(row):
    price = numeric(row.get('unit_price'))
    return (row.get('oil'), price) if price is not None else None


def comparison_rows(owned, history):
    result = list(enumerate(owned))
    # An explicitly cleared current table stays cleared. Do not resurrect rows
    # or present a missing current sales document as a confirmed zero-sale day.
    if not owned:
        return result
    current = {tier_key(row) for row in owned}
    groups = {}
    for row in history:
        key = tier_key(row)
        if key is not None and key not in current:
            groups.setdefault(key, []).append(row)
    for (oil, price), rows in groups.items():
        result.append((None, dict(oil=oil, unit_price=format(price, 'f'),
                                  net_liters='0', report_previous_volume=total(r.get('net_liters') for r in rows))))
    return result
