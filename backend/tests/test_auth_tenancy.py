"""
Contract tests for the authentication & tenancy layer (app.core.auth).

Covers both modes:
  - AUTH_ENABLED = False → legacy single-user (no token, user_id None)
  - AUTH_ENABLED = True  → Supabase HS256 token required, get-or-create user
"""

import time
from unittest.mock import MagicMock

import jwt
import pytest

from app.core.auth import AuthError, get_current_user, get_current_user_id
from app.core.auth import _get_or_create_user
from app.core.config import settings
from app.db.database import SessionLocal
from app.models.user import User
from sqlalchemy.exc import IntegrityError

# ≥32 bytes to satisfy PyJWT's HS256 minimum-key-length guidance.
_TEST_SECRET = "unit-test-jwt-secret-000000000000000000"


def _make_token(sub="user-abc-123", email="investor@example.com", aud=None, secret=_TEST_SECRET, **claims):
    now = int(time.time())
    payload = {
        "sub": sub, "email": email, "aud": aud or settings.SUPABASE_JWT_AUD,
        "iss": "https://auth.example.invalid/auth/v1", "iat": now, "exp": now + 300,
        "role": "authenticated",
        **claims,
    }
    return jwt.encode(payload, secret, algorithm="HS256")


@pytest.fixture
def auth_enabled(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", _TEST_SECRET)
    monkeypatch.setattr(settings, "SUPABASE_JWT_AUD", "authenticated")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://auth.example.invalid")
    yield


# ── Legacy mode (auth disabled) ──────────────────────────────────────────────

def test_legacy_mode_returns_no_user_without_token():
    db = SessionLocal()
    try:
        assert get_current_user(db=db, authorization=None) is None
        assert get_current_user_id(user=None) is None
    finally:
        db.close()


# ── Enabled mode ─────────────────────────────────────────────────────────────

def test_valid_token_provisions_user(auth_enabled):
    db = SessionLocal()
    try:
        token = _make_token(sub="sub-xyz", email="a@b.com")
        user = get_current_user(db=db, authorization=f"Bearer {token}")
        assert user is not None
        assert user.supabase_user_id == "sub-xyz"
        assert user.email == "a@b.com"
        assert user.id is not None

        # Second call with same sub must reuse the row (get-or-create).
        again = get_current_user(db=db, authorization=f"Bearer {token}")
        assert again.id == user.id
        assert db.query(User).filter(User.supabase_user_id == "sub-xyz").count() == 1
    finally:
        db.close()


def test_missing_header_rejected(auth_enabled):
    db = SessionLocal()
    try:
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization=None)
    finally:
        db.close()


def test_malformed_header_rejected(auth_enabled):
    db = SessionLocal()
    try:
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization="Token abc")
    finally:
        db.close()


def test_wrong_secret_rejected(auth_enabled):
    db = SessionLocal()
    try:
        bad = _make_token(secret="attacker-secret")
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization=f"Bearer {bad}")
    finally:
        db.close()


def test_wrong_audience_rejected(auth_enabled):
    db = SessionLocal()
    try:
        bad_aud = _make_token(aud="some-other-audience")
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization=f"Bearer {bad_aud}")
    finally:
        db.close()


def test_expired_token_rejected(auth_enabled):
    db = SessionLocal()
    try:
        token = _make_token(exp=1)
        with pytest.raises(AuthError) as error:
            get_current_user(db=db, authorization=f"Bearer {token}")
        assert error.value.detail == "Token has expired"
    finally:
        db.close()


def test_misconfigured_secret_rejected(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://auth.example.invalid")
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", "")  # enabled but no secret
    db = SessionLocal()
    try:
        token = _make_token()
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization=f"Bearer {token}")
    finally:
        db.close()


def test_local_identity_is_synthetic_only(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "LOCAL_IDENTITY_ENABLED", True)
    monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
    db = SessionLocal()
    try:
        first = get_current_user(db=db, authorization="Bearer local-fixture-1")
        second = get_current_user(db=db, authorization="Bearer local-fixture-2")
        assert first.id != second.id
        assert first.supabase_user_id.endswith("000000000001")
        assert second.supabase_user_id.endswith("000000000002")
        for header in (None, "Bearer local-fixture-3", "Bearer local-fixture-1-extra"):
            with pytest.raises(AuthError):
                get_current_user(db=db, authorization=header)
        monkeypatch.delenv("PINSIGHT_SYNTHETIC_ONLY")
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization="Bearer local-fixture-1")
        monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
        monkeypatch.setattr(settings, "APP_ENV", "production")
        with pytest.raises(AuthError):
            get_current_user(db=db, authorization="Bearer local-fixture-1")
    finally:
        db.close()


def test_concurrent_first_login_reuses_winning_user():
    db = MagicMock()
    existing = User(id=42, supabase_user_id="same-sub", email="safe@example.invalid")
    db.query.return_value.filter.return_value.first.return_value = None
    db.query.return_value.filter.return_value.one_or_none.return_value = existing
    db.commit.side_effect = IntegrityError("INSERT users", {}, Exception("unique constraint"))
    assert _get_or_create_user(db, "same-sub", "safe@example.invalid") is existing
    db.rollback.assert_called_once_with()


def test_unrelated_first_login_integrity_error_is_not_hidden():
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = None
    db.query.return_value.filter.return_value.one_or_none.return_value = None
    db.commit.side_effect = IntegrityError("INSERT users", {}, Exception("other constraint"))
    with pytest.raises(IntegrityError):
        _get_or_create_user(db, "new-sub", "safe@example.invalid")
