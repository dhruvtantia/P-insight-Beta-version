"""Owner contracts shared by current and compatibility upload commands."""

import inspect
import json
import secrets
import time
from hashlib import sha256
from itertools import product
from types import SimpleNamespace

import jwt
from sqlalchemy import select
import pytest

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.models.user import User
from app.models.revision import PortfolioRevision, HoldingRevision, SourceObject
from app.models.snapshot import Snapshot, SnapshotHolding
from app.models.source_blob import SourceBlob
from app.models.import_command import ImportCommand
from app.schemas.portfolio import HoldingBase
from app.services import upload_confirm_service, upload_v2_service
from app.services.portfolio_manager import PortfolioManagerService
from app.services.revision_service import RevisionService
from app.services.upload_file_utils import UploadServiceError


COMMAND_URLS = [
    "/api/v1/upload/confirm",
    "/api/v1/upload/v2/confirm",
    "/api/v1/portfolio/upload",
]
MAPPING = json.dumps({field: field for field in [
    "ticker", "name", "quantity", "average_cost", "current_price", "sector"
]})


@pytest.fixture
def upload_accounts(monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint
    import pandas as pd

    async def no_background(*args, **kwargs):
        return None

    async def unchanged_prices(portfolio_id, holdings, **_kwargs):
        return holdings

    def reject_shared_csv(*_args, **_kwargs):
        raise AssertionError("Upload must not write a shared CSV")

    monkeypatch.setattr(pd.DataFrame, "to_csv", reject_shared_csv)
    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", no_background)
    monkeypatch.setattr(upload_confirm_service, "enrich_holdings", lambda rows: (rows, [], 0, None))
    monkeypatch.setattr(upload_confirm_service, "_fetch_and_persist_prices", unchanged_prices)
    monkeypatch.setattr(upload_confirm_service, "_schedule_legacy_background_work", lambda *args, **kwargs: None)
    secret = secrets.token_hex(32)
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(settings, "SUPABASE_JWT_SECRET", secret)
    monkeypatch.setattr(settings, "SUPABASE_JWT_AUD", "authenticated")
    monkeypatch.setattr(settings, "SUPABASE_URL", "https://auth.example.invalid")

    with SessionLocal() as db:
        users = {}
        for account in ["first", "second"]:
            user = User(supabase_user_id=f"upload-{account}")
            db.add(user)
            db.flush()
            users[account] = user.id
            for active in [False, True]:
                portfolio = Portfolio(
                    name=f"Synthetic {account} {active}", source="uploaded",
                    user_id=user.id, is_active=active,
                )
                db.add(portfolio)
                db.flush()
                db.add(Holding(
                    portfolio_id=portfolio.id, ticker=f"BASE_{account.upper()}_{int(active)}",
                    name="Synthetic baseline", quantity=2, average_cost=100,
                ))
        db.add(Portfolio(name="Synthetic unowned", source="uploaded", is_active=True))
        db.commit()

    def headers(account="first"):
        now = int(time.time())
        token = jwt.encode(
            {"sub": f"upload-{account}", "aud": "authenticated", "iat": now, "exp": now + 300,
             "iss": "https://auth.example.invalid/auth/v1", "role": "authenticated"},
            secret, algorithm="HS256",
        )
        return {"Authorization": f"Bearer {token}"}

    return SimpleNamespace(users=users, headers=headers)


def _database_state():
    with SessionLocal() as db:
        return {
            table: {
                getattr(row, model.__mapper__.primary_key[0].name): {
                    column.name: getattr(row, column.name) for column in model.__table__.columns
                }
                for row in db.query(model).all()
            }
            for table, model in [
                ("portfolios", Portfolio), ("holdings", Holding),
                ("revisions", PortfolioRevision), ("revision_holdings", HoldingRevision),
                ("sources", SourceObject), ("source_blobs", SourceBlob),
                ("snapshots", Snapshot), ("snapshot_holdings", SnapshotHolding),
                ("commands", ImportCommand),
            ]
        }


def _post_upload(client, url, headers=None, ticker="TESTNEW", content=None,
                 filename="same-name.csv", **extra_fields):
    csv = (
        "ticker,name,quantity,average_cost,current_price,sector\n"
        f"{ticker},Synthetic holding,3,100,110,Technology\n"
    ).encode()
    uploaded = csv if content is None else content
    data = {"column_mapping": MAPPING, **extra_fields}
    if any(url.endswith(suffix) for suffix in ('/confirm', '/upload', '/refresh')):
        data.setdefault("source_digest", sha256(uploaded).hexdigest())
        data.setdefault("import_command_id", secrets.token_hex(16))
    return client.post(
        url,
        headers=headers or {},
        files={"file": (filename, uploaded)},
        data=data,
    )


def test_authenticated_preview_requires_owner(client, upload_accounts):
    csv = b"ticker,quantity,average_cost\nTEST,1,100\n"
    files = {"file": ("portfolio.csv", csv, "text/csv")}
    anonymous = client.post("/api/v1/upload/parse", files=files)
    assert anonymous.status_code == 401
    authorized = client.post(
        "/api/v1/upload/parse", files=files, headers=upload_accounts.headers("first"),
    )
    assert authorized.status_code == 200


@pytest.mark.parametrize("missing", ["source_digest", "import_command_id"])
def test_authenticated_v2_confirm_requires_retry_evidence(client, upload_accounts, missing):
    csv = b"ticker,name,quantity,average_cost,current_price,sector\nTCS,Synthetic,1,100,110,IT\n"
    data = {
        "column_mapping": MAPPING,
        "source_digest": sha256(csv).hexdigest(),
        "import_command_id": "required-evidence",
    }
    del data[missing]
    before = _database_state()
    response = client.post(
        "/api/v1/upload/v2/confirm",
        headers=upload_accounts.headers("first"),
        files={"file": ("portfolio.csv", csv, "text/csv")},
        data=data,
    )
    assert response.status_code == 422
    assert _database_state() == before


def test_v2_retry_with_same_command_does_not_create_another_portfolio(client, upload_accounts, monkeypatch):
    import app.api.v1.endpoints.upload as upload_endpoint

    scheduled = []

    async def track_background(*args, **kwargs):
        scheduled.append(args[0])

    monkeypatch.setattr(upload_endpoint, "run_background_enrichment", track_background)
    key = "retry-command-1"
    headers = upload_accounts.headers("first")
    first = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id=key)
    assert first.status_code == 200
    after_first = _database_state()
    second = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id=key)
    assert second.status_code == 200
    assert second.json()["portfolio_id"] == first.json()["portfolio_id"]
    assert _database_state() == after_first
    assert scheduled == []  # request process never performs provider work
    from app.models.jobs import DurableJob, OutboxEvent
    with SessionLocal() as db:
        job = db.scalar(select(DurableJob).where(DurableJob.portfolio_id == first.json()['portfolio_id']))
        assert job.id == first.json()['job_id']
        assert db.scalar(select(OutboxEvent).where(OutboxEvent.job_id == job.id)).dispatched_at is None
    with SessionLocal() as db:
        assert db.query(PortfolioRevision).filter_by(
            user_id=upload_accounts.users["first"], idempotency_key=key,
        ).count() == 1


