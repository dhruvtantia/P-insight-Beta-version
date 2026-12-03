"""Account request ownership and token rejection contracts."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import time

import jwt
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.user import User
from app.models.account_lifecycle import AccountRequest


@pytest.fixture
def local_accounts(monkeypatch):
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "LOCAL_IDENTITY_ENABLED", True)
    monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
    return [
        {"Authorization": "Bearer local-fixture-1"},
        {"Authorization": "Bearer local-fixture-2"},
    ]


def test_account_requests_are_pending_idempotent_and_owner_scoped(client, local_accounts):
    first, second = local_accounts
    for kind in ("export", "delete", "recovery"):
        created = client.post(f"/api/v1/account/requests/{kind}", headers=first)
        repeat = client.post(f"/api/v1/account/requests/{kind}", headers=first)
        assert created.status_code == repeat.status_code == 202
        assert created.json() == repeat.json()
        assert created.json()["status"] == "pending"
    assert {row["kind"] for row in client.get("/api/v1/account/requests", headers=first).json()} == {
        "export", "delete", "recovery",
    }
    assert client.get("/api/v1/account/requests", headers=second).json() == []
    assert client.post("/api/v1/account/requests/export", headers=second).json()["id"] != 1
    assert len(client.get("/api/v1/account/requests", headers=second).json()) == 1
    assert client.post("/api/v1/account/requests/unknown", headers=first).status_code == 422
    assert client.get("/api/v1/account/requests").status_code == 401


def test_completed_request_can_be_requested_again(client, local_accounts):
    first, _ = local_accounts
    original = client.post("/api/v1/account/requests/export", headers=first).json()["id"]
    with SessionLocal.begin() as db:
        db.get(AccountRequest, original).status = "complete"
    next_request = client.post("/api/v1/account/requests/export", headers=first)
    assert next_request.status_code == 202
    assert next_request.json()["id"] != original


def test_logout_rejects_exact_token_and_preserves_other_user(client, local_accounts):
    first, second = local_accounts
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 200
    assert client.post("/api/v1/account/logout", headers=first).status_code == 204
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 401
    assert client.post("/api/v1/account/logout", headers=first).status_code == 401
    assert client.get("/api/v1/portfolios/", headers=second).status_code == 200


def test_supabase_logout_rejects_only_current_access_token(client, monkeypatch):
    secret = "w2-test-secret-000000000000000000000000"
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "LOCAL_IDENTITY_ENABLED", False)
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://auth.example.invalid")
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", secret)
    now = int(time.time())

    def headers(session_id):
        token = jwt.encode({
            "sub": "same-account", "aud": "authenticated",
            "iss": "https://auth.example.invalid/auth/v1", "iat": now, "exp": now + 300,
            "role": "authenticated", "session_id": session_id,
        }, secret, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}

    first, second = headers("one"), headers("two")
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 200
    assert client.post("/api/v1/account/logout", headers=first).status_code == 204
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 401
    assert client.get("/api/v1/portfolios/", headers=second).status_code == 200


def test_disabled_user_is_rejected(client, local_accounts):
    first, second = local_accounts
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 200
    with SessionLocal.begin() as db:
        db.query(User).filter_by(supabase_user_id="00000000-0000-4000-8000-000000000001").one().is_disabled = True
    assert client.get("/api/v1/portfolios/", headers=first).status_code == 401
    assert client.get("/api/v1/portfolios/", headers=second).status_code == 200
    with SessionLocal() as db:
        assert db.query(User).filter_by(supabase_user_id="00000000-0000-4000-8000-000000000001").one().email == "fixture1@example.invalid"


def test_repeated_account_requests_under_parallel_load(client, local_accounts):
    first, _ = local_accounts
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: client.post("/api/v1/account/requests/export", headers=first), range(20)))
    assert {response.status_code for response in results} == {202}
    assert len({response.json()["id"] for response in results}) == 1


def test_existing_database_upgrades_account_lifecycle(monkeypatch, tmp_path):
    url = f"sqlite:///{tmp_path / 'migration.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(config, "e0c9b9255b45")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.execute(text(
            "INSERT INTO users (supabase_user_id, email) VALUES ('existing', 'existing@example.invalid')"
        ))
    command.upgrade(config, "head")
    tables = set(inspect(engine).get_table_names())
    assert {"account_requests", "revoked_access_tokens"} <= tables
    with engine.connect() as connection:
        assert connection.execute(text("SELECT is_disabled FROM users WHERE supabase_user_id='existing'")).scalar() == 0
    engine.dispose()
