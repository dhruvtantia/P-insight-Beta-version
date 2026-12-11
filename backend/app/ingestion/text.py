"""Upload-only text bounds matching holding columns and bounded annotations."""

TEXT_LIMITS = {'ticker': 20, 'name': 150, 'sector': 100, 'industry': 150, 'notes': 2000}


def unsupported_character(char: str) -> bool:
    code = ord(char)
    return ((code < 32 and char not in '\t\r\n') or code == 127
            or 0xD800 <= code <= 0xDFFF or 0x202A <= code <= 0x202E
            or 0x2066 <= code <= 0x2069 or code in (0x200E, 0x200F))


def validate_import_text(values: dict) -> tuple[dict, list[str]]:
    canonical = values.copy()
    errors = []
    for field, limit in TEXT_LIMITS.items():
        value = canonical.get(field)
        if value is None:
            continue
        if '\x00' in value:
            errors.append(f'{field} contains unsupported NUL characters')
        elif any(unsupported_character(char) for char in value):
            errors.append(f'{field} contains unsupported control characters')
        elif len(value) > limit:
            errors.append(f'{field} exceeds {limit} characters')
        else:
            continue
        canonical[field] = None  # Never echo an invalid full source value in preview.
    return canonical, errors