def test_v2_retry_with_changed_content_conflicts_without_mutation(client, upload_accounts):
    key = "retry-command-changed"
    headers = upload_accounts.headers("first")
    first = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id=key)
    assert first.status_code == 200
    after_first = _database_state()
    second = _post_upload(client, "/api/v1/upload/v2/confirm", headers, ticker="INFY", import_command_id=key)
    assert second.status_code == 409
    assert _database_state() == after_first


def test_v2_same_source_with_changed_mapping_conflicts(client, upload_accounts):
    key = "retry-command-mapping"
    headers = upload_accounts.headers("first")
    first = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id=key)
    assert first.status_code == 200
    after_first = _database_state()
    swapped = json.dumps({
        "ticker": "ticker", "name": "name", "quantity": "average_cost",
        "average_cost": "quantity", "current_price": "current_price", "sector": "sector",
    })
    second = _post_upload(
        client, "/api/v1/upload/v2/confirm", headers,
        import_command_id=key, column_mapping=swapped,
    )
    assert second.status_code == 409
    assert _database_state() == after_first


@pytest.mark.parametrize("key", ["bad key", "x" * 129])
def test_v2_invalid_command_id_rejects_before_mutation(client, upload_accounts, key):
    before = _database_state()
    response = _post_upload(
        client, "/api/v1/upload/v2/confirm", upload_accounts.headers("first"),
        import_command_id=key,
    )
    assert response.status_code == 422
    assert _database_state() == before


