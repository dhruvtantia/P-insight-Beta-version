"""Exercise the two synthetic accounts through the host-accessible API."""

import json
from urllib.error import HTTPError
from urllib.request import Request, urlopen

BASE = "http://127.0.0.1:58000/api/v1/portfolios/"


def request(path, token=None):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        with urlopen(Request(BASE + path, headers=headers), timeout=5) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, None


def main():
    assert request("")[0] == 401
    assert request("", "local-fixture-unknown")[0] == 401
    first_status, first = request("", "local-fixture-1")
    second_status, second = request("", "local-fixture-2")
    assert first_status == second_status == 200
    first_ids = {item["id"] for item in first["portfolios"]}
    second_ids = {item["id"] for item in second["portfolios"]}
    assert len(first_ids) == len(second_ids) == 1
    assert first_ids.isdisjoint(second_ids)
    assert request(str(next(iter(first_ids))), "local-fixture-2")[0] == 404
    assert request(str(next(iter(second_ids))), "local-fixture-1")[0] == 404
    account_url = "http://127.0.0.1:58000/api/v1/account/requests/export"
    headers = {"Authorization": "Bearer local-fixture-1"}
    with urlopen(Request(account_url, headers=headers, method="POST"), timeout=5) as response:
        first_request = json.load(response)
        assert response.status == 202 and first_request["status"] == "pending"
    with urlopen(Request(account_url, headers=headers, method="POST"), timeout=5) as response:
        assert json.load(response)["id"] == first_request["id"]
    with urlopen(Request(
        "http://127.0.0.1:58000/api/v1/account/requests",
        headers={"Authorization": "Bearer local-fixture-2"},
    ), timeout=5) as response:
        assert first_request["id"] not in {row["id"] for row in json.load(response)}
    print("Synthetic local identity isolation passed")


if __name__ == "__main__":
    main()
