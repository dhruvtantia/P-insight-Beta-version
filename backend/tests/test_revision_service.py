"""W3 revision acceptance and migration contracts."""

from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select

from app.core.config import settings
from app.db.database import SessionLocal
from app.models.portfolio import Portfolio
from app.models.revision import HoldingRevision, PortfolioRevision, SourceObject
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.revision_service import RevisionConflict, RevisionService
from app.services.computation_cache import PortfolioComputationScope


def holding(ticker):
    return HoldingBase(ticker=ticker, name=ticker, quantity=1, average_cost=100)


def setup_portfolios():
    with SessionLocal.begin() as db:
        first = User(supabase_user_id="revision-first")
        second = User(supabase_user_id="revision-second")
        db.add_all([first, second])
        db.flush()
        first_portfolio = Portfolio(user_id=first.id, name="First", source="uploaded")
        second_portfolio = Portfolio(user_id=second.id, name="Second", source="uploaded")
        db.add_all([first_portfolio, second_portfolio])
        db.flush()
        return first.id, second.id, first_portfolio.id, second_portfolio.id


def accept(db, user_id, portfolio_id, number, ticker):
    return RevisionService(db, user_id=user_id).accept(
        portfolio_id=portfolio_id, source_digest=f"{number:064x}",
        filename=f"upload-{number}.csv", media_type="text/csv", byte_size=25,
        idempotency_key=f"import-{number}", holdings=[holding(ticker)],
    )


def test_two_accepted_revisions_keep_old_holdings_and_active_pointer():
    first_user, second_user, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        first = accept(db, first_user, portfolio_id, 1, "OLD")
        first_id = first.id
    with SessionLocal.begin() as db:
        second = accept(db, first_user, portfolio_id, 2, "NEW")
        second_id = second.id
    with SessionLocal() as db:
        reader = RevisionService(db, user_id=first_user)
        assert reader.get(portfolio_id=portfolio_id, revision_id=first_id).number == 1
        assert reader.get(portfolio_id=portfolio_id, revision_id=second_id).number == 2
        assert reader.get_active(portfolio_id=portfolio_id).id == second_id
        assert reader.holdings(portfolio_id=portfolio_id, revision_id=first_id)[0].payload["ticker"] == "OLD"
        assert reader.holdings(portfolio_id=portfolio_id, revision_id=second_id)[0].payload["ticker"] == "NEW"
        other = RevisionService(db, user_id=second_user)
        assert other.get(portfolio_id=portfolio_id, revision_id=first_id) is None
        assert other.get_active(portfolio_id=portfolio_id) is None
        assert other.holdings(portfolio_id=portfolio_id, revision_id=first_id) == []


def test_idempotent_and_failed_acceptance_preserve_active_revision():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        first = accept(db, user_id, portfolio_id, 1, "OLD")
        first_id = first.id
    with SessionLocal.begin() as db:
        assert accept(db, user_id, portfolio_id, 1, "OLD").id == first_id
    with SessionLocal.begin() as db:
        with pytest.raises(RevisionConflict):
            RevisionService(db, user_id=user_id).accept(
                portfolio_id=portfolio_id, source_digest=f"{2:064x}",
                filename="other.csv", media_type="text/csv", byte_size=25,
                idempotency_key="import-1", holdings=[holding("NEW")],
            )
    with pytest.raises(AttributeError):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=user_id).accept(
                portfolio_id=portfolio_id, source_digest=f"{3:064x}",
                filename="bad.csv", media_type="text/csv", byte_size=25,
                idempotency_key="import-3", holdings=[object()],
            )
    with SessionLocal() as db:
        assert RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id).id == first_id
        assert len(db.scalars(select(PortfolioRevision)).all()) == 1
        assert db.scalars(select(HoldingRevision)).one().payload["ticker"] == "OLD"
        assert len(db.scalars(select(SourceObject)).all()) == 1


def test_upgrade_from_w2_preserves_old_portfolio_without_false_revision(monkeypatch, tmp_path):
    url = f"sqlite:///{tmp_path / 'w3-upgrade.db'}"
    monkeypatch.setattr(settings, "DATABASE_URL", url)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    command.upgrade(config, "8d2f0c1e6a72")
    engine = create_engine(url)
    with engine.begin() as connection:
        connection.exec_driver_sql("INSERT INTO users (supabase_user_id, email) VALUES ('old-owner', 'old@example.invalid')")
        connection.exec_driver_sql("INSERT INTO portfolios (user_id, name, source, is_active) VALUES (1, 'Old', 'uploaded', 1)")
    command.upgrade(config, "head")
    assert {"source_objects", "portfolio_revisions", "holding_revisions"} <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT name, active_revision_id FROM portfolios WHERE id=1").one()
        assert row == ("Old", None)
    engine.dispose()


def test_accept_requires_caller_transaction_and_reuses_source_digest():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal() as db:
        with pytest.raises(ValueError, match="caller-owned transaction"):
            accept(db, user_id, portfolio_id, 1, "SAME")
    with SessionLocal.begin() as db:
        first = accept(db, user_id, portfolio_id, 1, "SAME")
        first_source_id = first.source_object_id
    with SessionLocal.begin() as db:
        second = RevisionService(db, user_id=user_id).accept(
            portfolio_id=portfolio_id, source_digest=f"{1:064x}",
            filename="upload-1.csv", media_type="text/csv", byte_size=25,
            idempotency_key="import-again", holdings=[holding("SAME")],
        )
        assert second.number == 2
        assert second.source_object_id == first_source_id
    with SessionLocal() as db:
        assert len(db.scalars(select(SourceObject)).all()) == 1


def test_private_cache_scope_uses_persisted_revision_when_available():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        accept(db, user_id, portfolio_id, 1, "OLD")
    with SessionLocal() as db:
        portfolio = db.get(Portfolio, portfolio_id)
        scope = PortfolioComputationScope.from_portfolio(user_id, portfolio)
        assert scope.revision == f"revision:{portfolio.active_revision_id}"
        portfolio.updated_at = None
        assert PortfolioComputationScope.from_portfolio(user_id, portfolio) == scope
