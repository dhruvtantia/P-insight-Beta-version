import hashlib
import json
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from starlette.testclient import TestClient

from broker_preview import kite, server
from broker_preview.holdings import reconcile
from broker_preview.samples import holdings
from broker_preview.access import CALLBACK_PATH, ORIGIN, Personal

PROFILE = Personal("example_key", "example_secret", "AB0099")
HEADERS = {"Origin": ORIGIN, "X-Preview": "1"}
SESSION = dict(
    api_key=PROFILE.key, user_id=PROFILE.owner, broker="ZERODHA", access_token="temporary_token"
)


def client(profile=PROFILE):
    return TestClient(
        server.make_app(profile, {"/index.html": b"test"}),
        base_url=ORIGIN,
        follow_redirects=False,
        headers=HEADERS,
    )


def post(browser, operation, **data):
    return browser.post("/kite/" + operation, json=data)


def start(browser):
    opened = post(browser, "open", code=PROFILE.unlock)
    assert opened.status_code == 200
    assert "httponly" in opened.headers["set-cookie"].lower()
    assert "samesite=lax" in opened.headers["set-cookie"].lower()
    target = post(browser, "start", consent=True).json()["target"]
    assert target.startswith("https://kite.zerodha.com/connect/login?")
    params = parse_qs(urlsplit(target).query)
    state = parse_qs(params["redirect_params"][0])["state"][0]
    assert params == {"api_key": [PROFILE.key], "v": ["3"], "redirect_params": ["state=" + state]}
    assert len(state) >= 32
    return state


def callback(browser, state, **extra):
    return browser.get(CALLBACK_PATH, params=dict(state=state, request_token="test_return") | extra)


@pytest.fixture(autouse=True)
def never_live(monkeypatch):
    async def fail(*args, **kwargs):
        pytest.fail("Unexpected network request")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", fail)


@pytest.mark.asyncio
async def test_only_exchange_and_holdings_no_redirects_or_secrets():
    calls = []

    def respond(req):
        calls.append((req.method, str(req.url)))
        assert req.headers["X-Kite-Version"] == "3"
        if len(calls) == 1:
            expected = hashlib.sha256(b"example_keytest_returnexample_secret").hexdigest()
            assert parse_qs(req.content.decode()) == {
                "api_key": ["example_key"],
                "request_token": ["test_return"],
                "checksum": [expected],
            }
            return httpx.Response(200, json={"status": "success", "data": SESSION})
        assert req.headers["Authorization"] == "token example_key:temporary_token"
        return httpx.Response(200, json={"status": "success", "data": [{"quantity": 4}]})

    assert await kite.retrieve(PROFILE, "test_return", httpx.MockTransport(respond)) == [
        {"quantity": 4}
    ]
    assert calls == [
        ("POST", "https://api.kite.trade/session/token"),
        ("GET", "https://api.kite.trade/portfolio/holdings"),
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "bad",
    [
        dict(user_id="OTHER1"),
        dict(broker="OTHER"),
        dict(api_key="other"),
        dict(access_token=None),
        dict(access_token="a\nb"),
    ],
)
async def test_wrong_identity_never_reads(bad):
    def respond(req):
        assert req.url.path == "/session/token"
        return httpx.Response(200, json={"status": "success", "data": SESSION | bad})

    with pytest.raises(kite.KiteError):
        await kite.retrieve(PROFILE, "test_return", httpx.MockTransport(respond))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [
        302,
        400,
        401,
        403,
        429,
        500,
        503,
        "timeout",
        "bad",
        "duplicate",
        "partial",
        "count",
        "paged",
        "null",
        "nonfinite",
        "deep",
        "oversize",
    ],
)
async def test_holdings_fail_closed(kind):
    calls = []

    def respond(req):
        calls.append(req.url.host)
        if len(calls) == 1:
            return httpx.Response(200, json={"status": "success", "data": SESSION})
        if isinstance(kind, int):
            return httpx.Response(
                kind, headers={"Location": "https://invalid.invalid"}, text="private_error"
            )
        if kind == "timeout":
            raise httpx.ReadTimeout("private_error")
        body = {
            "bad": "not-json",
            "duplicate": '{"status":"success","data":[1],"data":[]}',
            "partial": '{"status":"success","data":[],"partial":true}',
            "count": '{"status":"success","data":[],"total":2}',
            "paged": '{"status":"success","data":[],"next_page":"other"}',
            "null": '{"status":"success","data":null}',
            "nonfinite": '{"status":"success","data":[NaN]}',
            "deep": "[" * 3000,
            "oversize": " " * 4_000_001,
        }[kind]
        return httpx.Response(200, text=body, headers={"Content-Type": "application/json"})

    with pytest.raises(kite.KiteError) as error:
        await kite.retrieve(PROFILE, "test_return", httpx.MockTransport(respond))
    assert "private_error" not in str(error.value)
    assert calls == ["api.kite.trade"] * 2


