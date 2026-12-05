"""W3 revision acceptance and migration contracts."""

from pathlib import Path
import sys

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.config import settings
from app.db.database import SessionLocal
from app.main import app
from app.models.portfolio import Holding, Portfolio
from app.models.revision import HoldingRevision, PortfolioRevision, SourceObject
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.revision_service import RevisionConflict, RevisionService
from app.services.computation_cache import PortfolioComputationScope
from app.services.portfolio_manager import PortfolioManagerService
from app.commands.backfill_portfolio_revisions import inventory, main as backfill_main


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
        connection.exec_driver_sql(
            "INSERT INTO holdings (portfolio_id, ticker, name, quantity, average_cost) "
            "VALUES (1, 'OLD', 'Old Holding', 2, 100)"
        )
    command.upgrade(config, "head")
    assert {"source_objects", "portfolio_revisions", "holding_revisions"} <= set(inspect(engine).get_table_names())
    with engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT name, active_revision_id FROM portfolios WHERE id=1").one()
        assert row == ("Old", None)
    with Session(engine) as db:
        with db.begin():
            revision = RevisionService(db, user_id=1).backfill(portfolio_id=1)
            revision_id = revision.id
            assert revision.number == 1
    with Session(engine) as db:
        service = RevisionService(db, user_id=1)
        assert service.get_active(portfolio_id=1).number == 1
        assert service.holdings(portfolio_id=1, revision_id=revision_id)[0].payload["ticker"] == "OLD"
        assert db.scalar(select(Holding).where(Holding.portfolio_id == 1)).ticker == "OLD"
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


def test_backfill_captures_owned_legacy_holdings_once():
    user_id, other_user_id, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.add(Holding(
            portfolio_id=portfolio_id, ticker="TCS", name="TCS", quantity=2,
            average_cost=100, current_price=120, currency="INR",
        ))
    with SessionLocal.begin() as db:
        revision = RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
        revision_id = revision.id
        assert revision.number == 1
    with SessionLocal.begin() as db:
        assert RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id).id == revision_id
    with SessionLocal() as db:
        service = RevisionService(db, user_id=user_id)
        assert service.get_active(portfolio_id=portfolio_id).id == revision_id
        assert service.holdings(portfolio_id=portfolio_id, revision_id=revision_id)[0].payload["ticker"] == "TCS"
        assert db.scalar(select(SourceObject)).media_type == "application/vnd.pinsight.legacy-holdings+json"
        assert db.scalar(select(SourceObject)).storage_key is None
        assert len(db.scalars(select(Holding)).all()) == 1
        assert RevisionService(db, user_id=other_user_id).get_active(portfolio_id=portfolio_id) is None
        with pytest.raises(ValueError, match="Portfolio not found"):
            with SessionLocal.begin() as other_db:
                RevisionService(other_db, user_id=other_user_id).backfill(portfolio_id=portfolio_id)


def test_backfill_failure_rolls_back_and_preserves_legacy_holdings(monkeypatch):
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.add(Holding(
            portfolio_id=portfolio_id, ticker="BAD", name="BAD", quantity=1,
            average_cost=100,
        ))

    def fail_holding_revision(**_kwargs):
        raise RuntimeError("simulated failure after revision creation")

    monkeypatch.setattr("app.services.revision_service.HoldingRevision", fail_holding_revision)
    with pytest.raises(RuntimeError, match="simulated failure"):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None
        assert db.scalars(select(PortfolioRevision)).all() == []
        assert db.scalars(select(SourceObject)).all() == []
        assert db.scalar(select(Holding).where(Holding.portfolio_id == portfolio_id)).ticker == "BAD"


def test_backfill_rejects_unowned_legacy_portfolio():
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        portfolio = Portfolio(name="Unowned", source="uploaded")
        db.add(portfolio)
        db.flush()
        portfolio_id = portfolio.id
        db.add(Holding(portfolio_id=portfolio_id, ticker="OLD", name="OLD", quantity=1, average_cost=1))
    with pytest.raises(ValueError, match="Portfolio not found"):
        with SessionLocal.begin() as db:
            RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "OLD"


def test_backfill_inventory_excludes_ownerless_and_existing_revisions():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        ownerless = Portfolio(name="Unowned", source="uploaded")
        db.add(ownerless)
        db.flush()
        db.add_all([
            Holding(portfolio_id=portfolio_id, ticker="OWN", name="OWN", quantity=1, average_cost=1),
            Holding(portfolio_id=ownerless.id, ticker="OLD", name="OLD", quantity=1, average_cost=1),
        ])
    with SessionLocal() as db:
        eligible, skipped_ownerless, inconsistent = inventory(db)
        assert eligible == [(portfolio_id, user_id)]
        assert skipped_ownerless == 1
        assert inconsistent == 0
    with SessionLocal.begin() as db:
        RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
    with SessionLocal() as db:
        eligible, skipped_ownerless, inconsistent = inventory(db)
        assert eligible == []
        assert skipped_ownerless == 1
        assert inconsistent == 0


def test_active_revision_route_is_owner_scoped(client):
    user_id, other_user_id, portfolio_id, empty_portfolio_id = setup_portfolios()
    with SessionLocal.begin() as db:
        accept(db, user_id, portfolio_id, 1, "TCS")
    url = f"/api/v1/portfolios/{portfolio_id}/revisions/active"
    try:
        app.dependency_overrides[get_current_user_id] = lambda: user_id
        response = client.get(url)
        assert response.status_code == 200
        assert response.json()["number"] == 1
        assert response.json()["holdings"][0]["ticker"] == "TCS"
        assert client.get(f"/api/v1/portfolios/{empty_portfolio_id}/revisions/active").status_code == 404

        app.dependency_overrides[get_current_user_id] = lambda: other_user_id
        assert client.get(url).status_code == 404

        app.dependency_overrides[get_current_user_id] = lambda: None
        assert client.get(url).status_code == 401
    finally:
        app.dependency_overrides.pop(get_current_user_id, None)


