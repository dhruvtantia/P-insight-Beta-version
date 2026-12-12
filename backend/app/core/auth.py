"""
Authentication & Tenancy — Supabase JWT verification
-----------------------------------------------------
Central identity layer. Every /api/v1 route resolves the current user through
`get_current_user` (or `get_current_user_id` for the common id-only case).

Two modes, controlled by settings.AUTH_ENABLED:

  - AUTH_ENABLED = False (local/dev/test default):
      No token required. `get_current_user` returns None and
      `get_current_user_id` returns None → services fall back to legacy
      single-user (global) behavior. Nothing breaks for local development.

  - AUTH_ENABLED = True (production):
      A valid Supabase access token is required in the
      `Authorization: Bearer <token>` header. The token's `sub` claim
      identifies the Supabase user; we get-or-create a local `users` row
      and return it. Missing/invalid tokens → 401.

Two signing schemes are supported, selected by the token's own `alg` header:

  - HS256, verified against the shared SUPABASE_JWT_SECRET. This is
    Supabase's legacy scheme.
  - ES256/RS256 (Supabase's newer asymmetric JWT signing keys), verified
    against the project's public JWKS (`{SUPABASE_URL}/auth/v1/.well-known/
    jwks.json`), fetched and cached via PyJWT's PyJWKClient. Projects
    created after Supabase's signing-keys migration issue ES256 tokens by
    default and cannot revert to HS256 signing, so this is the path real
    projects hit.
"""

from __future__ import annotations

import functools
from hashlib import sha256
import logging
import os
import re
import time
from uuid import uuid4
from json import JSONDecodeError
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.db.database import get_db
from app.models.user import User
from app.models.account_lifecycle import RevokedAccessToken

logger = logging.getLogger(__name__)

_LOCAL_IDENTITIES = {
    "local-fixture-1": ("00000000-0000-4000-8000-000000000001", "fixture1@example.invalid"),
    "local-fixture-2": ("00000000-0000-4000-8000-000000000002", "fixture2@example.invalid"),
}


class AuthError(HTTPException):
    def __init__(self, detail: str = "Not authenticated"):
        super().__init__(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=detail,
            headers={"WWW-Authenticate": "Bearer"},
        )


def _extract_bearer_token(authorization: Optional[str]) -> str:
    if not authorization:
        raise AuthError("Missing Authorization header")
    parts = authorization.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1].strip():
        raise AuthError("Malformed Authorization header; expected 'Bearer <token>'")
    return parts[1].strip()


_ASYMMETRIC_ALGS = ("ES256", "RS256")
_REQUIRED_CLAIMS = ("iss", "aud", "sub", "iat", "exp", "role")


@functools.lru_cache(maxsize=1)
def _get_jwks_client(supabase_url: str) -> jwt.PyJWKClient:
    return jwt.PyJWKClient(
        f"{supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json",
        cache_keys=False, cache_jwk_set=True, lifespan=300, timeout=5,
        cooldown_duration=30,
    )


def _validate_access_claims(claims: dict) -> None:
    """Apply the end-user/database contract after cryptographic verification."""
    sub = claims["sub"]
    if (
        not isinstance(sub, str) or not 1 <= len(sub) <= 64
        or any(char.isspace() or ord(char) < 32 or ord(char) == 127 for char in sub)
        or claims["role"] != "authenticated"
    ):
        raise AuthError("Invalid token")
    # Supabase issues whole-second NumericDates; never coerce strings or booleans.
    for name in ("iat", "exp", "nbf"):
        if name in claims and (
            not isinstance(claims[name], int) or isinstance(claims[name], bool) or claims[name] < 0
        ):
            raise AuthError("Invalid token")
    if claims["iat"] >= claims["exp"] or claims.get("nbf", 0) >= claims["exp"]:
        raise AuthError("Invalid token")
    email = claims.get("email")
    if email is not None and (
        not isinstance(email, str) or len(email) > 255
        or any(ord(char) < 32 or ord(char) == 127 for char in email)
    ):
        raise AuthError("Invalid token")


def _decode_supabase_jwt(token: str) -> dict:
    """Verify a Supabase access token and return its claims.

    Dispatches on the token's own `alg` header: HS256 against the shared
    secret, or ES256/RS256 against the project's JWKS. The JWKS branch never
    trusts the token to name its own key material beyond that — the actual
    signing key always comes from Supabase's own published key set, looked
    up by `kid`, so a forged `alg` header can't substitute an attacker-chosen
    key.
    """
    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except jwt.InvalidTokenError:
        raise AuthError("Invalid token") from None

    if not settings.SUPABASE_URL or not settings.SUPABASE_JWT_AUD.strip():
        logger.error("Authentication project or audience is not configured.")
        raise AuthError("Authentication is misconfigured on the server")

    try:
        if alg == "HS256":
            if not settings.SUPABASE_JWT_SECRET:
                logger.error("AUTH_ENABLED is True but SUPABASE_JWT_SECRET is not set.")
                raise AuthError("Authentication is misconfigured on the server")
            key = settings.SUPABASE_JWT_SECRET
            algorithms = ["HS256"]
        elif alg in _ASYMMETRIC_ALGS:
            signing_key = _get_jwks_client(settings.SUPABASE_URL).get_signing_key_from_jwt(token)
            if signing_key.algorithm_name != alg:
                raise AuthError("Invalid token")
            key = signing_key.key
            algorithms = _ASYMMETRIC_ALGS
        else:
            raise AuthError("Unsupported token signing algorithm")
        claims = jwt.decode(
            token, key, algorithms=algorithms,
            audience=settings.SUPABASE_JWT_AUD,
            issuer=f"{settings.SUPABASE_URL.rstrip('/')}/auth/v1",
            options={"require": list(_REQUIRED_CLAIMS)},
        )
        _validate_access_claims(claims)
        return claims
    except jwt.ExpiredSignatureError:
        raise AuthError("Token has expired")
    except (jwt.PyJWTError, JSONDecodeError):
        raise AuthError("Invalid token") from None


