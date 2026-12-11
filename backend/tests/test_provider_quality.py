"""W6 normalized-unit, provider-budget and honest partial-valuation contracts."""
from datetime import datetime, timedelta, timezone
import json
import threading
import time

import pytest
from sqlalchemy import select, func

from app.core.config import Settings, settings
from app.core.auth import get_current_user_id
from app.core.provider_policy import external_provider_allowed
from app.db.database import SessionLocal
from app.main import app
from app.market_data.contracts import Observation, unavailable
from app.market_data.adapters import LocalFixtureAdapter, OfflineAdapter, FIXTURE_AS_OF
from app.market_data.budgets import BoundedAdapter, ProviderBudget
from app.market_data.storage import current_observations, price_for
from app.models.market_observation import MarketObservation
from app.models.jobs import DurableJob
from app.models.portfolio import Portfolio, Holding
from app.services.portfolio_manager import PortfolioManagerService
from app.services.durable_jobs import JobQueue
from app.services.portfolio_service import PortfolioService
from app.data_providers.uploaded_provider import UploadedPortfolioProvider
from app.schemas.portfolio import HoldingBase
from app.jobs_executor import execute_stage


@pytest.fixture
def fixture_mode(monkeypatch):
    monkeypatch.setenv("PINSIGHT_SYNTHETIC_ONLY", "true")
    monkeypatch.setattr(settings, "JOB_PROVIDER_MODE", "synthetic")


def sample(**updates):
    return dict(
        ticker="TCS",
        kind="price",
        value=111.0,
        currency="INR",
        unit="INR/share",
        as_of=FIXTURE_AS_OF,
        source="local_fixture",
        quality="synthetic",
        coverage=1,
        metric="close",
        **updates,
    )


@pytest.mark.parametrize('ticker', ['SYNTH&CO', 'SYNTH&CO.BO', 'SYNTH_CO', 'SYNTH-CO'])
@pytest.mark.parametrize('price', ['110', ''])
def test_previewed_symbol_survives_owned_acceptance_and_core_reads(client, owned, ticker, price):
    from tests.test_w4_financial_identifier_contract import source_file

    owner, _ = owned
    app.dependency_overrides[get_current_user_id] = lambda: owner
    try:
        content = source_file('csv', ticker=ticker, quantity='2', current_price=price)
        upload = {'file': ('synthetic-symbol.csv', content)}
        preview = client.post('/api/v1/upload/parse', files=upload)
        assert preview.status_code == 200 and preview.json()['rows_invalid'] == 0
        parsed = preview.json()
        confirmed = client.post('/api/v1/upload/v2/confirm', files=upload, data={
            'column_mapping': json.dumps(parsed['detected_mapping']),
            'source_digest': parsed['source_digest'],
            'import_command_id': parsed['import_command_id'],
        })
        assert confirmed.status_code == 200
        portfolio = confirmed.json()['portfolio_id']
        core = client.get(f'/api/v1/portfolio/full?portfolio_id={portfolio}')
        assert core.status_code == 200 and core.json()['holdings'][0]['ticker'] == ticker
        assert core.json()['summary']['total_value_exact'] == ('220.00' if price else None)
        observations = client.get(f'/api/v1/portfolios/{portfolio}/observations')
        assert observations.status_code == 200
        assert {o['ticker'] for o in observations.json()['observations']} == {ticker}
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


@pytest.mark.parametrize('peer', ['SYNTH&CO', 'SYNTH&CO.BO', 'SYNTH_CO', 'SYNTH-CO'])
def test_peer_identifiers_use_the_same_supported_symbol_alphabet(peer):
    payload = sample()
    payload.update(kind='peers', metric='symbols', unit='ticker_list', value=[peer])
    assert Observation.model_validate(payload).value == [peer]


@pytest.mark.parametrize('ticker', ['SYNTH & CO', 'SYNTH/CO', 'ЅYNTH'])
def test_observation_identifiers_still_reject_ambiguous_or_non_ascii_symbols(ticker):
    with pytest.raises(ValueError):
        unavailable(ticker, 'price')