def test_backfill_command_dry_run_and_expected_count(monkeypatch, capsys):
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.add(Holding(portfolio_id=portfolio_id, ticker="TCS", name="TCS", quantity=1, average_cost=1))
    monkeypatch.setattr(sys, "argv", ["backfill_portfolio_revisions"])
    backfill_main()
    assert "Eligible owned portfolios: 1" in capsys.readouterr().out
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None

    monkeypatch.setattr(sys, "argv", ["backfill_portfolio_revisions", "--apply"])
    with pytest.raises(SystemExit):
        backfill_main()
    monkeypatch.setattr(sys, "argv", [
        "backfill_portfolio_revisions", "--apply", "--expected-count", "0",
    ])
    with pytest.raises(SystemExit):
        backfill_main()
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None

    monkeypatch.setattr(sys, "argv", [
        "backfill_portfolio_revisions", "--apply", "--expected-count", "1",
    ])
    backfill_main()
    with SessionLocal() as db:
        assert RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id).number == 1


def test_delete_revisioned_portfolio_keeps_shared_source_until_last_reference():
    user_id, _, first_portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        second = Portfolio(user_id=user_id, name="Second owned", source="uploaded")
        db.add(second)
        db.flush()
        second_portfolio_id = second.id
        db.add_all([
            Holding(portfolio_id=first_portfolio_id, ticker="FIRST", name="First", quantity=1, average_cost=1),
            Holding(portfolio_id=second_portfolio_id, ticker="SECOND", name="Second", quantity=1, average_cost=1),
        ])
    with SessionLocal.begin() as db:
        accept(db, user_id, first_portfolio_id, 1, "FIRST")
        RevisionService(db, user_id=user_id).accept(
            portfolio_id=second_portfolio_id, source_digest=f"{1:064x}",
            filename="same.csv", media_type="text/csv", byte_size=25,
            idempotency_key="second-import", holdings=[holding("SECOND")],
        )
    with SessionLocal() as db:
        assert PortfolioManagerService(db, user_id=user_id).delete(first_portfolio_id).success
    with SessionLocal() as db:
        assert db.get(Portfolio, first_portfolio_id) is None
        assert len(db.scalars(select(SourceObject)).all()) == 1
        assert len(db.scalars(select(PortfolioRevision)).all()) == 1
        assert RevisionService(db, user_id=user_id).get_active(portfolio_id=second_portfolio_id)
        assert db.scalar(select(Holding).where(Holding.portfolio_id == second_portfolio_id))
    with SessionLocal() as db:
        assert PortfolioManagerService(db, user_id=user_id).delete(second_portfolio_id).success
    with SessionLocal() as db:
        assert db.scalars(select(PortfolioRevision)).all() == []
        assert db.scalars(select(HoldingRevision)).all() == []
        assert db.scalars(select(SourceObject)).all() == []


def test_failed_revisioned_refresh_keeps_previous_visible_holdings(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv",
            source_content=b"ticker,quantity,average_cost\nOLD,1,100\n",
        )
        portfolio_id = portfolio.id
        original_revision_id = portfolio.active_revision_id

    original_accept = RevisionService.accept

    def fail_after_staging(self, **kwargs):
        original_accept(self, **kwargs)
        raise RuntimeError("simulated failure after revision staging")

    monkeypatch.setattr(RevisionService, "accept", fail_after_staging)
    with pytest.raises(RuntimeError, match="simulated failure"):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=user_id).refresh_portfolio(
                portfolio_id, [holding("NEW")], "new.csv",
                source_content=b"ticker,quantity,average_cost\nNEW,1,100\n",
            )

    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id == original_revision_id
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "OLD"
        assert db.scalars(select(PortfolioRevision)).one().id == original_revision_id
        assert len(db.scalars(select(SourceObject)).all()) == 1


def test_authenticated_upload_and_refresh_require_source_bytes(monkeypatch):
    user_id, _, portfolio_id, _ = setup_portfolios()
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    with SessionLocal.begin() as db:
        db.add(Holding(
            portfolio_id=portfolio_id, ticker="OLD", name="Old", quantity=1, average_cost=100,
        ))
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        with pytest.raises(ValueError, match="original source bytes"):
            manager.save_uploaded_portfolio([holding("NEW")], "new.csv")
        with pytest.raises(ValueError, match="original source bytes"):
            manager.refresh_portfolio(portfolio_id, [holding("NEW")], "new.csv")
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "OLD"
        assert db.scalars(select(PortfolioRevision)).all() == []


def test_failed_new_upload_does_not_deactivate_previous_portfolio(monkeypatch):
    user_id, _, active_portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.get(Portfolio, active_portfolio_id).is_active = True

    original_accept = RevisionService.accept

    def fail_after_staging(self, **kwargs):
        original_accept(self, **kwargs)
        raise RuntimeError("synthetic upload failure after revision staging")

    monkeypatch.setattr(RevisionService, "accept", fail_after_staging)
    with pytest.raises(RuntimeError, match="synthetic upload failure"):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
                [holding("NEW")], "new.csv",
                source_content=b"ticker,quantity,average_cost\nNEW,1,100\n",
            )
    with SessionLocal() as db:
        assert db.get(Portfolio, active_portfolio_id).is_active is True
        assert len(db.scalars(select(Portfolio)).all()) == 2
        assert db.scalars(select(PortfolioRevision)).all() == []
        assert db.scalars(select(SourceObject)).all() == []