def test_v2_same_command_key_is_scoped_to_owner(client, upload_accounts):
    key = "retry-command-two-owners"
    first = _post_upload(
        client, "/api/v1/upload/v2/confirm", upload_accounts.headers("first"), import_command_id=key,
    )
    second = _post_upload(
        client, "/api/v1/upload/v2/confirm", upload_accounts.headers("second"), import_command_id=key,
    )
    assert first.status_code == second.status_code == 200
    assert first.json()["portfolio_id"] != second.json()["portfolio_id"]


def test_v2_superseded_command_replay_conflicts(client, upload_accounts):
    headers = upload_accounts.headers("first")
    first = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id="older-command")
    newer = _post_upload(client, "/api/v1/upload/v2/confirm", headers, ticker="INFY", import_command_id="newer-command")
    assert first.status_code == newer.status_code == 200
    before_replay = _database_state()
    replay = _post_upload(client, "/api/v1/upload/v2/confirm", headers, import_command_id="older-command")
    assert replay.status_code == 409
    assert _database_state() == before_replay


def _assert_owned_creation(before, after, owner_id, ticker):
    new_ids = set(after["portfolios"]) - set(before["portfolios"])
    assert len(new_ids) == 1
    portfolio_id = new_ids.pop()
    created = after["portfolios"][portfolio_id]
    assert created["user_id"] == owner_id
    assert created["is_active"] is True
    assert created["source"] == "uploaded"
    for old_id, old in before["portfolios"].items():
        if old["user_id"] == owner_id:
            assert after["portfolios"][old_id]["is_active"] is False
        else:
            assert after["portfolios"][old_id] == old
    for holding_id, holding in before["holdings"].items():
        assert after["holdings"][holding_id] == holding
    assert sum(
        row["is_active"] for row in after["portfolios"].values() if row["user_id"] == owner_id
    ) == 1
    holdings = [row for row in after["holdings"].values() if row["portfolio_id"] == portfolio_id]
    assert [row["ticker"] for row in holdings] == [ticker]
    return portfolio_id


@pytest.mark.parametrize("url", COMMAND_URLS)
@pytest.mark.parametrize("account", ["first", "second"])
def test_upload_commands_create_and_activate_only_for_authenticated_owner(
    client, upload_accounts, url, account
):
    other = "second" if account == "first" else "first"
    before = _database_state()
    response = _post_upload(
        client, url, upload_accounts.headers(account), user_id=str(upload_accounts.users[other])
    )

    assert response.status_code == 200
    portfolio_id = _assert_owned_creation(
        before, _database_state(), upload_accounts.users[account], "TESTNEW"
    )
    with SessionLocal() as db:
        revision = RevisionService(db, user_id=upload_accounts.users[account]).get_active(
            portfolio_id=portfolio_id,
        )
        assert revision is not None and revision.number == 1
        source = db.get(SourceObject, revision.source_object_id)
        expected_csv = (
            "ticker,name,quantity,average_cost,current_price,sector\n"
            "TESTNEW,Synthetic holding,3,100,110,Technology\n"
        ).encode()
        assert source.sha256_digest == sha256(expected_csv).hexdigest()
        assert source.storage_key is not None
        assert RevisionService(db, user_id=upload_accounts.users[account]).source_content(
            portfolio_id=portfolio_id, revision_id=revision.id,
        ) == expected_csv
        assert RevisionService(db, user_id=upload_accounts.users[other]).source_content(
            portfolio_id=portfolio_id, revision_id=revision.id,
        ) is None
    if url.endswith("/v2/confirm"):
        assert response.json()["portfolio_id"] == portfolio_id
    else:
        assert response.json()["success"] is True
        assert response.json()["holdings_parsed"] == 1
    for identity, expected in [(account, "TESTNEW"), (other, f"BASE_{other.upper()}_1")]:
        holdings = client.get("/api/v1/portfolio/?mode=uploaded", headers=upload_accounts.headers(identity))
        assert holdings.status_code == 200
        assert [row["ticker"] for row in holdings.json()] == [expected]


