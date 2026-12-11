"""Cross-stage regressions discovered during the W0–W7 integration audit."""
import pytest
from sqlalchemy import event, select, func

from app.core.auth import get_current_user_id
from app.core.config import settings
from app.db.database import SessionLocal
from app.main import app
from app.models.portfolio import Portfolio, Holding
from app.models.revision import PortfolioRevision, HoldingRevision, SourceObject
from app.models.source_blob import SourceBlob
from app.models.market_observation import MarketObservation
from app.models.jobs import DurableJob
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.schemas.portfolio_mgmt import PortfolioMeta
from app.services.portfolio_manager import PortfolioManagerService


@pytest.fixture
def audit_owner(monkeypatch):
    monkeypatch.setattr(settings, "UPLOAD_SCHEDULE_ENRICHMENT", False)
    with SessionLocal.begin() as db:
        owner = User(supabase_user_id="integration-audit-owner")
        db.add(owner)
        db.flush()
        return owner.id


def saved(owner, ticker="TCS", quantity=1, price=120, cost=100):
    with SessionLocal() as db:
        p = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
            [
                HoldingBase(
                    ticker=ticker,
                    name=ticker,
                    quantity=quantity,
                    average_cost=cost,
                    current_price=price,
                    sector="Technology",
                )
            ],
            "synthetic-audit.csv",
            source_content=f"synthetic-{ticker}".encode(),
        )
        return p.id


def counts(db):
    return {
        m.__tablename__: db.scalar(select(func.count()).select_from(m))
        for m in (
            Portfolio,
            Holding,
            PortfolioRevision,
            HoldingRevision,
            SourceObject,
            SourceBlob,
            MarketObservation,
            DurableJob,
        )
    }


def test_replacement_activation_failure_rolls_back_entire_portfolio_deletion(audit_owner):
    replacement = saved(audit_owner, "REPLACEMENT")
    target = saved(audit_owner, "TARGET")
    with SessionLocal() as db:
        before = counts(db)

        def reject_replacement(session, flush_context, instances):
            if any(
                isinstance(p, Portfolio) and p.id == replacement and p.is_active
                for p in session.dirty
            ):
                raise RuntimeError("synthetic replacement failure")

        event.listen(db, "before_flush", reject_replacement)
        try:
            with pytest.raises(RuntimeError, match="synthetic replacement failure"):
                PortfolioManagerService(db, user_id=audit_owner).delete(target)
        finally:
            event.remove(db, "before_flush", reject_replacement)
            db.rollback()
        assert counts(db) == before
        assert db.get(Portfolio, target).is_active
        assert not db.get(Portfolio, replacement).is_active


def test_direct_save_locks_owner_before_mutating_active_portfolios(audit_owner, monkeypatch):
    import app.services.portfolio_manager as module

    original = module.lock_import_owner
    saved(audit_owner)
    owner_locked = False

    def lock(db, *, user_id):
        nonlocal owner_locked
        original(db, user_id=user_id)
        owner_locked = True

    monkeypatch.setattr(module, "lock_import_owner", lock)
    with SessionLocal() as db:

        def reject_unlocked_update(connection, cursor, statement, parameters, context, executemany):
            if statement.lstrip().upper().startswith("UPDATE PORTFOLIOS") and not owner_locked:
                raise RuntimeError("active portfolio changed before owner lock")

        event.listen(db.bind, "before_cursor_execute", reject_unlocked_update)
        try:
            p = PortfolioManagerService(db, user_id=audit_owner).save_uploaded_portfolio(
                [HoldingBase(ticker="NEW", name="NEW", quantity=1, average_cost=1)],
                "synthetic-new.csv",
                source_content=b"synthetic-new",
            )
            assert p.is_active
        finally:
            event.remove(db.bind, "before_cursor_execute", reject_unlocked_update)


def test_auth_disabled_observation_read_cannot_expose_owned_prices(client, audit_owner):
    target = saved(audit_owner)
    app.dependency_overrides[get_current_user_id] = lambda: None
    try:
        assert client.get(f"/api/v1/portfolios/{target}/observations").status_code == 404
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


def test_since_purchase_and_dashboard_use_identical_position_rounding(client, audit_owner):
    target = saved(audit_owner, quantity=1.005, price=1, cost=1)
    app.dependency_overrides[get_current_user_id] = lambda: audit_owner
    try:
        full = client.get(f"/api/v1/portfolio/full?portfolio_id={target}").json()
        response = client.get(f"/api/v1/portfolios/{target}/holdings/since-purchase")
        assert response.status_code == 200
        history = response.json()
        assert history["summary"]["total_invested"] == full["summary"]["total_cost"]
        assert history["summary"]["total_current_value"] == full["summary"]["total_value"]
        assert history["holdings"][0]["invested"] == full["holdings"][0]["cost_basis"]
        assert history["holdings"][0]["current_value"] == full["holdings"][0]["market_value"]
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


def test_rename_and_create_reject_blank_names_without_writes(client, audit_owner):
    target = saved(audit_owner)
    app.dependency_overrides[get_current_user_id] = lambda: audit_owner
    try:
        with SessionLocal() as db:
            original = db.get(Portfolio, target).name
            before = counts(db)
        for method, url in [
            ("post", "/api/v1/portfolios/"),
            ("patch", f"/api/v1/portfolios/{target}/rename"),
        ]:
            response = getattr(client, method)(url, json={"name": "   "})
            assert response.status_code == 422
        with SessionLocal() as db:
            assert counts(db) == before and db.get(Portfolio, target).name == original
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


@pytest.mark.parametrize(
    "metadata",
    ["[]", "null", "3", '"legacy"', "{", '{"v":NaN}', '{"v":Infinity}', '{"nested":{"v":1e400}}'],
)
def test_legacy_metadata_projection_always_matches_object_schema(metadata):
    from datetime import datetime, timezone

    stamp = datetime.now(timezone.utc)
    value = PortfolioMeta(
        id=1,
        name="Synthetic",
        source="uploaded",
        data_classification="unknown",
        is_active=False,
        source_metadata=metadata,
        created_at=stamp,
        updated_at=stamp,
    )
    assert value.source_meta_parsed == {}
    assert value.source_metadata == metadata