@pytest.mark.parametrize(
    "change",
    [
        {"value": True},
        {"value": False},
        {"value": 0},
        {"value": -1},
        {"value": float("nan")},
        {"value": float("inf")},
        {"value": "111"},
        {"value": 1e10},
        {"currency": "USD"},
        {"currency": None},
        {"unit": "USD/share"},
        {"as_of": None},
        {"as_of": datetime(2024, 1, 1)},
        {"quality": "missing"},
        {"coverage": 0.5},
        {"coverage": True},
        {"source": "yfinance"},
        {"source": "offline"},
        {"api_key": "private"},
        {"raw": {"quote": "private"}},
        {"metric": "pe_ratio"},
        {"timestamp_kind": "unknown"},
        {"kind": "history", "metric": "identity"},
        {"source": "uploaded", "quality": "available", "timestamp_kind": "recorded"},
    ],
)
def test_observations_reject_ambiguous_or_unsafe_financial_inputs(change):
    payload = sample()
    payload.update(change)
    with pytest.raises(ValueError):
        Observation.model_validate(payload)


@pytest.mark.parametrize(
    "kind", ["instrument", "profile", "price", "fundamentals", "peers", "history"]
)
def test_offline_and_synthetic_adapters_use_closed_normalized_contracts(fixture_mode, kind):
    method = {
        "instrument": "resolve",
        **{k: k for k in ("profile", "price", "fundamentals", "peers", "history")},
    }[kind]
    h = {"ticker": "TCS", "quantity": 2, "currency": "INR", "asset_class": "Equity"}
    for adapter in (OfflineAdapter(), LocalFixtureAdapter(["TCS"])):
        result = getattr(adapter, method)(h)
        for point in result if isinstance(result, list) else [result]:
            validated = Observation.model_validate(point.model_dump())
            assert validated.kind == kind and validated.ticker == "TCS"
            assert validated.source in ("offline", "local_fixture")
            assert validated.value is None or validated.quality == "synthetic"


def test_fixture_is_repeatable_and_never_an_external_eligibility_claim(fixture_mode):
    a = LocalFixtureAdapter(["TCS", "FIXTUREMISS"])
    assert a.price({"ticker": "TCS"}).model_dump() == a.price({"ticker": "TCS"}).model_dump()
    assert a.resolve({"ticker": "INE000000000"}).quality == "unsupported"
    assert a.price({"ticker": "FIXTUREMISS"}).quality == "missing"
    assert a.fundamentals({"ticker": "TCS", "asset_class": "ETF"}).reason == "not_applicable"


@pytest.mark.parametrize(
    "values",
    [
        {"timeout": 0},
        {"timeout": float("nan")},
        {"attempts": 0},
        {"attempts": 4},
        {"concurrency": 0},
        {"concurrency": 5},
        {"concurrency": True},
        {"requests_per_second": 0},
        {"backoff": float("inf")},
    ],
)
def test_provider_budgets_are_bounded(values):
    with pytest.raises(ValueError):
        ProviderBudget(**values)


def test_provider_retries_are_finite_and_errors_never_echo_raw_payloads():
    class Broken:
        calls = 0

        def price(self, h):
            self.calls += 1
            raise RuntimeError("secret key and raw provider details")

    adapter = Broken()
    bounded = BoundedAdapter(adapter, ProviderBudget(attempts=2, backoff=0.001))
    try:
        result = bounded.call("price", {"ticker": "TCS"})
        assert adapter.calls == 2 and result.quality == "provider_failed"
        assert result.reason == "provider_failed" and "secret" not in result.model_dump_json()
    finally:
        bounded.close()


def test_blocked_provider_times_out_without_releasing_its_slot_or_spawning_more_work():
    blocked = threading.Event()

    class Slow:
        calls = 0

        def price(self, h):
            self.calls += 1
            blocked.wait(2)
            return unavailable(h["ticker"], "price")

    slow = Slow()
    bounded = BoundedAdapter(slow, ProviderBudget(timeout=0.03, concurrency=1))
    try:
        started = time.monotonic()
        assert bounded.call("price", {"ticker": "TCS"}).reason == "timeout"
        assert time.monotonic() - started < 0.3
        assert bounded.call("price", {"ticker": "TCS"}).reason == "timeout"
        assert slow.calls == 1
    finally:
        blocked.set()
        bounded.close()