@pytest.mark.parametrize("first_url,second_url", list(product(COMMAND_URLS, repeat=2)))
def test_mixed_repeated_upload_commands_preserve_owner_boundaries(
    client, upload_accounts, first_url, second_url
):
    for url, account, ticker in [
        (first_url, "first", "TESTONE"),
        (second_url, "second", "TESTTWO"),
        (first_url, "first", "TESTTHREE"),
    ]:
        before = _database_state()
        response = _post_upload(client, url, upload_accounts.headers(account), ticker=ticker)
        assert response.status_code == 200
        _assert_owned_creation(before, _database_state(), upload_accounts.users[account], ticker)


def test_refresh_backfills_legacy_holdings_then_accepts_new_revision(client, upload_accounts):
    owner = upload_accounts.users["first"]
    with SessionLocal() as db:
        portfolio = db.query(Portfolio).filter_by(user_id=owner, is_active=True).one()
        portfolio_id = portfolio.id
    refreshed = _post_upload(
        client, f"/api/v1/portfolios/{portfolio_id}/refresh",
        upload_accounts.headers("first"), ticker="REFRESHED",
    )
    assert refreshed.status_code == 200
    with SessionLocal() as db:
        revisions = db.query(PortfolioRevision).filter_by(portfolio_id=portfolio_id).order_by(
            PortfolioRevision.number,
        ).all()
        assert [row.number for row in revisions] == [1, 2]
        reader = RevisionService(db, user_id=owner)
        assert reader.get_active(portfolio_id=portfolio_id).id == revisions[1].id
        assert reader.source_content(portfolio_id=portfolio_id, revision_id=revisions[0].id) is None
        assert reader.source_content(portfolio_id=portfolio_id, revision_id=revisions[1].id) == (
            b"ticker,name,quantity,average_cost,current_price,sector\n"
            b"REFRESHED,Synthetic holding,3,100,110,Technology\n"
        )
        assert reader.holdings(portfolio_id=portfolio_id, revision_id=revisions[0].id)[0].payload[
            "ticker"
        ] == "BASE_FIRST_1"
        assert reader.holdings(portfolio_id=portfolio_id, revision_id=revisions[1].id)[0].payload[
            "ticker"
        ] == "REFRESHED"
        assert db.query(Holding).filter_by(portfolio_id=portfolio_id).one().ticker == "REFRESHED"
    other = client.get(
        f"/api/v1/portfolios/{portfolio_id}/revisions/active",
        headers=upload_accounts.headers("second"),
    )
    assert other.status_code == 404


