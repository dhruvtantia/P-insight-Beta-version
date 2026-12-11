"""Validate explicit INR declarations without guessing or converting currency."""
import re
import unicodedata

_CURRENCY_COLUMNS = {
    'currency', 'currency_code', 'price_currency', 'cost_currency',
    'average_cost_currency', 'quote_currency', 'base_currency',
    'trading_currency', 'settlement_currency',
}
_INR = {'INR', '₹', 'RS', 'RS.'}
_ANNOTATION = re.compile(r'\(([^()]*)\)|\[([^\[\]]*)\]')
_CURRENCY_LABEL = re.compile(
    r'([A-Za-z]{3}|Rs\.?|₹)(?:(?:\s*/\s*|\s+per\s+)(?:shares?|units?))?',
    re.IGNORECASE,
)
_ERROR = 'unsupported currency declaration; only INR imports are supported'
_PRICE_HEADER_WORDS = {'INR', 'NSE', 'BSE', 'AVG', 'BUY', 'PER', 'LTP', 'CMP',
                       'MKT', 'WAP', 'NAV', 'RAW', 'CSV', 'XLS', 'API'}


def is_currency_column(column: str) -> bool:
    base = re.split(r'[([]', column, maxsplit=1)[0]
    name = re.sub(r'[\s_./-]+', '_', base.strip().lower())
    return name in _CURRENCY_COLUMNS


def _header_supports_inr(header: str) -> bool:
    words = re.sub(r'([a-z])([A-Z])', r'\1 \2', header)
    words = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1 \2', words)
    if any(word.upper() not in _PRICE_HEADER_WORDS for word in re.findall(
        r'(?<![A-Za-z])[A-Za-z]{3}(?![A-Za-z])', words,
    )):
        return False  # Unknown currency-like qualifiers must not become INR.
    opening = None
    for char in header:
        if unicodedata.category(char) == 'Sc' and char != '₹':
            return False
        if char in '([':
            if opening is not None:
                return False  # Nested labels must not hide an outer currency.
            opening = char
        elif char in ')]':
            if opening != {')': '(', ']': '['}[char]:
                return False
            opening = None
    if opening is not None:
        return False
    for match in _ANNOTATION.finditer(header):
        label = next(part for part in match.groups() if part is not None).strip()
        currency = _CURRENCY_LABEL.fullmatch(label)
        if currency:
            code = currency.group(1).upper()
            if code not in _INR | {'NSE', 'BSE'}:
                return False
        elif any(unicodedata.category(char) == 'Sc' for char in label):
            return False  # Unrecognized symbol-bearing annotations are not guessed.
    return True


def currency_errors(raw, mapping: dict[str, str | None]) -> tuple[str, ...]:
    """Check all named declaration columns, even if omitted by a custom mapping.

    Only mapped price fields interpret bracketed currency labels. Other header
    annotations remain ordinary metadata; exchange labels NSE/BSE are allowed.
    File preflight bounds header lengths before this per-row work runs.
    """
    for column in raw.index:
        if not is_currency_column(column):
            continue
        value = raw[column]
        if value is None or (isinstance(value, str) and not value.strip()):
            continue  # No explicit declaration: existing INR-only scope applies.
        if str(value).strip().upper() not in _INR:
            return (_ERROR,)
    for field in ('average_cost', 'current_price'):
        header = mapping.get(field)
        if header is not None and not _header_supports_inr(header):
            return (_ERROR,)
    return ()
