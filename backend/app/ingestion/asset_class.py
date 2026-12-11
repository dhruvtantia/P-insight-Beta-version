"""Declared Equity/ETF import policy; no instrument/provider inference."""
import re

_HEADERS = {'asset_class', 'asset_type', 'security_type', 'instrument_type',
            'security_class', 'instrument_class', 'fund_category'}
_CLASSES = {'equity': 'Equity', 'equities': 'Equity', 'stock': 'Equity', 'stocks': 'Equity',
            'eq': 'Equity', 'equity share': 'Equity', 'equity shares': 'Equity',
            'etf': 'ETF', 'exchange traded fund': 'ETF', 'exchange traded funds': 'ETF'}


def is_asset_class_column(column: str) -> bool:
    base = re.split(r'[([]', column, maxsplit=1)[0]
    return re.sub(r'[\s_\-./]+', '_', base.strip().lower()) in _HEADERS


def classify_asset_class(raw, mapping: dict[str, str | None]) -> tuple[str | None, tuple[str, ...]]:
    columns = {column for column in raw.index if is_asset_class_column(column)}
    selected = mapping.get('asset_class')
    if selected is not None and selected in raw.index:
        columns.add(selected)
    classes = set()
    for column in columns:
        value = raw[column]
        if value is None or (isinstance(value, str) and not value.strip()):
            continue
        label = re.sub(r'[\s_-]+', ' ', str(value).strip().lower())
        accepted = _CLASSES.get(label)
        if accepted is None:
            return None, ('unsupported asset_class; only Equity and ETF imports are supported',)
        classes.add(accepted)
    if len(classes) > 1:
        return None, ('conflicting asset_class declarations',)
    return next(iter(classes), 'Equity'), ()