def test_private_entry_and_origin():
    with client() as browser:
        assert browser.get("/sample").status_code == 404
        assert browser.get("/").headers["referrer-policy"] == "no-referrer"
        assert browser.get("/", headers={"Host": "outside"}).status_code == 403
        assert (
            browser.post(
                "/kite/view", json={}, headers={"Origin": "http://127.0.0.1:3009"}
            ).status_code
            == 403
        )
        assert browser.post("/kite/view", json={}, headers={"X-Preview": ""}).status_code == 403
        assert post(browser, "start", consent=True).status_code == 403
        assert post(browser, "open", code="incorrect").status_code == 403
        assert post(browser, "open", code=PROFILE.unlock).status_code == 200
        assert post(browser, "start", consent=False).status_code == 409
        assert post(browser, "start", consent=True, case="balanced").status_code == 400
        assert post(browser, "sample").status_code == 409
        assert post(browser, "clear").status_code == 200
        assert post(browser, "open", code=PROFILE.unlock).status_code == 403


def test_single_use_browser_binding_and_late_returns(monkeypatch):
    seen = []

    async def failed(profile, token, transport):
        seen.append(token)
        assert transport is None
        raise RuntimeError("do-not-expose")

    monkeypatch.setattr(kite, "retrieve", failed)
    with client() as browser:
        state = start(browser)
        sid = browser.cookies.get(server.COOKIE)
        browser.cookies.clear()
        assert callback(browser, state).headers["location"] == "/invalid"
        browser.cookies.set(server.COOKIE, sid, path="/kite")
        assert callback(browser, "invalid").headers["location"] == "/invalid"
        assert callback(browser, [state, state]).headers["location"] == "/invalid"
        assert not seen
        result = callback(browser, state)
        assert result.status_code == 303 and result.headers["location"] == "/"
        assert "no-store" in result.headers["cache-control"]
        assert callback(browser, state).headers["location"] == "/invalid"
        assert seen == ["test_return"]
        view = post(browser, "view")
        assert view.json()["error"]
        for private in (
            PROFILE.key,
            PROFILE.secret,
            PROFILE.owner,
            sid,
            "do-not-expose",
            "test_return",
            state,
        ):
            assert private not in view.text


@pytest.mark.parametrize(
    "extra",
    [
        dict(status="failure"),
        dict(action="logout"),
        dict(error="private"),
        dict(request_token=["test_return", "second"]),
        dict(request_token=""),
    ],
)
def test_cancellation_or_ambiguous_return(extra):
    with client() as browser:
        state = start(browser)
        assert callback(browser, state, **extra).headers["location"] == "/"
        view = post(browser, "view").json()
        assert view["error"] and not view["pending"] and view["report"] is None
        assert "private" not in json.dumps(view)


def test_expired_login_and_expired_browser(monkeypatch):
    with client() as browser:
        state = start(browser)
        now = server.time.monotonic()

        class Clock:
            monotonic = staticmethod(lambda: now + server.ATTEMPT + 1)

        monkeypatch.setattr(server, "time", Clock)
        callback(browser, state)
        assert "expired" in post(browser, "view").json()["error"]
        now += server.LIFETIME
        assert post(browser, "view").json()["ended"]
        assert post(browser, "start", consent=True).status_code == 403


