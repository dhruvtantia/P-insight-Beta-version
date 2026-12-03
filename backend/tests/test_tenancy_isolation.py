"""
Integration tests proving multi-user data isolation when AUTH_ENABLED.

Two authenticated users must never see each other's portfolios or watchlist
items through the API. Unauthenticated requests must be rejected.
"""

import time

import jwt
import pytest

from app.core.config import settings

_SECRET = "tenancy-isolation-test-secret-0000000000"


def _tok(sub: str) -> dict:
    now = int(time.time())
    token = jwt.encode(
        {"sub": sub, "email": f"{sub}@example.com", "aud": "authenticated",
         "iss": "https://auth.example.invalid/auth/v1", "iat": now, "exp": now + 300,
         "role": "authenticated"},
        _SECRET,
        algorithm="HS256",
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _enable_auth(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", _SECRET)
    monkeypatch.setattr(settings, "SUPABASE_JWT_AUD", "authenticated")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://auth.example.invalid")
    yield


def test_unauthenticated_request_is_rejected(client):
    resp = client.get("/api/v1/portfolios/")
    assert resp.status_code == 401


def test_local_fixture_identities_isolate_real_api_routes(client, monkeypatch):
    monkeypatch.setattr(settings, "LOCAL_IDENTITY_ENABLED", True)
    monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
    alice = {"Authorization": "Bearer local-fixture-1"}
    bob = {"Authorization": "Bearer local-fixture-2"}
    created = client.post("/api/v1/portfolios/", json={"name": "Alice Local"}, headers=alice)
    assert created.status_code == 200, created.text
    alice_id = created.json()["id"]
    assert client.get("/api/v1/portfolios/", headers=bob).json()["portfolios"] == []
    assert client.get(f"/api/v1/portfolios/{alice_id}", headers=bob).status_code == 404
    assert client.patch(
        f"/api/v1/portfolios/{alice_id}/rename", json={"name": "Stolen"}, headers=bob
    ).status_code == 404
    assert client.get(f"/api/v1/portfolios/{alice_id}", headers=alice).json()["name"] == "Alice Local"
    assert client.get("/api/v1/portfolios/", headers={"Authorization": "Bearer local-fixture-3"}).status_code == 401


def test_broker_connection_lookup_rejects_foreign_portfolio(client, monkeypatch):
    monkeypatch.setattr(settings, "FEATURE_BROKER_SYNC", True)
    monkeypatch.setattr(settings, "BROKER_SYNC_ENABLED", True)
    alice = _tok("alice")
    bob = _tok("bob")
    alice_id = client.post("/api/v1/portfolios/", json={"name": "Alice"}, headers=alice).json()["id"]
    assert client.get(f"/api/v1/brokers/{alice_id}/connection", headers=alice).status_code == 200
    assert client.get(f"/api/v1/brokers/{alice_id}/connection", headers=bob).status_code == 404
    assert client.get("/api/v1/brokers/999999/connection", headers=bob).status_code == 404


@pytest.mark.parametrize("path", [
    "/api/v1/portfolios/{id}/history",
    "/api/v1/portfolios/{id}/history/benchmark",
    "/api/v1/portfolios/{id}/holdings/status",
    "/api/v1/portfolios/{id}/history/build-status",
    "/api/v1/history/{id}/status",
    "/api/v1/history/{id}/daily",
    "/api/v1/portfolios/{id}/holdings/since-purchase",
    "/api/v1/advisor/context/{id}",
])
def test_portfolio_keyed_read_routes_reject_foreign_ids(client, path):
    alice = _tok("alice")
    bob = _tok("bob")
    alice_id = client.post("/api/v1/portfolios/", json={"name": "Alice"}, headers=alice).json()["id"]
    assert client.get(path.format(id=alice_id), headers=bob).status_code == 404


def test_portfolios_are_isolated_between_users(client):
    alice = _tok("alice")
    bob = _tok("bob")

    # Alice creates a portfolio.
    created = client.post("/api/v1/portfolios/", json={"name": "Alice Fund"}, headers=alice)
    assert created.status_code == 200, created.text
    alice_pid = created.json()["id"]

    # Bob creates his own.
    created_b = client.post("/api/v1/portfolios/", json={"name": "Bob Fund"}, headers=bob)
    assert created_b.status_code == 200, created_b.text
    bob_pid = created_b.json()["id"]

    # Each sees only their own in the list.
    alice_list = client.get("/api/v1/portfolios/", headers=alice).json()
    alice_names = {p["name"] for p in alice_list["portfolios"]}
    assert alice_names == {"Alice Fund"}

    bob_list = client.get("/api/v1/portfolios/", headers=bob).json()
    bob_names = {p["name"] for p in bob_list["portfolios"]}
    assert bob_names == {"Bob Fund"}

    # Bob cannot read Alice's portfolio by id (scoped → 404).
    assert client.get(f"/api/v1/portfolios/{alice_pid}", headers=bob).status_code == 404
    # Alice can read her own.
    assert client.get(f"/api/v1/portfolios/{alice_pid}", headers=alice).status_code == 200

    # Bob cannot activate, rename, or delete Alice's portfolio.
    assert client.post(f"/api/v1/portfolios/{alice_pid}/activate", headers=bob).status_code == 404
    assert client.patch(
        f"/api/v1/portfolios/{alice_pid}/rename", json={"name": "hacked"}, headers=bob
    ).status_code == 404
    assert client.delete(f"/api/v1/portfolios/{alice_pid}", headers=bob).status_code == 404

    # Alice's activation must not disturb Bob's active portfolio.
    client.post(f"/api/v1/portfolios/{alice_pid}/activate", headers=alice)
    client.post(f"/api/v1/portfolios/{bob_pid}/activate", headers=bob)
    assert client.get("/api/v1/portfolios/", headers=alice).json()["active_id"] == alice_pid
    assert client.get("/api/v1/portfolios/", headers=bob).json()["active_id"] == bob_pid


def test_watchlist_is_isolated_between_users(client):
    alice = _tok("alice")
    bob = _tok("bob")

    # Both watch the same ticker — allowed under per-user uniqueness.
    ra = client.post("/api/v1/watchlist/", json={"ticker": "TCS"}, headers=alice)
    rb = client.post("/api/v1/watchlist/", json={"ticker": "TCS"}, headers=bob)
    assert ra.status_code == 200, ra.text
    assert rb.status_code == 200, rb.text

    # Alice adds a second ticker only she should see.
    client.post("/api/v1/watchlist/", json={"ticker": "INFY"}, headers=alice)

    alice_tickers = {i["ticker"] for i in client.get("/api/v1/watchlist/", headers=alice).json()}
    bob_tickers = {i["ticker"] for i in client.get("/api/v1/watchlist/", headers=bob).json()}
    assert alice_tickers == {"TCS", "INFY"}
    assert bob_tickers == {"TCS"}

    # Bob deleting "his" TCS must not remove Alice's TCS.
    assert client.delete("/api/v1/watchlist/TCS", headers=bob).status_code == 200
    assert {i["ticker"] for i in client.get("/api/v1/watchlist/", headers=alice).json()} == {"TCS", "INFY"}


def test_snapshots_and_history_are_isolated(client):
    alice = _tok("alice")
    bob = _tok("bob")

    # Alice creates a portfolio and a snapshot of it.
    alice_pid = client.post(
        "/api/v1/portfolios/", json={"name": "Alice Fund"}, headers=alice
    ).json()["id"]
    snap = client.post(f"/api/v1/portfolios/{alice_pid}/snapshot", headers=alice)
    assert snap.status_code == 200, snap.text
    snap_id = snap.json()["id"]

    # Bob must not touch Alice's portfolio-keyed snapshot routes.
    assert client.get(f"/api/v1/portfolios/{alice_pid}/snapshots", headers=bob).status_code == 404
    assert client.post(f"/api/v1/portfolios/{alice_pid}/snapshot", headers=bob).status_code == 404
    # ...nor her snapshot-id-keyed routes.
    assert client.get(f"/api/v1/snapshots/{snap_id}", headers=bob).status_code == 404
    assert client.delete(f"/api/v1/snapshots/{snap_id}", headers=bob).status_code == 404

    # Alice retains access to her own.
    assert client.get(f"/api/v1/portfolios/{alice_pid}/snapshots", headers=alice).status_code == 200
    assert client.get(f"/api/v1/snapshots/{snap_id}", headers=alice).status_code == 200

    # History is portfolio-keyed and guarded at the router level.
    assert client.get(f"/api/v1/history/{alice_pid}/status", headers=bob).status_code == 404
    assert client.get(f"/api/v1/history/{alice_pid}/status", headers=alice).status_code == 200