def test_rate_limit_refuses_calls_that_cannot_fit_the_deadline():
    bounded = BoundedAdapter(OfflineAdapter(), ProviderBudget(timeout=0.01, requests_per_second=1))
    try:
        assert bounded.call("price", {"ticker": "TCS"}).quality == "missing"
        assert bounded.call("price", {"ticker": "TCS"}).reason == "rate_limited"
    finally:
        bounded.close()


def test_bad_provider_currency_is_a_failed_observation_not_an_inr_quote(fixture_mode):
    bounded = BoundedAdapter(LocalFixtureAdapter(["FIXTUREUSD"]), ProviderBudget())
    try:
        value = bounded.call("price", {"ticker": "FIXTUREUSD"})
        assert (
            value.value is None
            and value.quality == "provider_failed"
            and value.reason == "invalid_response"
        )
    finally:
        bounded.close()


@pytest.fixture
def owned(monkeypatch):
    from app.models.user import User

    monkeypatch.setattr(settings, "UPLOAD_SCHEDULE_ENRICHMENT", True)
    with SessionLocal.begin() as db:
        a = User(supabase_user_id="w6-a")
        b = User(supabase_user_id="w6-b")
        db.add_all([a, b])
        db.flush()
        return a.id, b.id


def create(owner, rows):
    with SessionLocal() as db:
        p = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
            rows, "w6.csv", source_content=b"w6-source"
        )
        return p.id, p.active_revision_id


def run_stages(mode):
    for _ in range(4):
        with SessionLocal.begin() as db:
            q = JobQueue(db)
            q.dispatch()
            lease = q.claim()
        assert lease
        with SessionLocal.begin() as db:
            q = JobQueue(db)
            result = execute_stage(lease.stage, q.inputs(lease), mode)
            assert q.publish(lease, result)


@pytest.mark.parametrize('mode', ['offline', 'synthetic'])
def test_supported_symbol_characters_survive_all_durable_stages(owned, fixture_mode, mode):
    owner, _ = owned
    tickers = ['SYNTH&CO', 'SYNTH&CO.BO', 'SYNTH_CO', 'SYNTH-CO']
    portfolio, _ = create(owner, [
        HoldingBase(ticker=ticker, name=ticker, quantity=2, average_cost=100)
        for ticker in tickers
    ])
    run_stages(mode)
    with SessionLocal() as db:
        p = db.get(Portfolio, portfolio)
        observations = current_observations(db, p)
        assert {o.ticker for o in observations} == set(tickers)
        assert {o.kind for o in observations} == {
            'instrument', 'profile', 'price', 'fundamentals', 'peers', 'history',
        }
        job = db.scalar(select(DurableJob).where(DurableJob.portfolio_id == portfolio))
        assert job.state == ('partial' if mode == 'offline' else 'succeeded')


@pytest.mark.asyncio
async def test_partial_coverage_excludes_missing_values_and_never_substitutes_cost(
    owned, fixture_mode
):
    owner, _ = owned
    portfolio, revision = create(
        owner,
        [
            HoldingBase(ticker=t, name=t, quantity=2, average_cost=100)
            for t in (
                "TCS",
                "FIXTUREMISS",
                "FIXTUREFAIL",
                "FIXTURESTALE",
                "FIXTUREUNSUP",
                "FIXTUREUSD",
            )
        ],
    )
    run_stages("synthetic")
    with SessionLocal() as db:
        bundle = await PortfolioService(
            db, UploadedPortfolioProvider(db, user_id=owner), user_id=owner
        ).get_full()
        summary = bundle["summary"]
        assert summary.total_value == 222 and summary.coverage_pct == 16.67
        assert summary.priced_holdings == 1 and summary.missing_holdings == 5
        assert summary.total_pnl is None and not summary.valuation_complete
        assert bundle["risk_snapshot"] is None
        assert all(h["weight"] is None for h in bundle["holdings"])
        assert all(h["market_value"] is None for h in bundle["holdings"] if h["ticker"] != "TCS")
        states = {h["ticker"]: h["price_observation"]["quality"] for h in bundle["holdings"]}
        assert states["FIXTUREMISS"] == "missing" and states["FIXTUREFAIL"] == "provider_failed"
        assert states["FIXTURESTALE"] == "stale" and states["FIXTUREUNSUP"] == "unsupported"
        assert states["FIXTUREUSD"] == "provider_failed"
        assert db.scalar(select(DurableJob)).state == "partial"