@pytest.mark.parametrize("case", ["balanced", "review", "empty", "different", "unavailable"])
def test_full_sample_round_trip(case, monkeypatch):
    def no_network(*a, **kw):
        pytest.fail("unexpected network access")

    monkeypatch.setattr(kite.httpx.AsyncHTTPTransport, "handle_async_request", no_network)
    with client(None) as browser:
        post(browser, "open")
        target = post(browser, "start", case=case, consent=True).json()["target"]
        state = parse_qs(urlsplit(target).query)["state"][0]
        callback_url = post(browser, "sample", state=state, allow=True).json()["target"]
        assert browser.get(callback_url).headers["location"] == "/"
        view = post(browser, "view").json()
        if case in ("different", "unavailable"):
            assert view["error"] and not view["report"]
        else:
            expected = reconcile(holdings(case))
            assert view["report"].pop("id") == post(browser, "status").json()["comparison"]
            assert view["report"].pop("fetched").endswith("IST")
            assert view["report"] == expected
        assert browser.get(callback_url).headers["location"] == "/invalid"
        post(browser, "clear")
        assert post(browser, "view").json() == dict(locked=True, demo=True, ended=False)


def test_personal_callback_uses_verified_owner_without_publishing_secrets(monkeypatch):
    async def fetch(profile, token, transport):
        assert profile is PROFILE and token == "test_return" and transport is None
        return [dict(r, private="never_return") for r in holdings("balanced")]

    monkeypatch.setattr(kite, "retrieve", fetch)
    with client() as browser:
        state = start(browser)
        assert callback(browser, state).headers["location"] == "/"
        view = post(browser, "view")
        assert view.json()["report"]["value"] == "615.00" and view.json()["account"] == "••••99"
        for field in (
            PROFILE.owner,
            PROFILE.key,
            PROFILE.secret,
            PROFILE.unlock,
            "never_return",
            state,
            "test_return",
        ):
            assert field not in view.text


def test_newer_consent_supersedes_old_callback(monkeypatch):
    seen = []

    async def fetch(profile, token, transport):
        seen.append(token)
        return []

    monkeypatch.setattr(kite, "retrieve", fetch)
    with client() as browser:
        first = start(browser)
        url = post(browser, "start", consent=True).json()["target"]
        second = parse_qs(parse_qs(urlsplit(url).query)["redirect_params"][0])["state"][0]
        assert first != second
        assert callback(browser, first).headers["location"] == "/invalid"
        assert callback(browser, second).headers["location"] == "/"
        assert seen == ["test_return"]


@pytest.mark.asyncio
async def test_clear_cancels_a_pending_request_and_no_late_publication(monkeypatch):
    import asyncio

    entered = asyncio.Event()
    cancelled = asyncio.Event()

    async def wait_for_clear(*args):
        entered.set()
        try:
            await asyncio.sleep(5)
        finally:
            cancelled.set()

    monkeypatch.setattr(kite, "retrieve", wait_for_clear)
    transport = httpx.ASGITransport(app=server.make_app(PROFILE, {}))
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN, headers=HEADERS) as browser:
        await browser.post("/kite/open", json={"code": PROFILE.unlock})
        url = (await browser.post("/kite/start", json={"consent": True})).json()["target"]
        state = parse_qs(parse_qs(urlsplit(url).query)["redirect_params"][0])["state"][0]
        params = dict(state=state, request_token="test_return")
        pending = asyncio.create_task(browser.get(CALLBACK_PATH, params=params))
        await asyncio.wait_for(entered.wait(), 2)
        assert (await browser.get(CALLBACK_PATH, params=params)).headers["location"] == "/invalid"
        assert (await browser.post("/kite/start", json={"consent": True})).status_code == 409
        await browser.post("/kite/clear", json={})
        assert (await asyncio.wait_for(pending, 2)).status_code == 303
        assert cancelled.is_set()
        assert (await browser.post("/kite/view", json={})).json()["ended"]
