"""Customer tank outflow column, independent of order-based stock checks."""
from decimal import Decimal, InvalidOperation, localcontext


def tank_outflow(opening, incoming, closing):
    """Original worksheet E + F - I; only an unused incoming cell means zero."""
    try:
        values = [Decimal(str(value)) for value in (opening, 0 if incoming in (None, '') else incoming, closing)]
    except (InvalidOperation, ValueError):
        return None
    if not all(value.is_finite() for value in values):
        return None
    with localcontext() as context:
        context.prec = 50
        return (values[0] + values[1] - values[2]).normalize()
