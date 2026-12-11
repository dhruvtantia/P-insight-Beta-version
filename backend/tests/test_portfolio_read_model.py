"""W7 accepted-position ledger, decimal reconciliation and read isolation."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, localcontext, ROUND_DOWN
import random

import pytest
from sqlalchemy import select, event

from app.core.auth import get_current_user_id
from app.core.config import settings
from app.core.errors import PublicServiceError
from app.db.database import SessionLocal, engine
from app.main import app
from app.market_data.contracts import Observation, unavailable
from app.models.portfolio import Holding, Portfolio
from app.models.market_observation import MarketObservation
from app.models.revision import HoldingRevision
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.portfolio_manager import PortfolioManagerService
from app.services.portfolio_read_model import build_ledger, allocate
from app.services.portfolio_service import PortfolioReadService

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def position(
    ticker="TCS", *, quantity=1, cost=1, price=1, currency="INR", sector="Technology", **change
):
    observation = (
        Observation(
            ticker=ticker,
            kind="price",
            metric="close",
            value=price,
            currency="INR",
            unit="INR/share",
            as_of=NOW,
            timestamp_kind="recorded",
            source="uploaded",
            quality="uploaded_current_price",
            coverage=1,
        )
        if price is not None
        else unavailable(ticker, "price", source="uploaded", reason="no_observation")
    )
    return dict(
        ticker=ticker,
        name=ticker,
        quantity=quantity,
        average_cost=cost,
        currency=currency,
        sector=sector,
        price_observation=observation,
        **change,
    )


def ledger(positions):
    return build_ledger(positions, now=NOW)


def test_paise_round_half_up_per_position_and_reconciled_pnl():
    rows, summary, sectors, consistency = ledger(
        [
            position("AAA", quantity=1.005, cost=1, price=2),
            position("BBB", quantity=1.005, cost=1, price=1),
        ]
    )
    assert [h["cost_basis_exact"] for h in rows] == ["1.01", "1.01"]
    assert [h["market_value_exact"] for h in rows] == ["2.01", "1.01"]
    assert [h["pnl_exact"] for h in rows] == ["1.00", "0.00"]
    assert summary.total_cost_exact == "2.02" and summary.total_value_exact == "3.02"
    assert summary.total_pnl_exact == "1.00" and summary.total_pnl_pct == 49.505
    assert summary.total_pnl_pct_exact == "49.5050"
    assert sectors[0].value_exact == "3.02" and consistency.reconciled


def test_exact_ledger_survives_values_above_ieee_safe_integer():
    rows, summary, _, consistency = ledger(
        [
            position(
                "AAA", quantity=999999999999.123456, cost=999999999.9999, price=999999999.9999
            ),
            position("BBB", quantity=0.000001, cost=1, price=12345.6789),
        ]
    )
    expected = (Decimal(str(999999999999.123456)) * Decimal("999999999.9999")).quantize(
        Decimal(".01")
    ) + Decimal(".01")
    assert Decimal(summary.total_value_exact) == expected
    assert Decimal(rows[1]["market_value_exact"]) == Decimal(".01")
    assert (
        consistency.summary_value_exact
        == consistency.holdings_value_exact
        == consistency.sectors_value_exact
    )


def test_partial_allocations_are_explicit_and_do_not_claim_portfolio_pnl_or_weights():
    rows, summary, sectors, consistency = ledger(
        [
            position("AAA", cost=100, price=120),
            position("BBB", cost=200, price=None),
            position("CCC", cost=300, price=None, sector="Unpriced sector"),
        ]
    )
    assert summary.total_cost_exact == "600.00" and summary.total_value_exact == "120.00"
    assert summary.total_pnl is None and summary.total_pnl_exact is None
    assert (
        summary.coverage_pct == 33.33
        and summary.priced_holdings == 1
        and summary.missing_holdings == 2
    )
    assert all(h["weight"] is None for h in rows)
    assert [h["available_weight_pct"] for h in rows] == [100, None, None]
    assert rows[0]["pnl_exact"] == "20.00" and rows[1]["market_value_exact"] is None
    assert len(sectors) == 1 and sectors[0].weight_basis == "available_prices"
    assert sectors[0].priced_holdings == 1 and sectors[0].missing_holdings == 1
    assert sectors[0].coverage_pct == 50 and not sectors[0].valuation_complete
    assert consistency.reconciled


@pytest.mark.parametrize("currency", [None, "USD", "inr", ""])
def test_unknown_or_foreign_currency_withholds_aggregate_cost_and_value(currency):
    rows, summary, sectors, _ = ledger([position(currency=currency)])
    assert summary.total_cost_exact is None and summary.total_value_exact is None
    assert summary.unsupported_currency_holdings == 1 and summary.total_pnl is None
    assert rows[0]["cost_basis_exact"] is None and rows[0]["pnl_exact"] is None and sectors == []


def test_no_prices_is_unavailable_while_an_empty_portfolio_is_explicitly_zero():
    _, summary, sectors, consistency = ledger([position(price=None)])
    assert summary.total_value_exact is None and not summary.valuation_complete
    assert summary.total_cost_exact == "1.00" and sectors == [] and consistency.reconciled
    _, empty, sectors, consistency = ledger([])
    assert empty.total_value_exact == empty.total_cost_exact == empty.total_pnl_exact == "0.00"
    assert (
        empty.total_pnl_pct is None
        and empty.valuation_complete
        and sectors == []
        and consistency.reconciled
    )


def test_valid_sub_paise_positions_round_to_zero_without_invented_returns():
    rows, summary, _, _ = ledger([position(quantity=0.000001, cost=0.0001, price=0.0001)])
    assert rows[0]["market_value_exact"] == rows[0]["cost_basis_exact"] == "0.00"
    assert rows[0]["weight"] is None and rows[0]["pnl_pct"] is None
    assert summary.total_pnl_pct is None and summary.valuation_complete
    assert not summary.allocation_available


def test_very_large_return_percentage_retains_four_exact_decimal_places():
    rows, summary, _, _ = ledger([position(quantity=12345.6789, cost=0.0001, price=999999999.9999)])
    numerator = Decimal(summary.total_pnl_exact)
    denominator = Decimal(summary.total_cost_exact)
    expected = format((numerator / denominator * 100).quantize(Decimal(".0001")), ".4f")
    assert rows[0]["pnl_pct_exact"] == summary.total_pnl_pct_exact == expected


@pytest.mark.parametrize("count", [3, 7, 37, 101])
def test_allocation_largest_remainders_sum_to_exactly_one_hundred(count):
    shares = allocate([Decimal(1)] * count)
    assert sum(shares) == Decimal(100)
    assert shares == sorted(shares, reverse=True)  # Equal remainders use accepted ordinal.
    assert max(shares) - min(shares) <= Decimal(".0001")


def test_ledger_ignores_global_decimal_context_and_reconciles_random_fixtures():
    generator = random.Random(714)
    with localcontext() as context:
        context.prec = 7
        context.rounding = ROUND_DOWN
        for iteration in range(40):
            positions = [
                position(
                    f"T{i}",
                    quantity=generator.randint(1, 1000000) / 1000,
                    cost=generator.randint(1, 100000) / 10000,
                    price=generator.randint(1, 100000) / 10000 if (i + iteration) % 5 else None,
                    sector=f"Sector {i % 3}",
                )
                for i in range(17)
            ]
            rows, summary, sectors, consistency = ledger(positions)
            assert consistency.reconciled

            # Exact strings can be summed with integer paise without relying on context.
            def paise(s):
                return int(s.replace(".", ""))

            assert paise(summary.total_value_exact) == sum(
                paise(h["market_value_exact"]) for h in rows if h["market_value_exact"] is not None
            )
            assert sum(round(s.weight_pct * 10000) for s in sectors) == 1000000


@pytest.mark.parametrize(
    "field,value",
    [
        ("quantity", 0),
        ("quantity", -1),
        ("average_cost", float("nan")),
        ("quantity", float("inf")),
        ("quantity", True),
        ("average_cost", 1e30),
    ],
)
def test_invalid_position_units_fail_closed(field, value):
    p = position()
    p[field] = value
    with pytest.raises((ValueError, ArithmeticError)):
        ledger([p])


@pytest.fixture
def owned(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_SCHEDULE_ENRICHMENT", False)
    with SessionLocal.begin() as db:
        owners = [User(supabase_user_id="w7-first"), User(supabase_user_id="w7-second")]
        db.add_all(owners)
        db.flush()
        return [u.id for u in owners]


def create(owner, *, price=120, ticker="TCS"):
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
            [
                HoldingBase(
                    ticker=ticker,
                    name="File name",
                    quantity=1.005,
                    average_cost=100,
                    current_price=price,
                    sector="File sector",
                )
            ],
            "w7.csv",
            source_content=b"synthetic-w7",
        )
        return portfolio.id, portfolio.active_revision_id


def test_owned_snapshot_uses_accepted_financial_units_and_file_metadata(owned):
    portfolio, revision = create(owned[0])
    with SessionLocal.begin() as db:
        projected = db.scalar(select(Holding).where(Holding.portfolio_id == portfolio))
        projected.name, projected.sector, projected.current_price = (
            "Mutated name",
            "Mutated sector",
            999,
        )
    with SessionLocal() as db:
        bundle = PortfolioReadService(db, user_id=owned[0]).read_bundle(
            portfolio_id=portfolio, revision_id=revision
        )
        h = bundle.holdings[0]
        assert h.name == "File name" and h.sector == "File sector"
        assert h.quantity_exact == "1.005" and h.market_value_exact == "120.60"
        assert (
            bundle.summary.total_cost_exact == "100.50"
            and bundle.summary.total_pnl_exact == "20.10"
        )
        assert (
            h.provenance
            == bundle.summary.provenance
            == bundle.sectors[0].provenance
            == bundle.meta.provenance
        )
        assert (
            h.provenance.revision_id == revision
            and h.provenance.position_source == "accepted_revision"
        )
        assert h.provenance.accepted_at.tzinfo is not None
        assert bundle.consistency.reconciled and bundle.risk_snapshot is None


def test_other_owner_and_legacy_scope_cannot_read_owned_positions(owned):
    portfolio, revision = create(owned[0])
    for owner in (owned[1], None):
        with SessionLocal() as db:
            reader = PortfolioReadService(db, user_id=owner)
            assert reader.read_bundle().holdings == []
            with pytest.raises(PublicServiceError) as error:
                reader.read_bundle(portfolio_id=portfolio, revision_id=revision)
            assert error.value.status_code == 404


def test_expected_revision_or_observation_token_prevents_stitching_different_reads(owned):
    portfolio, revision = create(owned[0])
    with SessionLocal() as db:
        reader = PortfolioReadService(db, user_id=owned[0])
        original = reader.read_bundle(portfolio_id=portfolio)
        token = original.meta.provenance.read_token
        repeated = reader.read_bundle(portfolio_id=portfolio, expected_read_token=token)
        assert repeated.meta.provenance.read_token == token
        with pytest.raises(PublicServiceError) as error:
            reader.read_bundle(portfolio_id=portfolio, revision_id=revision + 1)
        assert error.value.status_code == 409
        # Freshness is part of the selected financial state, not the response clock.
        future = original.meta.provenance.read_at + timedelta(days=8)
        with pytest.raises(PublicServiceError) as error:
            reader.read_bundle(portfolio_id=portfolio, expected_read_token=token, now=future)
        assert error.value.status_code == 409


def test_projection_or_revision_owner_corruption_is_rejected(owned):
    portfolio, _ = create(owned[0])
    with SessionLocal.begin() as db:
        row = db.scalar(select(Holding).where(Holding.portfolio_id == portfolio))
        row.quantity = 999
    with SessionLocal() as db:
        with pytest.raises(PublicServiceError) as error:
            PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert error.value.status_code == 409


def test_core_has_no_provider_history_risk_quant_or_snapshot_dependency(owned, monkeypatch):
    portfolio, _ = create(owned[0])

    def forbidden(*args, **kwargs):
        raise AssertionError("Deferred computation entered the core read")

    monkeypatch.setattr(PortfolioReadService, "compute_risk_snapshot", forbidden)
    from app.data_providers.uploaded_provider import UploadedPortfolioProvider

    monkeypatch.setattr(UploadedPortfolioProvider, "get_holdings", forbidden)
    from app.services.snapshot_service import SnapshotReadService

    monkeypatch.setattr(SnapshotReadService, "get_recent_history", forbidden)
    for name in ("FEATURE_HISTORY", "FEATURE_QUANT", "FEATURE_FUNDAMENTALS"):
        monkeypatch.setattr(settings, name, False)
    with SessionLocal() as db:
        bundle = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert bundle.summary.total_value_exact == "120.60"
        assert bundle.meta.deferred_features == ["history", "risk", "quant"]


def test_http_bundle_and_compatibility_reads_share_identity_and_exact_amounts(client, owned):
    portfolio, revision = create(owned[0])
    app.dependency_overrides[get_current_user_id] = lambda: owned[0]
    try:
        query = f"portfolio_id={portfolio}&revision_id={revision}"
        bundle = client.get("/api/v1/portfolio/full?" + query)
        assert bundle.status_code == 200
        payload = bundle.json()
        token = payload["meta"]["provenance"]["read_token"]
        query += "&expected_read_token=" + token
        summary = client.get("/api/v1/portfolio/summary?" + query).json()
        holdings = client.get("/api/v1/portfolio/?" + query).json()
        sectors = client.get("/api/v1/portfolio/sectors?" + query).json()
        assert (
            summary["total_value_exact"]
            == payload["summary"]["total_value_exact"]
            == holdings[0]["market_value_exact"]
            == sectors[0]["value_exact"]
        )
        assert all(x["provenance"]["read_token"] == token for x in [summary, *holdings, *sectors])
        assert (
            client.get("/api/v1/portfolio/summary?" + query.replace(token, "a" * 64)).status_code
            == 409
        )
        app.dependency_overrides[get_current_user_id] = lambda: owned[1]
        assert client.get("/api/v1/portfolio/full?" + query).status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


def test_read_query_count_is_bounded_and_does_not_write_or_modify_accepted_payloads(owned):
    with SessionLocal() as db:
        p = PortfolioManagerService(db, user_id=owned[0]).save_uploaded_portfolio(
            [
                HoldingBase(
                    ticker=f"T{i}",
                    name=f"Synthetic {i}",
                    quantity=1,
                    average_cost=1,
                    current_price=2,
                )
                for i in range(100)
            ],
            "synthetic-many.csv",
            source_content=b"synthetic-many",
        )
        portfolio, revision = p.id, p.active_revision_id
    statements = []

    def capture(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    with SessionLocal() as db:
        before = db.scalar(
            select(HoldingRevision.payload).where(HoldingRevision.revision_id == revision)
        )
        event.listen(engine, "before_cursor_execute", capture)
        try:
            PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        finally:
            event.remove(engine, "before_cursor_execute", capture)
        assert len(statements) <= 12
        assert all(s.lstrip().upper().startswith("SELECT") for s in statements)
        assert not db.dirty and not db.new and not db.deleted
        assert (
            db.scalar(
                select(HoldingRevision.payload).where(HoldingRevision.revision_id == revision)
            )
            == before
        )


def test_ambiguous_active_selection_is_rejected_but_explicit_identity_is_usable(owned):
    first, _ = create(owned[0])
    second, _ = create(owned[0], ticker="INFY")
    with SessionLocal.begin() as db:
        db.get(Portfolio, first).is_active = True
    with SessionLocal() as db:
        reader = PortfolioReadService(db, user_id=owned[0])
        with pytest.raises(PublicServiceError) as error:
            reader.read_bundle()
        assert error.value.status_code == 409
        assert reader.read_bundle(portfolio_id=second).meta.portfolio_id == second


def test_foreign_owner_revision_pointer_and_disabled_owner_fail_closed(owned):
    portfolio, _ = create(owned[0])
    _, foreign_revision = create(owned[1])
    with SessionLocal.begin() as db:
        db.get(Portfolio, portfolio).active_revision_id = foreign_revision
    with SessionLocal() as db:
        with pytest.raises(PublicServiceError) as error:
            PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert error.value.status_code == 409
    with SessionLocal.begin() as db:
        db.get(User, owned[0]).is_disabled = True
    with SessionLocal() as db:
        with pytest.raises(PublicServiceError) as error:
            PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert error.value.status_code == 403


def test_corrupt_observation_has_a_stable_error_without_raw_payload(owned):
    portfolio, _ = create(owned[0])
    with SessionLocal.begin() as db:
        row = db.scalar(
            select(MarketObservation).where(MarketObservation.portfolio_id == portfolio)
        )
        row.payload = {**row.payload, "raw": "private-provider-payload"}
    with SessionLocal() as db:
        with pytest.raises(PublicServiceError) as error:
            PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert error.value.status_code == 409 and "private" not in error.value.detail


def test_duplicate_legacy_instruments_are_not_silently_collapsed():
    with SessionLocal.begin() as db:
        p = Portfolio(name="Synthetic legacy", source="uploaded", is_active=True)
        db.add(p)
        db.flush()
        db.add_all(
            [
                Holding(
                    portfolio_id=p.id, ticker="DUP", name="Duplicate", quantity=q, average_cost=100
                )
                for q in (1, 2)
            ]
        )
    with SessionLocal() as db:
        with pytest.raises(PublicServiceError) as error:
            PortfolioReadService(db).read_bundle()
        assert error.value.status_code == 409


def test_no_job_and_optional_enrichment_cannot_keep_a_fully_priced_core_waiting(owned):
    portfolio, _ = create(owned[0])
    with SessionLocal() as db:
        bundle = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert bundle.meta.lifecycle_state == "ready" and not bundle.meta.incomplete
        assert bundle.meta.enrichment_complete
        assert bundle.sectors[0].price_sources == {"uploaded": 1}
        assert bundle.sectors[0].classification_sources == {"from_file": 1}


def test_missing_file_classification_cannot_reuse_an_unverified_projection(owned):
    with SessionLocal() as db:
        p = PortfolioManagerService(db, user_id=owned[0]).save_uploaded_portfolio(
            [
                HoldingBase(
                    ticker="TCS", name="TCS", quantity=1, average_cost=100, current_price=120
                )
            ],
            "synthetic-unclassified.csv",
            source_content=b"synthetic-unclassified",
        )
        portfolio = p.id
    with SessionLocal.begin() as db:
        h = db.scalar(select(Holding).where(Holding.portfolio_id == portfolio))
        h.name, h.sector, h.sector_status = (
            "Unverified provider name",
            "Unverified sector",
            "yfinance",
        )
    with SessionLocal() as db:
        bundle = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert bundle.holdings[0].name == "TCS" and bundle.holdings[0].sector == "Unknown"
        assert bundle.holdings[0].sector_status == "unknown"
        assert bundle.sectors[0].classification_sources == {"unknown": 1}


def test_legacy_backfill_keeps_snapshot_origin_without_claiming_file_or_market_provenance(owned):
    from app.services.revision_service import RevisionService

    with SessionLocal.begin() as db:
        p = Portfolio(
            name="Synthetic legacy snapshot", source="uploaded", user_id=owned[0], is_active=True
        )
        db.add(p)
        db.flush()
        db.add(
            Holding(
                portfolio_id=p.id,
                ticker="TCS",
                name="Stored name",
                sector="Stored sector",
                quantity=2,
                average_cost=100,
                current_price=120,
                currency="INR",
                price_status="live",
            )
        )
        db.flush()
        RevisionService(db, user_id=owned[0]).backfill(portfolio_id=p.id)
        portfolio = p.id
    with SessionLocal() as db:
        bundle = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert bundle.meta.provenance.position_source == "accepted_revision"
        assert bundle.meta.provenance.source_kind == "legacy_db_snapshot"
        assert bundle.holdings[0].sector_status == "legacy_unverified"
        assert (
            bundle.summary.total_cost_exact == "200.00" and bundle.summary.total_value_exact is None
        )


@pytest.mark.parametrize('opt_out', ['flag', 'environment'])
def test_synthetic_opt_out_applies_to_fundamentals_as_well_as_prices_and_profile(owned, monkeypatch, opt_out):
    from app.jobs_executor import execute_stage
    from app.services.durable_jobs import JobQueue

    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')
    monkeypatch.setattr(settings, 'JOB_PROVIDER_MODE', 'synthetic')
    monkeypatch.setattr(settings, 'UPLOAD_SCHEDULE_ENRICHMENT', True)
    with SessionLocal() as db:
        p = PortfolioManagerService(db, user_id=owned[0]).save_uploaded_portfolio(
            [HoldingBase(ticker='SYNTH', name='SYNTH', quantity=2, average_cost=100)],
            'synthetic-opt-out.csv', source_content=b'synthetic-opt-out',
        )
        portfolio = p.id
    for _ in range(4):
        with SessionLocal.begin() as db:
            queue = JobQueue(db)
            queue.dispatch()
            lease = queue.claim()
        with SessionLocal.begin() as db:
            queue = JobQueue(db)
            assert queue.publish(lease, execute_stage(lease.stage, queue.inputs(lease), 'synthetic'))
    with SessionLocal() as db:
        before = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert before.fundamentals_summary.available and before.fundamentals_summary.coverage_pct == 100
        assert before.holdings[0].name == 'Synthetic holding' and before.summary.total_value_exact == '222.00'
    monkeypatch.setattr(settings, 'JOB_PROVIDER_MODE', 'offline')
    if opt_out == 'flag':
        monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'false')
    else:
        monkeypatch.setattr(settings, 'APP_ENV', 'development')
    with SessionLocal() as db:
        after = PortfolioReadService(db, user_id=owned[0]).read_bundle(portfolio_id=portfolio)
        assert after.summary.total_value_exact is None
        assert after.holdings[0].name == 'SYNTH' and after.holdings[0].sector == 'Unknown'
        assert not after.fundamentals_summary.available
        assert after.fundamentals_summary.holdings_with_data == 0
        assert after.fundamentals_summary.coverage_pct == 0