def _get_or_create_user(db: Session, sub: str, email: Optional[str]) -> User:
    """Look up the local user for a Supabase `sub`, creating it on first sight."""
    user = db.query(User).filter(User.supabase_user_id == sub).first()
    if user is None:
        user = User(supabase_user_id=sub, email=email)
        db.add(user)
        try:
            db.commit()
            db.refresh(user)
            logger.info("Provisioned authenticated user")
        except IntegrityError:
            db.rollback()
            user = db.query(User).filter(User.supabase_user_id == sub).one_or_none()
            if user is None:
                raise
    if user.is_disabled:
        raise AuthError("Account is unavailable")
    if email and user.email != email:
        user.email = email
        db.commit()
    return user


def _decode_local_identity(token: str) -> dict:
    if (
        settings.APP_ENV not in {"development", "test"}
        or not settings.AUTH_ENABLED
        or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true"
    ):
        raise AuthError("Local identity is unavailable")
    parts = token.split('.')
    if len(parts) != 1:
        epoch = settings.LOCAL_BROWSER_SESSION_EPOCH
        expected_parts = 4 if epoch else 3
        if (len(parts) != expected_parts or not re.fullmatch(r'[0-9]{10}', parts[1])
                or not re.fullmatch(r'[a-f0-9]{32}', parts[-1])
                or (epoch and parts[2] != epoch)):
            raise AuthError("Invalid local identity")
        now = int(time.time())
        if not now < int(parts[1]) <= now + 3600:
            raise AuthError("Local session expired")
    identity = _LOCAL_IDENTITIES.get(parts[0])
    if identity is None:
        raise AuthError("Invalid local identity")
    return {"sub": identity[0], "email": identity[1]}


def create_local_browser_session(account: str) -> dict:
    """Non-secret synthetic adapter only; never a production credential issuer.

    Nonces distinguish local browser logins so rejecting one session does not
    permanently reject the native fixture or every future login for that user.
    These tokens intentionally have no real-user authentication strength.
    """
    if (settings.APP_ENV not in {'development', 'test'}
            or not settings.AUTH_ENABLED or not settings.LOCAL_IDENTITY_ENABLED
            or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true'):
        raise HTTPException(status_code=404, detail='Not found')
    key = {'first': 'local-fixture-1', 'second': 'local-fixture-2'}[account]
    expires_at = int(time.time()) + 3600
    subject, email = _LOCAL_IDENTITIES[key]
    epoch = settings.LOCAL_BROWSER_SESSION_EPOCH
    suffix = f'{epoch}.' if epoch else ''
    return {'access_token': f'{key}.{expires_at}.{suffix}{uuid4().hex}', 'expires_at': expires_at,
            'user_id': subject, 'email': email}


def get_current_user(
    db: Session = Depends(get_db),
    authorization: Optional[str] = Header(default=None),
) -> Optional[User]:
    """
    Resolve the authenticated user.

    Returns None in legacy mode (AUTH_ENABLED False). Raises 401 when auth is
    enabled and the token is missing or invalid.
    """
    if not settings.AUTH_ENABLED:
        return None

    token = _extract_bearer_token(authorization)
    claims = _decode_local_identity(token) if settings.LOCAL_IDENTITY_ENABLED else _decode_supabase_jwt(token)
    from app.services.account_barrier import account_barrier
    account_barrier(db, claims['sub'])
    digest = sha256(token.encode()).hexdigest()
    if db.get(RevokedAccessToken, digest) is not None:
        raise AuthError("Session is no longer active")
    user = _get_or_create_user(db, claims["sub"], claims.get("email"))
    # Provisioning/profile updates may commit and release the first barrier.
    account_barrier(db, claims['sub'])
    db.refresh(user)
    if user.is_disabled:
        raise AuthError('Account is unavailable')
    return user


def get_current_user_id(
    user: Optional[User] = Depends(get_current_user),
) -> Optional[int]:
    """
    Convenience dependency: the current user's internal id, or None in legacy
    mode. Services treat a None user_id as 'unscoped' (legacy single-user).
    """
    return user.id if user is not None else None
