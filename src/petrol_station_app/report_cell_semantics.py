"""Numeric placeholders retain missing status across reference and confirmed cells."""
from decimal import Decimal, InvalidOperation

NUMERIC_FORMATS = {'money', 'volume', 'tons', 'price', 'count'}


def numeric_missing(value, format):
    if format not in NUMERIC_FORMATS:
        return False
    if isinstance(value, bool):
        return True
    try:
        return not Decimal(str(value)).is_finite()
    except (InvalidOperation, ValueError):
        return True
