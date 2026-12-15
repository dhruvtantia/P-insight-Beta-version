"""Fictional Kite-shaped payloads. Even the token exchange stays in process."""
from urllib.parse import parse_qs

import httpx

from .access import Personal

SAMPLE = Personal("demo_app", "fiction_only", "DE0001")
SCENARIOS = ("balanced", "changed", "review", "empty", "different", "unavailable")


def holdings(case):
    base = dict(
        exchange="NSE",
        product="CNC",
        t1_quantity=0,
        used_quantity=0,
        collateral_quantity=0,
        discrepancy=False,
        short_quantity=0,
        mtf={"quantity": 0, "used_quantity": 0},
    )
    a = dict(
        base,
        tradingsymbol="SAMPLE-A",
        isin="INE000X01006",
        quantity=2,
        realised_quantity=2,
        average_price=100,
        last_price=120,
        pnl=40,
    )
    b = dict(
        base,
        tradingsymbol="SAMPLE-B",
        exchange="BSE",
        isin="INE000X01014",
        quantity=4,
        realised_quantity=4,
        t1_quantity=1,
        collateral_quantity=2,
        average_price=80,
        last_price=75,
        pnl=-25,
    )
    if case == "empty":
        return []
    if case == "changed":
        return [
            dict(a, quantity=3, realised_quantity=3, last_price=125, pnl=75),
            dict(
                a,
                tradingsymbol="SAMPLE-C",
                isin="INE000X01022",
                average_price=90,
                last_price=85,
                pnl=-10,
            ),
        ]
    if case == "review":
        return [
            a,
            dict(b, last_price=0, pnl=None),
            dict(a, tradingsymbol="SAMPLE-C", isin="INE000X01022", mtf={"quantity": 4}),
            dict(b, tradingsymbol="SAMPLE-D", isin="", discrepancy=True),
        ]
    return [a, b]


def simulated(case: str, token: str) -> httpx.MockTransport:
    def handle(request):
        if request.method == "POST" and request.url.path == "/session/token":
            if parse_qs(request.content.decode()).get("request_token") != [token]:
                return httpx.Response(403)
            data = dict(
                broker="ZERODHA",
                user_id="DE0002" if case == "different" else SAMPLE.owner,
                api_key=SAMPLE.key,
                access_token="temporary_sample",
            )
        elif request.method == "GET" and request.url.path == "/portfolio/holdings":
            if case == "unavailable":
                return httpx.Response(503)
            data = holdings(case)
        else:
            raise AssertionError("Unexpected API call")
        return httpx.Response(200, json={"status": "success", "data": data})

    return httpx.MockTransport(handle)
