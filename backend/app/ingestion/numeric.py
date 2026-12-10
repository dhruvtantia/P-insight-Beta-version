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


def parse_import_number(value, *, field: str) -> float | None:
    """W4 units: shares to six decimals; INR/share to four; never round.

    These are supported input limits, not market estimates. Canonical JSON and
    database floats must round-trip the same declared decimal; exact portfolio
    arithmetic is a separate read-model concern.
    """
    number = parse_numeric(value, allow_inr=field != 'quantity')
    if number is None:
        return None
    exact = Decimal(str(number))
    maximum = Decimal('1000000000000' if field == 'quantity' else '1000000000')
    scale = 6 if field == 'quantity' else 4
    if abs(exact) > maximum or exact.normalize().as_tuple().exponent < -scale:
        return None
    return number
