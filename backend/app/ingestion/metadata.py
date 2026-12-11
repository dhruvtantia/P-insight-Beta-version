"""Upload metadata bounds; source names are preserved, display labels are bounded."""
from app.ingestion.text import unsupported_character


def validate_source_filename(filename: str) -> None:
    if (not filename or len(filename) > 255
            or any(ord(char) < 32 or unsupported_character(char) or char in '/\\' for char in filename)):
        raise ValueError('Invalid upload filename metadata.')


def upload_label(prefix: str, filename: str, suffix: str = '', *, limit: int) -> str:
    available = limit - len(prefix) - len(suffix)
    display = filename if len(filename) <= available else filename[:available - 1] + '…'
    return prefix + display + suffix


def portfolio_display_name(name: str) -> str:
    if not isinstance(name, str):
        raise ValueError('Invalid portfolio name.')
    value = name.strip()
    if not value or len(value) > 100 or any(ord(char) < 32 or ord(char) == 127 for char in value):
        raise ValueError('Invalid portfolio name.')
    return value


def upload_portfolio_name(filename: str, name: str | None) -> str:
    validate_source_filename(filename)
    if not name:
        return upload_label('Upload — ', filename, limit=100)
    return portfolio_display_name(name)
