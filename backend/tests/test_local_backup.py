"""Local maintenance refuses remote/active writes and malformed erasure metadata."""
from datetime import datetime, timezone

import pytest

from app import local_backup
from app.core.config import Settings


def test_only_quarantine_writes_are_permitted(monkeypatch):
    monkeypatch.setattr(local_backup, 'validate_local', lambda: None)
    monkeypatch.setattr(local_backup.settings, 'DATABASE_URL',
                        'postgresql+psycopg2://p_insight:p_insight@postgres:5432/p_insight')
    assert local_backup.database_url('p_insight').database == 'p_insight'
    assert local_backup.database_url('pinsight_restore_' + 'a' * 16, writable=True).host == 'postgres'
    for name in ('p_insight', 'postgres', 'pinsight_restore_bad', 'pinsight_previous_' + 'a' * 16):
        with pytest.raises(ValueError):
            local_backup.database_url(name, writable=True)


@pytest.mark.parametrize('value', [[], {'invalid': '2026-12-12T00:00:00+00:00'},
                                  {'a' * 64: '2026-12-12T00:00:00'}, {'a' * 64: 3}])
def test_invalid_erasure_ledger_rejected(value):
    with pytest.raises((ValueError, TypeError)):
        local_backup.validate_ledger(value)


def test_ledger_normalizes_timezone():
    assert local_backup.validate_ledger({'a' * 64: '2026-12-12T05:30:00+05:30'}) == {
        'a' * 64: datetime(2026, 12, 12, tzinfo=timezone.utc).isoformat()}


def test_epoch_requires_synthetic_identity():
    with pytest.raises(ValueError, match='Local browser session epochs'):
        Settings(_env_file=None, APP_ENV='test', LOCAL_BROWSER_SESSION_EPOCH='a' * 32,
                 LOCAL_IDENTITY_ENABLED=False)