@pytest.mark.parametrize("url", COMMAND_URLS)
@pytest.mark.parametrize("authorization", [None, "NotBearer token", "Bearer invalid-local-token"])
def test_upload_commands_reject_unauthenticated_requests_without_mutation(
    client, upload_accounts, url, authorization
):
    before = _database_state()
    headers = {} if authorization is None else {"Authorization": authorization}
    response = _post_upload(client, url, headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert _database_state() == before


@pytest.mark.parametrize("url", COMMAND_URLS)
def test_upload_commands_reject_invalid_input_without_activation_changes(client, upload_accounts, url):
    before = _database_state()
    response = _post_upload(client, url, upload_accounts.headers(), content=b"unmapped\ninvalid\n")

    assert response.status_code == 422
    assert _database_state() == before


@pytest.mark.parametrize("path", [
    "/api/v1/upload/status?portfolio_id={id}",
    "/api/v1/upload/v2/status/{id}",
])
def test_upload_status_rejects_other_owner_and_unowned_portfolios(client, upload_accounts, path):
    with SessionLocal() as db:
        first = db.query(Portfolio).filter_by(user_id=upload_accounts.users["first"]).first().id
        second = db.query(Portfolio).filter_by(user_id=upload_accounts.users["second"]).first().id
        unowned = db.query(Portfolio).filter_by(user_id=None).first().id

    assert client.get(path.format(id=first), headers=upload_accounts.headers("first")).status_code == 200
    assert client.get(path.format(id=second), headers=upload_accounts.headers("second")).status_code == 200
    for account, foreign in [("first", second), ("second", first)]:
        for portfolio_id in (foreign, unowned, 999999):
            response = client.get(path.format(id=portfolio_id), headers=upload_accounts.headers(account))
            assert response.status_code == 404
            assert "BASE_" not in response.text
    assert client.get(path.format(id=first)).status_code == 401


@pytest.mark.parametrize("url", COMMAND_URLS)
def test_upload_commands_preserve_explicit_single_user_local_mode(
    client, upload_accounts, monkeypatch, url
):
    monkeypatch.setattr(settings, "AUTH_ENABLED", False)
    before = _database_state()
    response = _post_upload(client, url)

    assert response.status_code == 200
    after = _database_state()
    new_ids = set(after["portfolios"]) - set(before["portfolios"])
    assert len(new_ids) == 1
    created = after["portfolios"][new_ids.pop()]
    assert created["user_id"] is None
    assert created["is_active"] is True
    assert all(after["portfolios"][old_id]["is_active"] is False for old_id in before["portfolios"])


@pytest.mark.parametrize("function,args", [
    (upload_confirm_service.confirm_legacy_upload, {
        "filename": "test.csv", "content": b"", "column_mapping": MAPPING, "background_tasks": None,
    }),
    (upload_confirm_service._persist_legacy_base_portfolio, {"holdings": [], "filename": "test.csv"}),
    (upload_v2_service.confirm_upload_v2_file, {
        "filename": "test.csv", "content": b"", "column_mapping": MAPPING, "background_tasks": None,
    }),
    (upload_v2_service._persist_v2_base_portfolio, {"accepted": [], "filename": "test.csv"}),
    (upload_v2_service.persist_base_portfolio, {"holdings": [], "filename": "test.csv", "db": None}),
])
def test_upload_command_boundaries_require_explicit_owner_context(function, args):
    with pytest.raises(TypeError, match="user_id"):
        inspect.signature(function).bind(**args)


@pytest.mark.parametrize("boundary", ["manager", "legacy", "v2"])
def test_upload_persistence_rejects_unscoped_context_when_auth_enabled(upload_accounts, boundary):
    holdings = [HoldingBase(ticker="TESTNEW", name="Synthetic", quantity=1, average_cost=100)]
    before = _database_state()
    expected_error = ValueError if boundary == "manager" else UploadServiceError
    with pytest.raises(expected_error) as error:
        if boundary == "legacy":
            upload_confirm_service._persist_legacy_base_portfolio(holdings, "guard.csv", user_id=None)
        elif boundary == "v2":
            upload_v2_service._persist_v2_base_portfolio(holdings, "guard.csv", user_id=None)
        else:
            with SessionLocal() as db:
                PortfolioManagerService(db, user_id=None).save_uploaded_portfolio(holdings, "guard.csv")
    cause = error.value if boundary == "manager" else error.value.__cause__
    assert isinstance(cause, ValueError)
    assert "owner context" in str(cause)
    if boundary != "manager":
        assert error.value.detail == "Could not save portfolio to database."
    assert _database_state() == before


@pytest.mark.parametrize('url', COMMAND_URLS + ['refresh'])
@pytest.mark.parametrize('bad_field,bad_value', [
    ('average_cost', '$100'), ('average_cost', '100.000000000000001'),
    ('quantity', '9007199254740993'), ('purchase_date', '03/04/2024'), ('purchase_date', '2023-02-29'),
    ('currency', 'USD'), ('header', 'USD'), ('format', 'USD'),
    ('ticker', 'x' * 21), ('name', 'x' * 151), ('filename', 'x' * 252 + '.csv'),
    ('formula', 'unverified'), ('asset_class', 'Bond'),
    ('archive', 'duplicate'), ('archive', 'crc'), ('archive', 'parent'),
])
def test_invalid_financial_field_preserves_owner_data_and_sources(
    client, upload_accounts, url, bad_field, bad_value,
):
    from app.models.source_blob import SourceBlob
    owner = upload_accounts.users['first']
    headers = upload_accounts.headers('first')
    accepted = _post_upload(client, '/api/v1/upload/v2/confirm', headers)
    assert accepted.status_code == 200
    portfolio_id = accepted.json()['portfolio_id']
    if url == 'refresh':
        url = f'/api/v1/portfolios/{portfolio_id}/refresh'
    before = _database_state()
    with SessionLocal() as db:
        revision = RevisionService(db, user_id=owner).get_active(portfolio_id=portfolio_id)
        revision_id = revision.id
        source_count = db.query(SourceObject).count()
        blob_count = db.query(SourceBlob).count()
        original = RevisionService(db, user_id=owner).source_content(
            portfolio_id=portfolio_id, revision_id=revision_id,
        )
    cost = bad_value if bad_field == 'average_cost' else '100'
    quantity = bad_value if bad_field == 'quantity' else '3'
    purchase_date = bad_value if bad_field == 'purchase_date' else '2024-04-15'
    cost_header = 'average_cost (USD)' if bad_field == 'header' else 'average_cost'
    currency = bad_value if bad_field == 'currency' else 'INR'
    asset_class = bad_value if bad_field == 'asset_class' else 'Equity'
    ticker = bad_value if bad_field == 'ticker' else 'WRONG'
    name = bad_value if bad_field == 'name' else 'Synthetic'
    content = (
        f'ticker,name,quantity,{cost_header},current_price,sector,purchase_date,Currency,Asset Class\n'
        f'{ticker},{name},{quantity},{cost},110,Technology,{purchase_date},{currency},{asset_class}\n'
    ).encode()
    filename = bad_value if bad_field == 'filename' else 'same-name.csv'
    if bad_field in {'format', 'formula'}:
        from io import BytesIO
        from openpyxl import Workbook
        book = Workbook()
        book.active.append(['ticker', 'name', 'quantity', cost_header, 'current_price',
                            'sector', 'purchase_date', 'Currency'])
        book.active.append(['WRONG', 'Synthetic', 3, 100, 110, 'Technology',
                            '2024-04-15', 'INR'])
        if bad_field == 'format':
            book.active['D2'].number_format = '$0.00'
        else:
            book.active['D2'] = '=50+50'
        output = BytesIO()
        book.save(output)
        book.close()
        content, filename = output.getvalue(), 'styled.xlsx'
    if bad_field == 'archive':
        from tests.test_upload_archives import archive_file
        content, filename = archive_file(bad_value), 'archive.xlsx'
    response = _post_upload(client, url, headers, content=content, filename=filename, column_mapping=json.dumps({
        **json.loads(MAPPING), 'purchase_date': 'purchase_date', 'average_cost': cost_header,
    }))
    assert response.status_code == 422
    assert _database_state() == before
    with SessionLocal() as db:
        reader = RevisionService(db, user_id=owner)
        assert reader.get_active(portfolio_id=portfolio_id).id == revision_id
        assert reader.source_content(portfolio_id=portfolio_id, revision_id=revision_id) == original
        assert db.query(SourceObject).count() == source_count
        assert db.query(SourceBlob).count() == blob_count
    dashboard = client.get('/api/v1/portfolio/?mode=uploaded', headers=headers)
    assert dashboard.status_code == 200
    assert [holding['ticker'] for holding in dashboard.json()] == ['TESTNEW']


@pytest.mark.parametrize('url', COMMAND_URLS)
def test_maximum_filename_survives_upload_refresh_and_snapshot_labels(client, upload_accounts, url):
    from app.models.snapshot import Snapshot
    owner = upload_accounts.users['first']
    filename = 'x' * 251 + '.csv'
    response = _post_upload(client, url, upload_accounts.headers('first'), filename=filename)
    assert response.status_code == 200
    with SessionLocal() as db:
        portfolio = db.query(Portfolio).filter_by(user_id=owner, is_active=True).one()
        portfolio_id = portfolio.id
        assert portfolio.upload_filename == filename
        assert len(portfolio.name) == 100 and portfolio.name.endswith('…')
    refreshed = _post_upload(client, f'/api/v1/portfolios/{portfolio_id}/refresh',
                             upload_accounts.headers('first'), filename=filename)
    assert refreshed.status_code == 200
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).upload_filename == filename
        labels = [row.label for row in db.query(Snapshot).filter_by(portfolio_id=portfolio_id)]
        assert labels and all(len(label) <= 200 for label in labels)
        assert any(label.startswith('Pre-refresh (') and '…' in label for label in labels)
        assert any(label.startswith('Post-refresh (') and '…' in label for label in labels)


