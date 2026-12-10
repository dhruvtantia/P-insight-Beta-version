"""Upload-only text bounds matching holding columns and bounded annotations."""

TEXT_LIMITS = {'ticker': 20, 'name': 150, 'sector': 100, 'industry': 150, 'notes': 2000}


def validate_import_text(values: dict) -> tuple[dict, list[str]]:
    canonical = values.copy()
    errors = []
    for field, limit in TEXT_LIMITS.items():
        value = canonical.get(field)
        if value is None:
            continue
        if '\x00' in value:
            errors.append(f'{field} contains unsupported NUL characters')
        elif len(value) > limit:
            errors.append(f'{field} exceeds {limit} characters')
        else:
            continue
        canonical[field] = None  # Never echo an invalid full source value in preview.
    return canonical, errors