@pytest.mark.asyncio
async def test_uploaded_price_survives_missing_provider_and_has_recorded_provenance(owned):
    portfolio, revision = create(
        owned[0],
        [HoldingBase(ticker="TCS", name="TCS", quantity=2, average_cost=100, current_price=120)],
    )
    run_stages("offline")
    with SessionLocal() as db:
        bundle = await PortfolioService(
            db, UploadedPortfolioProvider(db, user_id=owned[0])
        ).get_full()
        price = bundle["holdings"][0]["price_observation"]
        assert price["source"] == "uploaded" and price["quality"] == "uploaded_current_price"
        assert (
            price["currency"] == "INR"
            and price["unit"] == "INR/share"
            and price["as_of"]
            and price["timestamp_kind"] == "recorded"
        )
        assert bundle["summary"].total_value == 240 and bundle["summary"].valuation_complete
        assert len(current_observations(db, db.get(Portfolio, portfolio), kind="price")) == 2


def test_stale_uploaded_observation_is_preserved_but_excluded_from_current_valuation(owned):
    portfolio, revision = create(
        owned[0],
        [HoldingBase(ticker="TCS", name="TCS", quantity=1, average_cost=100, current_price=120)],
    )
    with SessionLocal() as db:
        p = db.get(Portfolio, portfolio)
        h = db.scalar(select(Holding))
        value = price_for(db, p, h, now=datetime.now(timezone.utc) + timedelta(days=8))
        assert value.value == 120 and value.quality == "stale"


def test_observation_reads_are_owned_revision_scoped_and_independent_of_history_feature(
    client, owned, monkeypatch
):
    owner, other = owned
    portfolio, old = create(
        owner,
        [HoldingBase(ticker="TCS", name="TCS", quantity=1, average_cost=100, current_price=120)],
    )
    monkeypatch.setattr(settings, "FEATURE_HISTORY", False)
    app.dependency_overrides[get_current_user_id] = lambda: other
    try:
        assert client.get(f"/api/v1/portfolios/{portfolio}/observations").status_code == 404
        app.dependency_overrides[get_current_user_id] = lambda: owner
        first = client.get(f"/api/v1/portfolios/{portfolio}/observations")
        assert first.status_code == 200 and first.json()["revision_id"] == old
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=owner).refresh_portfolio(
                portfolio,
                [HoldingBase(ticker="INFY", name="INFY", quantity=1, average_cost=100)],
                "new.csv",
                source_content=b"new",
            )
        second = client.get(f"/api/v1/portfolios/{portfolio}/observations").json()
        assert second["revision_id"] != old and all(
            o["ticker"] == "INFY" for o in second["observations"]
        )
        with SessionLocal() as db:
            assert (
                db.scalar(
                    select(func.count())
                    .select_from(MarketObservation)
                    .where(MarketObservation.revision_id == old)
                )
                == 1
            )
            PortfolioManagerService(db, user_id=owner).delete(portfolio)
        with SessionLocal() as db:
            assert db.scalar(select(func.count()).select_from(MarketObservation)) == 0
    finally:
        app.dependency_overrides.clear()


def test_external_feeds_cannot_be_enabled_for_customer_environments(monkeypatch):
    for env in ("development", "staging", "production"):
        with pytest.raises(ValueError, match="External provider"):
            Settings(_env_file=None, APP_ENV=env, EXTERNAL_PROVIDER_INTEGRATION_ENABLED=True)
    monkeypatch.setattr(settings, "EXTERNAL_PROVIDER_INTEGRATION_ENABLED", False)
    monkeypatch.setattr(settings, "LIVE_API_ENABLED", True)
    assert not external_provider_allowed()


