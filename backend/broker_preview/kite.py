"""Kite v3. No general-purpose URL, order API, persistence or automatic retries."""
import asyncio
import hashlib
import json
import re
import secrets
from decimal import Decimal
from urllib.parse import urlencode

import httpx

from .access import Personal

API = "https://api.kite.trade"
LOGIN = "https://kite.zerodha.com/connect/login"
TOKEN = re.compile(r"[A-Za-z0-9_-]{6,512}")
BAD_RESPONSE = "Kite sent incomplete or unexpected data. No holdings were accepted. Try again."


class KiteError(Exception):
    """Only fixed text safe to show to the owner."""


def login_url(key: str, state: str) -> str:
    return (
        LOGIN
        + "?"
        + urlencode({"v": 3, "api_key": key, "redirect_params": urlencode({"state": state})})
    )


def _unique(pairs):
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError
    return obj


def _invalid(_):
    raise ValueError


async def _read(response: httpx.Response):
    if response.status_code == 429:
        raise KiteError("Kite is limiting requests. Wait a minute before signing in again.")
    if response.status_code in (400, 401, 403):
        raise KiteError("Kite declined or expired the session. Check the app and sign in again.")
    if response.status_code >= 500:
        raise KiteError("Kite is temporarily unavailable. Try again later.")
    if (
        response.status_code != 200
        or response.headers.get("content-type", "").split(";")[0] != "application/json"
    ):
        raise KiteError(BAD_RESPONSE)
    body = bytearray()
    async for chunk in response.aiter_bytes():
        if len(body) + len(chunk) > 4_000_000:
            raise KiteError(BAD_RESPONSE)
        body.extend(chunk)
    try:
        obj = json.loads(
            body, parse_float=Decimal, parse_constant=_invalid, object_pairs_hook=_unique
        )
    except (ValueError, RecursionError, ArithmeticError):
        raise KiteError(BAD_RESPONSE) from None
    if not isinstance(obj, dict) or obj.get("status") != "success" or "data" not in obj:
        raise KiteError(BAD_RESPONSE)
    # The holdings endpoint returns a single array. Never silently accept pagination.
    if any(
        key in obj for key in ("next", "cursor", "next_page", "has_more", "partial", "pagination")
    ):
        raise KiteError(BAD_RESPONSE)
    if isinstance(obj["data"], list) and obj.get("total", len(obj["data"])) != len(obj["data"]):
        raise KiteError(BAD_RESPONSE)
    return obj["data"]


async def retrieve(
    profile: Personal, request_token: str, transport: httpx.AsyncBaseTransport | None = None
) -> list:
    if not TOKEN.fullmatch(request_token):
        raise KiteError("The sign-in link is invalid. Start again.")
    checksum = hashlib.sha256((profile.key + request_token + profile.secret).encode()).hexdigest()
    try:
        async with asyncio.timeout(20), httpx.AsyncClient(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=8,
            headers={"X-Kite-Version": "3", "Accept-Encoding": "identity"},
        ) as client:
            async with client.stream(
                "POST",
                API + "/session/token",
                data={"api_key": profile.key, "request_token": request_token, "checksum": checksum},
            ) as response:
                session = await _read(response)
            if (
                not isinstance(session, dict)
                or session.get("broker") != "ZERODHA"
                or session.get("api_key") != profile.key
            ):
                raise KiteError(BAD_RESPONSE)
            if session.get("user_id") != profile.owner:
                raise KiteError(
                    "Different Kite account. No holdings requested. Sign in with the expected account."
                )
            access = session.get("access_token")
            if not isinstance(access, str) or not TOKEN.fullmatch(access):
                raise KiteError(BAD_RESPONSE)
            async with client.stream(
                "GET",
                API + "/portfolio/holdings",
                headers={"Authorization": f"token {profile.key}:{access}"},
            ) as response:
                data = await _read(response)
            if not isinstance(data, list) or len(data) > 5000:
                raise KiteError(BAD_RESPONSE)
            return data
    except (httpx.HTTPError, OSError, TimeoutError):
        raise KiteError("Could not reach Kite. Check your connection and sign in again.") from None


def callback_token(params, state: str) -> str:
    if len(params.getlist("state")) != 1 or not secrets.compare_digest(
        params["state"].encode(), state.encode()
    ):
        raise KiteError("This return link does not match. Start again.")
    if (
        params.getlist("status") not in ([], ["success"])
        or "error" in params
        or params.getlist("action") not in ([], ["login"])
    ):
        raise KiteError("Sign-in cancelled or declined. No holdings requested.")
    if len(params.getlist("request_token")) != 1:
        raise KiteError("Missing or ambiguous sign-in result. Start again.")
    return params["request_token"]
