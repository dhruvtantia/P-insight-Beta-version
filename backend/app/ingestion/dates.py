"""Bounded, locale-independent calendar dates for portfolio imports."""

from datetime import date, datetime
import re

_ISO = re.compile(r'([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[ T]00:00:00(?:\.0{1,6})?)?')
_COMPACT = re.compile(r'([0-9]{4})([0-9]{2})([0-9]{2})')
_NUMERIC = re.compile(r'([0-9]{1,2})([-/])([0-9]{1,2})\2([0-9]{4})')
_DAY_MONTH_NAME = re.compile(r'([0-9]{1,2})([ -])([A-Za-z]+)\2([0-9]{4})')
_MONTH_NAME_DAY = re.compile(r'([A-Za-z]+) ([0-9]{1,2}), ([0-9]{4})')
_MONTHS = {
    name: number
    for number, full in enumerate((
        'january', 'february', 'march', 'april', 'may', 'june',
        'july', 'august', 'september', 'october', 'november', 'december',
    ), start=1)
    for name in (full, full[:3])
}


def _valid_date(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def parse_date(value) -> str | None:
    """Return ISO calendar date, or None for missing/invalid/ambiguous input.

    Unlabelled numeric dates are accepted only when day-first and month-first
    interpretations resolve to the same single valid calendar date. Midnight
    timestamps accommodate typed XLSX dates without discarding a nonzero time.
    """
    if isinstance(value, datetime):
        if value.tzinfo is not None or any((value.hour, value.minute, value.second, value.microsecond)):
            return None
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if not isinstance(value, str):
        return None
    text = value.strip()
    if len(text) > 64:
        return None
    match = _ISO.fullmatch(text) or _COMPACT.fullmatch(text)
    if match:
        result = _valid_date(*(int(part) for part in match.groups()))
        return result.isoformat() if result else None
    match = _NUMERIC.fullmatch(text)
    if match:
        first, _, second, year = match.groups()
        candidates = {
            _valid_date(int(year), int(first), int(second)),
            _valid_date(int(year), int(second), int(first)),
        } - {None}
        return candidates.pop().isoformat() if len(candidates) == 1 else None
    match = _DAY_MONTH_NAME.fullmatch(text)
    if match:
        day, _, month_name, year = match.groups()
    else:
        match = _MONTH_NAME_DAY.fullmatch(text)
        if not match:
            return None
        month_name, day, year = match.groups()
    month = _MONTHS.get(month_name.lower())
    result = _valid_date(int(year), month, int(day)) if month else None
    return result.isoformat() if result else None