def test_provider_instrument_budget_returns_a_partial_job_instead_of_unbounded_output(
    owned, fixture_mode, monkeypatch
):
    monkeypatch.setattr(settings, "PROVIDER_MAX_INSTRUMENTS", 1)
    portfolio, _ = create(
        owned[0],
        [HoldingBase(ticker=t, name=t, quantity=1, average_cost=100) for t in ("TCS", "INFY")],
    )
    run_stages("synthetic")
    with SessionLocal() as db:
        assert db.scalar(select(DurableJob)).state == "partial"
        assert len(current_observations(db, db.get(Portfolio, portfolio), kind="instrument")) == 1


def test_financial_metric_cannot_be_used_as_a_price(fixture_mode):
    from types import SimpleNamespace
    from app.market_data.read import observation_for, usable

    ratio = Observation(
        ticker="TCS",
        kind="fundamentals",
        metric="pe_ratio",
        unit="multiple",
        value=20,
        currency="INR",
        as_of=FIXTURE_AS_OF,
        source="local_fixture",
        quality="synthetic",
        coverage=1,
    )
    holding = SimpleNamespace(ticker="TCS", currency="INR", price_observation=ratio)
    assert not usable(ratio, holding)
    assert observation_for(holding).value is None


def test_unapproved_market_feed_does_not_reuse_cached_vendor_values(client, monkeypatch):
    from app.api.v1.endpoints import market

    monkeypatch.setattr(settings, "EXTERNAL_PROVIDER_INTEGRATION_ENABLED", False)
    monkeypatch.setattr(settings, "LIVE_API_ENABLED", True)

    def forbidden(*args, **kwargs):
        pytest.fail("Unapproved feed accessed a vendor or its cached response")

    monkeypatch.setattr(market, "_from_cache", forbidden)
    response = client.get("/api/v1/market/overview")
    assert response.status_code == 200
    assert response.json()["available"] is False
    assert response.json()["source"] == "none"
    assert client.get("/api/v1/portfolio/full?mode=live").status_code == 503


def test_provider_execution_concurrency_is_bounded():
    from concurrent.futures import ThreadPoolExecutor

    release = threading.Event()
    ready = threading.Event()
    lock = threading.Lock()

    class Counting:
        active = 0
        peak = 0

        def price(self, h):
            with lock:
                self.active += 1
                self.peak = max(self.peak, self.active)
                if self.active == 2:
                    ready.set()
            try:
                release.wait(2)
                return unavailable(h["ticker"], "price")
            finally:
                with lock:
                    self.active -= 1

    counter = Counting()
    bounded = BoundedAdapter(counter, ProviderBudget(concurrency=2, timeout=3))
    try:
        with ThreadPoolExecutor(max_workers=6) as callers:
            futures = [callers.submit(bounded.call, "price", {"ticker": "TCS"}) for _ in range(6)]
            try:
                assert ready.wait(1)
            finally:
                release.set()
            assert all(f.result().quality == "missing" for f in futures)
        assert counter.peak == 2
    finally:
        release.set()
        bounded.close()


def test_legacy_future_timestamp_cannot_make_a_price_usable():
    from types import SimpleNamespace
    from app.market_data.storage import legacy_price

    now = datetime.now(timezone.utc)
    holding = SimpleNamespace(
        ticker="TCS",
        currency="INR",
        current_price=120,
        price_status="uploaded_current_price",
        price_timestamp=now + timedelta(days=1),
    )
    result = legacy_price(holding, now=now)
    assert result.value is None and result.quality == "unknown"


def test_provider_profile_does_not_relabel_preserved_file_metadata(owned, fixture_mode):
    portfolio, _ = create(
        owned[0],
        [
            HoldingBase(
                ticker="TCS",
                name="File name",
                sector="File sector",
                industry="File industry",
                quantity=1,
                average_cost=100,
            )
        ],
    )
    run_stages("synthetic")
    with SessionLocal() as db:
        holding = db.scalar(select(Holding).where(Holding.portfolio_id == portfolio))
        assert (
            holding.name == "File name"
            and holding.sector == "File sector"
            and holding.industry == "File industry"
        )
        assert holding.name_status == "from_file" and holding.sector_status == "from_file"