@pytest.mark.parametrize('url', ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', 'refresh'])
@pytest.mark.parametrize('kind', ['duplicate', 'oversized'])
def test_invalid_mapping_command_preserves_existing_owner_portfolio(client, upload_accounts, url, kind):
    from app.models.source_blob import SourceBlob
    owner = upload_accounts.users['first']
    headers = upload_accounts.headers('first')
    first = _post_upload(client, '/api/v1/upload/v2/confirm', headers)
    assert first.status_code == 200
    portfolio_id = first.json()['portfolio_id']
    before = _database_state()
    with SessionLocal() as db:
        revision_id = RevisionService(db, user_id=owner).get_active(portfolio_id=portfolio_id).id
        source_count, blob_count = db.query(SourceObject).count(), db.query(SourceBlob).count()
        original = RevisionService(db, user_id=owner).source_content(portfolio_id=portfolio_id, revision_id=revision_id)
    if url == 'refresh':
        url = f'/api/v1/portfolios/{portfolio_id}/refresh'
    mapping = ('{"ticker":"ticker","quantity":"current_price","quantity":"quantity","average_cost":"average_cost"}'
               if kind == 'duplicate' else MAPPING + ' ' * (32 * 1024))
    response = _post_upload(client, url, headers, column_mapping=mapping)
    assert response.status_code == (422 if kind == 'duplicate' else 413)
    assert _database_state() == before
    with SessionLocal() as db:
        reader = RevisionService(db, user_id=owner)
        assert reader.get_active(portfolio_id=portfolio_id).id == revision_id
        assert reader.source_content(portfolio_id=portfolio_id, revision_id=revision_id) == original
        assert (db.query(SourceObject).count(), db.query(SourceBlob).count()) == (source_count, blob_count)


@pytest.mark.parametrize('url', COMMAND_URLS)
def test_declared_etf_reaches_owned_revision_and_portfolio_read(client, upload_accounts, url):
    owner = upload_accounts.users['first']
    content = b'ticker,name,quantity,average_cost,current_price,sector,Asset Class\nSYNTH,Declared fund,3,100,110,Technology,ETF\n'
    response = _post_upload(client, url, upload_accounts.headers('first'), content=content)
    assert response.status_code == 200
    with SessionLocal() as db:
        portfolio = db.query(Portfolio).filter_by(user_id=owner, is_active=True).one()
        revision = RevisionService(db, user_id=owner).get_active(portfolio_id=portfolio.id)
        payload = RevisionService(db, user_id=owner).holdings(portfolio_id=portfolio.id, revision_id=revision.id)[0].payload
        assert payload['asset_class'] == 'ETF'
        assert db.query(Holding).filter_by(portfolio_id=portfolio.id).one().asset_class == 'ETF'
    read = client.get('/api/v1/portfolio/?mode=uploaded', headers=upload_accounts.headers('first'))
    assert read.status_code == 200
    assert read.json()[0]['asset_class'] == 'ETF'
