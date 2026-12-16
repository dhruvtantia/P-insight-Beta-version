"""The personal local feed opens the external-provider gate only on an owner's own dev machine."""
import pytest

from app.core.config import Settings, settings
from app.core.provider_policy import external_provider_allowed

LOCAL = dict(
    APP_ENV="development",
    DATABASE_URL="sqlite:///local.db",
    LIVE_API_ENABLED=True,
    PERSONAL_LOCAL_FEED_ENABLED=True,
)


def _apply(monkeypatch, **over):
    monkeypatch.setattr(settings, "EXTERNAL_PROVIDER_INTEGRATION_ENABLED", False)
    for key, value in {**LOCAL, **over}.items():
        monkeypatch.setattr(settings, key, value)


def test_allowed_on_development_sqlite_with_flag(monkeypatch):
    _apply(monkeypatch)
    assert external_provider_allowed()


@pytest.mark.parametrize(
    "over",
    [
        {"PERSONAL_LOCAL_FEED_ENABLED": False},
        {"LIVE_API_ENABLED": False},
        {"APP_ENV": "staging"},
        {"APP_ENV": "production"},
        {"DATABASE_URL": "postgresql://u:p@db/x"},
    ],
)
def test_refused_when_any_condition_fails(monkeypatch, over):
    _apply(monkeypatch, **over)
    assert not external_provider_allowed()


def test_off_by_default():
    assert Settings(_env_file=None).PERSONAL_LOCAL_FEED_ENABLED is False


@pytest.mark.parametrize("env", ["staging", "production"])
def test_validator_rejects_flag_in_deployed_environments(env):
    with pytest.raises(ValueError, match="Personal local feed"):
        Settings(_env_file=None, APP_ENV=env, PERSONAL_LOCAL_FEED_ENABLED=True)


def test_validator_rejects_flag_with_postgres():
    with pytest.raises(ValueError, match="Personal local feed"):
        Settings(_env_file=None, APP_ENV="development", PERSONAL_LOCAL_FEED_ENABLED=True,
                 DATABASE_URL="postgresql://u:p@db/x")
