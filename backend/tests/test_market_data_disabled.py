import httpx
import pytest
from types import SimpleNamespace

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.schemas.portfolio import HoldingBase


# External adapters are exercised with mocked transports in this integration profile.
pytestmark = pytest.mark.provider_integration


def _holding():
    return HoldingBase(
        ticker="FIXTURE.NS", name="FIXTURE.NS", quantity=2, average_cost=100,
    )


@pytest.mark.asyncio
async def test_disabled_market_data_blocks_provider_entry_points(monkeypatch):
    from app.analytics import benchmark
    from app.data_providers import live_provider
    from app.data_providers.file_provider import FileDataProvider
    from app.ingestion.sector_enrichment import enrich_holdings
    from app.services.history_service import build_and_store_portfolio_history
    from app.services.upload_v2_service import pre_warm_uploaded_quant_cache

    def forbidden(*_args, **_kwargs):
        raise AssertionError("disabled market data reached a provider or database")

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", False)
    monkeypatch.setattr(settings, "FINANCIAL_MODELING_PREP_API_KEY", "synthetic-key")
    monkeypatch.setattr(settings, "NEWS_API_KEY", "synthetic-key")
    monkeypatch.setattr(live_provider, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(live_provider.yf, "Ticker", forbidden)
    monkeypatch.setattr(live_provider.yf, "download", forbidden)
    monkeypatch.setattr(httpx, "get", forbidden)

    assert live_provider._fetch_fundamentals_single("FIXTURE.NS") == {}
    assert live_provider._fetch_fmp_fundamentals("FIXTURE.NS") == {}
    assert live_provider._fetch_fmp_peers("FIXTURE.NS") == []
    assert live_provider._fetch_live_prices_batch(["FIXTURE.NS"]) == {}
    assert live_provider._fetch_newsapi_articles(["FIXTURE.NS"]) == []
    assert benchmark.fetch_benchmark_live()["source"] == "unavailable"
    assert (await live_provider.LiveAPIProvider().get_price_history("FIXTURE.NS"))["source"] == "unavailable"

    provider = FileDataProvider()
    assert (await provider.get_price_history("FIXTURE.NS"))["source"] == "unavailable"
    assert (await provider.get_fundamentals("FIXTURE.NS"))["source"] == "unavailable"
    assert await provider.get_news(["FIXTURE.NS"]) == []

    _, records, _, _ = enrich_holdings([_holding()])
    assert records[0].attempted_sources == []
    assert records[0].fundamentals_status == "unavailable"
    history = build_and_store_portfolio_history(1, [_holding()], forbidden)
    assert history["error"] == FailureReason.MARKET_DISABLED.value
    await pre_warm_uploaded_quant_cache(forbidden, 1)


def test_provider_profile_without_metrics_is_not_fetched_fundamentals(monkeypatch):
    from app.data_providers import live_provider
    from app.ingestion.sector_enrichment import enrich_holdings

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", True)
    monkeypatch.setattr(live_provider, "YFINANCE_AVAILABLE", True)
    monkeypatch.setattr(live_provider, "_fund_from_cache", lambda _ticker: None)
    monkeypatch.setattr(live_provider, "_store_fund", lambda *_args: None)
    monkeypatch.setattr(live_provider, "_fetch_fundamentals_single", lambda _ticker: {
        "source": "yfinance", "name": "Fixture Co", "sector": "Technology",
        "industry": "Software", "pe_ratio": None,
    })
    monkeypatch.setattr(live_provider, "_fetch_fmp_fundamentals", lambda _ticker: {})

    _, records, _, _ = enrich_holdings([_holding()])
    assert records[0].sector_status == "yfinance"
    assert records[0].fundamentals_status == "unavailable"


def test_disabled_history_does_not_override_superseding_revision(monkeypatch):
    from app.services import history_service, revision_service

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", False)
    monkeypatch.setattr(revision_service, "lock_current_import", lambda *_args, **_kwargs: False)
    history_service._HISTORY_BUILD_STATUS.clear()
    history_service.set_history_build_status(17, "pending", revision_id=2)
    try:
        result = history_service.build_and_store_portfolio_history(
            17, [_holding()], lambda: SimpleNamespace(close=lambda: None),
            expected_user_id=1, expected_revision_id=1,
        )
        assert result["error"] == "superseded"
        assert history_service.get_history_build_status(17)["status"] == "pending"
    finally:
        history_service._HISTORY_BUILD_STATUS.clear()


def test_disabled_market_data_upload_is_usable_without_false_provider_labels(
    client, monkeypatch,
):
    from app.db.database import SessionLocal
    from app.models.history import BenchmarkHistory
    from app.models.portfolio import Holding

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", False)
    response = client.post(
        "/api/v1/upload/v2/confirm",
        files={"file": ("synthetic.csv", b"ticker,quantity,average_cost\nFIXTURE.NS,2,100\n", "text/csv")},
        data={"column_mapping": '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}'},
    )
    assert response.status_code == 200
    portfolio_id = response.json()["portfolio_id"]
    assert response.json()["portfolio_usable"] is True

    status = client.get(f"/api/v1/upload/v2/status/{portfolio_id}").json()
    # Unowned compatibility does not create a durable accepted revision/job.
    assert response.json()['job_id'] is None
    assert response.json()['enrichment_started'] is False
    assert status["enrichment_complete"] is False
    assert status["holdings"][0]["fundamentals_status"] == "pending"
    with SessionLocal() as db:
        holding = db.query(Holding).filter_by(portfolio_id=portfolio_id).one()
        assert holding.price_status == "pending"
        assert holding.price_source is None
        assert holding.price_failure_reason is None
        assert db.query(BenchmarkHistory).count() == 0

    full = client.get("/api/v1/portfolio/full?mode=uploaded")
    assert full.status_code == 200
    assert full.json()["meta"]["data_classification"] == "user_supplied"
    assert full.json()["holdings"][0]["market_value_uses_fallback"] is False
    assert full.json()["summary"]["total_value"] is None


def test_disabled_market_data_legacy_upload_does_not_fetch_prices(
    client, monkeypatch,
):
    from app.db.database import SessionLocal
    from app.models.portfolio import Holding, Portfolio

    monkeypatch.setattr(settings, "LIVE_API_ENABLED", False)
    response = client.post(
        "/api/v1/upload/confirm",
        files={"file": ("synthetic.csv", b"ticker,quantity,average_cost\nFIXTURE.NS,2,100\n", "text/csv")},
        data={"column_mapping": '{"ticker":"ticker","quantity":"quantity","average_cost":"average_cost"}'},
    )
    assert response.status_code == 200
    with SessionLocal() as db:
        portfolio_id = db.query(Portfolio).filter_by(is_active=True).one().id
        holding = db.query(Holding).filter_by(portfolio_id=portfolio_id).one()
        assert holding.price_status == "pending"
        assert holding.price_source is None
        assert holding.price_failure_reason is None
