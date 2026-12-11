"""Closed import syntax; identity/eligibility lookup belongs to the provider module."""
import re

_BASE = re.compile(r'[A-Z0-9][A-Z0-9&_\-]*\Z', re.ASCII)
_ISIN = re.compile(r'[A-Z]{2}[A-Z0-9]{9}[0-9]\Z', re.ASCII)
_EXCHANGE_HEADERS = {'exchange', 'stock_exchange', 'trading_exchange', 'exchange_segment', 'instrument_segment'}


def is_exchange_column(column: str) -> bool:
    base = re.split(r'[([]', column, maxsplit=1)[0]
    return re.sub(r'[\s_./-]+', '_', base.strip().lower()) in _EXCHANGE_HEADERS


def valid_indian_isin(value: str) -> bool:
    if not _ISIN.fullmatch(value) or not value.startswith('IN'):
        return False
    digits = ''.join(str(ord(char) - 55) if char.isalpha() else char for char in value)
    total = 0
    for index, char in enumerate(reversed(digits)):
        number = int(char) * (2 if index % 2 else 1)
        total += number // 10 + number % 10
    return total % 10 == 0


def normalize_identifier(value, raw=None, mapping=None) -> tuple[str | None, tuple[str, ...]]:
    if value is None:
        return None, ()
    source = str(value)
    if not source.isascii() or any(ord(char) < 32 or ord(char) == 127 for char in source):
        return None, ('invalid ticker; use an ASCII NSE/BSE symbol or Indian ISIN',)
    text = source.strip().upper()
    if text in ('', 'NAN', 'NONE', 'N/A', 'NA', '-'):
        return None, ()
    exchanges = set()
    if raw is not None:
        for column in raw.index:
            if not is_exchange_column(str(column)):
                continue
            declaration = str(raw[column]).strip().upper() if raw[column] is not None else ''
            if declaration:
                if declaration not in ('NSE', 'BSE'):
                    return None, ('unsupported exchange; only NSE and BSE imports are supported',)
                exchanges.add(declaration)
        selected = (mapping or {}).get('ticker', '') or ''
        exchanges.update(re.findall(r'\b(NSE|BSE)\b', re.sub(r'[_./-]', ' ', selected.upper())))
    prefix = re.match(r'^(NSE|BSE)[:/]', text)
    if prefix:
        exchanges.add(prefix.group(1))
        text = text[prefix.end():].strip()
    suffix = re.search(r'\.(NS|BO|BSE)\Z', text)
    if suffix:
        exchanges.add('NSE' if suffix.group(1) == 'NS' else 'BSE')
        text = text[:suffix.start()]
    if len(exchanges) > 1:
        return None, ('conflicting ticker exchange declarations',)
    looks_isin = bool(_ISIN.fullmatch(text)) or (
        len(text) == 12 and text.startswith('IN') and any(char.isdigit() for char in text)
    )
    if looks_isin:
        if not valid_indian_isin(text):
            return None, ('invalid or unsupported ISIN; use a checksum-valid Indian ISIN',)
        return text, ()
    if not _BASE.fullmatch(text):
        return None, ('invalid ticker; use a single NSE/BSE symbol without ambiguous qualifiers',)
    if exchanges == {'BSE'}:
        text += '.BO'
    return text, ()
