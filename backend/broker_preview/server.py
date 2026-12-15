"""One local operator, one active comparison. Never mounted by app.main."""
import asyncio
import json
import secrets
import time
from dataclasses import dataclass
from datetime import datetime
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from . import kite, samples
from .access import CALLBACK_PATH, ORIGIN, Personal
from .holdings import reconcile

LIFETIME = 15 * 60
ATTEMPT = 5 * 60
COOKIE = "pinsight_kite_preview"
DENIED = "Session unavailable. Return to the original browser or restart the preview."


class PrivateHeaders(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        allowed = request.headers.getlist("host") == [ORIGIN.split("//")[1]]
        if request.method == "POST":
            allowed &= (
                request.headers.getlist("origin") == [ORIGIN]
                and request.headers.get("content-type") == "application/json"
                and request.headers.get("x-preview") == "1"
            )
        try:
            result = await call_next(request) if allowed else Response(status_code=403)
        except Exception:
            result = JSONResponse(
                {"error": "Request failed. Restart the preview."}, status_code=500
            )
        result.headers.update(
            {
                "Cache-Control": "private, no-store",
                "Referrer-Policy": "no-referrer",
                "X-Content-Type-Options": "nosniff",
                "Content-Security-Policy": (
                    "default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; "
                    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
                ),
                "Cross-Origin-Opener-Policy": "same-origin",
                "Cross-Origin-Resource-Policy": "same-origin",
            }
        )
        return result


@dataclass(repr=False)
class Attempt:
    state: str
    deadline: float
    case: str
    sample_token: str
    baseline: dict | None


class Preview:
    def __init__(self, personal: Personal | None, store=None):
        self.demo = personal is None
        self.store = store if self.demo else None
        self.plan = None
        self.case = None
        self.profile = personal or samples.SAMPLE
        self.unlocked = False
        self.sid = ""
        self.deadline = 0.0
        self.attempt: Attempt | None = None
        self.fetch: asyncio.Task | None = None
        self.error = ""
        self.report = None

    def clear(self, sid):
        if sid == self.sid:
            self.sid = ""
            self.report = self.attempt = None
            self.plan = self.case = None
            self.error = ""
            if self.fetch:
                self.fetch.cancel()
                self.fetch = None

    def active(self, request):
        if time.monotonic() >= self.deadline:
            self.clear(self.sid)
        return bool(self.sid) and request.cookies.get(COOKIE) == self.sid

    async def action(self, request):
        operation = request.path_params["operation"]
        try:
            body = bytearray()
            async for chunk in request.stream():
                body.extend(chunk)
                if len(body) > 1024:
                    return Response(status_code=413)
            data = json.loads(body)
            if not isinstance(data, dict):
                raise ValueError
        except (ValueError, RecursionError):
            return Response(status_code=400)

        active = self.active(request)
        if operation == "view":
            saved = self.store.read() if self.store else None
            summary = {k: v for k, v in saved.items() if k != "report"} if saved else None
            if not active:
                return JSONResponse(
                    dict(
                        demo=self.demo,
                        locked=True,
                        ended=self.unlocked and not self.demo,
                        **({"saved": summary, "storage": True} if self.store else {}),
                    )
                )
            return JSONResponse(
                dict(
                    demo=self.demo,
                    locked=False,
                    account="••••" + self.profile.owner[-2:],
                    report=self.report,
                    saved=summary,
                    storage=bool(self.store),
                    plan=self.plan,
                    error=self.error,
                    running=self.fetch is not None,
                    pending=self.attempt is not None,
                    seconds=max(1, int(self.deadline - time.monotonic()) + 1),
                )
            )
        if operation == "open":
            if self.sid and not active:
                return JSONResponse({"error": DENIED}, 403)
            if not self.demo and (
                self.unlocked
                or not secrets.compare_digest(
                    str(data.get("code", "")).encode(), self.profile.unlock.encode()
                )
            ):
                return JSONResponse(
                    {"error": "Check the local unlock code or restart the preview."}, 403
                )
            if not active:
                self.unlocked = True
                self.sid = secrets.token_urlsafe(32)
                self.deadline = time.monotonic() + LIFETIME
                asyncio.get_running_loop().call_later(LIFETIME, self.clear, self.sid)
            response = JSONResponse({})
            response.set_cookie(COOKIE, self.sid, path="/kite", httponly=True, samesite="lax")
            return response
        if not active:
            return JSONResponse({"error": DENIED}, 403)
        if operation == "clear":
            self.clear(self.sid)
            response = JSONResponse({})
            response.delete_cookie(COOKIE, path="/kite")
            return response
        if operation == "status":
            return JSONResponse({"comparison": self.report["id"] if self.report else None})
        if self.store and operation == "load" and self.fetch is None:
            saved = self.store.read()
            if not saved:
                return JSONResponse({"error": "No saved sample yet."}, 409)
            self.attempt = self.case = None
            self.error = ""
            self.report = dict(
                saved["report"], id=secrets.token_urlsafe(16), fetched=saved["saved"]
            )
            self.plan = dict(done="Saved portfolio", version=saved["version"])
            return JSONResponse({})
        if self.store and operation == "save" and self.report and self.case:
            from .storage import Conflict

            report = self.report
            if (
                data.get("id") != report["id"]
                or data.get("confirmed") is not True
                or data.get("count") != report["count"]
                or data.get("matched") != [r["index"] for r in report["rows"]]
            ):
                return JSONResponse({"error": "Review every row in the latest comparison."}, 409)
            if self.plan.get("done"):
                return JSONResponse({})
            try:
                saved = self.store.save(self.case, report, self.plan["version"])
            except Conflict:
                return JSONResponse(
                    {"error": "Comparison incomplete or superseded. Start a new import."}, 409
                )
            except Exception:
                return JSONResponse(
                    {"error": "Could not confirm the save. Reopen saved holdings before retrying."},
                    503,
                )
            label = (
                "Portfolio saved"
                if not self.plan["version"]
                else ("Changes saved" if self.plan["changes"] else "Already up to date")
            )
            self.plan = dict(done=label, version=saved["version"])
            return JSONResponse({})
        if operation == "start" and self.fetch is None and data.get("consent") is True:
            case = data.get("case", "")
            if (self.demo and case not in samples.SCENARIOS) or (not self.demo and case != ""):
                return Response(status_code=400)
            state = secrets.token_urlsafe(32)
            baseline = self.store.read() if self.store else None
            self.attempt = Attempt(
                state, time.monotonic() + ATTEMPT, case, secrets.token_urlsafe(20), baseline
            )
            self.plan = self.case = None
            self.error = ""
            self.report = None
            target = (
                "/sample?" + urlencode({"state": state})
                if self.demo
                else kite.login_url(self.profile.key, state)
            )
            return JSONResponse({"target": target})
        if (
            operation == "sample"
            and self.demo
            and self.attempt
            and self.attempt.state == data.get("state")
        ):
            params = dict(state=self.attempt.state, status="failure")
            if data.get("allow") is True:
                params.update(status="success", request_token=self.attempt.sample_token)
            return JSONResponse({"target": CALLBACK_PATH + "?" + urlencode(params)})
        return JSONResponse({"error": "This attempt is unavailable. Start again."}, 409)

    async def callback(self, request):
        # The top-level navigation back from Kite has a Lax HTTP-only cookie.
        # Consume synchronously before any I/O, even if the exchange later fails.
        attempt = self.attempt
        params = request.query_params
        if (
            request.method != "GET"
            or not self.active(request)
            or not attempt
            or params.getlist("state") != [attempt.state]
        ):
            return RedirectResponse("/invalid", 303)
        self.attempt = None
        sid = self.sid
        try:
            if time.monotonic() >= attempt.deadline:
                raise kite.KiteError("Sign-in expired. Start again.")
            token = kite.callback_token(params, attempt.state)
            transport = samples.simulated(attempt.case, attempt.sample_token) if self.demo else None
            self.fetch = asyncio.create_task(kite.retrieve(self.profile, token, transport))
            rows = await self.fetch
            if self.sid == sid and self.active(request):
                self.report = reconcile(rows)
                self.report["id"] = secrets.token_urlsafe(16)
                self.report["fetched"] = datetime.now(ZoneInfo("Asia/Kolkata")).strftime(
                    "%d %b %Y · %H:%M:%S IST"
                )
                if self.store and not self.report["flagged"] and self.report["count"]:
                    from .storage import changes

                    self.case = attempt.case
                    self.plan = dict(
                        version=attempt.baseline["version"] if attempt.baseline else 0,
                        changes=changes(attempt.baseline, self.report),
                    )
        except asyncio.CancelledError:
            if self.sid == sid:
                raise
        except kite.KiteError as exc:
            if self.sid == sid:
                self.error = str(exc)
        except Exception:
            if self.sid == sid:
                self.report = None
                self.error = "Could not check this response. Start again."
        finally:
            if self.sid == sid:
                self.fetch = None
        return RedirectResponse("/", 303)


def make_app(personal: Personal | None, assets: dict[str, bytes], store=None):
    preview = Preview(personal, store)

    async def static(request):
        name = request.url.path
        if name == "/sample" and personal is not None:
            return Response(status_code=404)
        if name in ("/", "/sample", "/invalid"):
            name = "/index.html"
        media = {
            "/index.html": "text/html",
            "/preview.js": "text/javascript",
            "/preview.css": "text/css",
        }
        return Response(assets[name], media_type=media[name])

    return Starlette(
        routes=[
            Route(CALLBACK_PATH, preview.callback),
            Route("/kite/{operation}", preview.action, methods=["POST"]),
            *(
                Route(path, static)
                for path in ("/", "/sample", "/invalid", "/preview.js", "/preview.css")
            ),
        ],
        middleware=[Middleware(PrivateHeaders)],
    )
