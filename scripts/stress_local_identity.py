"""Synthetic-only concurrent ownership and account-request rehearsal."""

import json
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:58000/api/v1"


def call(path, token, method="GET"):
    request = Request(
        BASE + path, method=method,
        headers={"Authorization": f"Bearer local-fixture-{token}"},
    )
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response) if response.status != 204 else None
    except HTTPError as error:
        return error.code, None


def main():
    first = call("/portfolios/", 1)[1]["portfolios"][0]["id"]
    second = call("/portfolios/", 2)[1]["portfolios"][0]["id"]
    second_requests_before = call("/account/requests", 2)[1]
    assert first != second

    def check(number):
        token = 1 + number % 2
        own_id, other_id = (first, second) if token == 1 else (second, first)
        status, body = call("/portfolios/", token)
        assert status == 200 and [p["id"] for p in body["portfolios"]] == [own_id]
        assert call(f"/portfolios/{other_id}", token)[0] == 404
        assert call(f"/upload/status?portfolio_id={other_id}", token)[0] == 404

    with ThreadPoolExecutor(max_workers=16) as pool:
        list(pool.map(check, range(100)))
        requests = list(pool.map(
            lambda _: call("/account/requests/export", 1, method="POST"), range(32)
        ))
    assert {status for status, _ in requests} == {202}
    assert len({body["id"] for _, body in requests}) == 1
    assert call("/account/requests", 2)[1] == second_requests_before
    print("Synthetic identity stress passed: 300 owner checks and 32 idempotent requests")


if __name__ == "__main__":
    main()
