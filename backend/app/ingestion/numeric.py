"""Bounded numeric syntax for INR import cells, without currency conversion."""

from decimal import Decimal, InvalidOperation
import math
import re

# Bound regex/conversion work independently of the uploaded file's byte limit.
_MAX_NUMERIC_CHARACTERS = 128
_INR_PREFIX = re.compile(r'^(?:₹|INR|Rs\.?)\s*', re.IGNORECASE)
_NUMBER = re.compile(r'''
    [+-]?
    (?:
        (?:[0-9]+|[1-9][0-9]{0,2}(?:,[0-9]{3})+|[1-9][0-9]?(?:,[0-9]{2})*,[0-9]{3})
        (?:\.[0-9]*)?
        |\.[0-9]+
    )
    (?:[eE][+-]?[0-9]+)?
''', re.VERBOSE)


def parse_numeric(value, *, allow_inr: bool = False) -> float | None:
    """Accept ASCII decimals, correct grouping and finite scientific notation.

    Prices may carry one explicit INR prefix. Quantities carry no currency.
    Missing placeholders and invalid input return None; the row classifier
    distinguishes missing optional prices from invalid nonempty cells.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int) and value.bit_length() > _MAX_NUMERIC_CHARACTERS * 4:
        return None
    text = str(value).strip()
    if not text or len(text) > _MAX_NUMERIC_CHARACTERS:
        return None
    if allow_inr:
        text = _INR_PREFIX.sub('', text, count=1)
    if not _NUMBER.fullmatch(text):
        return None
    try:
        exact = Decimal(text.replace(',', ''))
        number = float(exact)
    except (InvalidOperation, ValueError, OverflowError):
        return None
    if not math.isfinite(number) or (number == 0 and exact != 0):
        return None  # Nonzero source values must never underflow silently to zero.
    if exact == exact.to_integral_value():
        if Decimal.from_float(number) != exact:
            return None  # Even a short float repr can conceal changed integer units.
    if Decimal(str(number)) != exact:
        return None  # Preserve the declared decimal through the canonical float repr.
    return number
