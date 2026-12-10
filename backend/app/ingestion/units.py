"""Explicit share/INR unit declarations; no lot, FX or scaling conversion."""
import re

_QUANTITY = {'share', 'shares', 'unit', 'units', 'nos', 'no.', 'number'}
_PRICE = {'inr', '₹', 'rs', 'rs.', 'inr/share', 'inr/shares', 'inr/unit', 'inr/units',
          'inr per share', 'inr per unit', '₹/share', '₹/unit', 'rupees per share', 'rupees per unit'}
_QUANTITY_COLUMNS = {'quantity_unit', 'quantity_units', 'holding_unit', 'holding_units'}
_PRICE_COLUMNS = {'price_unit', 'cost_unit', 'average_cost_unit', 'current_price_unit'}
_ANNOTATION = re.compile(r'\(([^()]*)\)|\[([^\[\]]*)\]')


def _unit_header(column):
    base = re.split(r'[([]', column, maxsplit=1)[0]
    return re.sub(r'[\s_./-]+', '_', base.strip().lower())


def is_unit_column(column):
    return _unit_header(column) in _QUANTITY_COLUMNS | _PRICE_COLUMNS


def unit_errors(raw, mapping):
    for column in raw.index:
        header = _unit_header(str(column))
        allowed = _QUANTITY if header in _QUANTITY_COLUMNS else _PRICE if header in _PRICE_COLUMNS else None
        if allowed is not None:
            value = str(raw[column]).strip().lower() if raw[column] is not None else ''
            if value and value not in allowed:
                return ('unsupported unit declaration; use shares/units and INR per share/unit',)
    for field in ('quantity', 'average_cost', 'current_price'):
        header = mapping.get(field)
        if header is None:
            continue
        if re.search(r'\b(?:lots?|paise|paisa|cents?|percent|percentage|lakhs?|crores?|millions?|thousands?)\b|%', header, re.I):
            return ('unsupported quantity or price units; lot and scaling conversions are not supported',)
        allowed = (_QUANTITY if field == 'quantity' else _PRICE) | {'nse', 'bse'}
        for match in _ANNOTATION.finditer(header):
            label = next(value for value in match.groups() if value is not None).strip().lower()
            if label not in allowed:
                return ('unsupported unit annotation; use shares/units and INR per share/unit',)
    return ()
