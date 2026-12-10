"""W3 revision acceptance and migration contracts."""

from hashlib import sha256
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.config import settings
from app.db.database import SessionLocal
from app.main import app
from app.models.portfolio import Holding, Portfolio
from app.models.broker_connection import BrokerConnection
from app.models.history import PortfolioHistory
from app.models.revision import HoldingRevision, PortfolioRevision, SourceObject
from app.models.snapshot import Snapshot
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.revision_service import (
    RevisionConflict, RevisionProjectionMismatch, RevisionService,
)
from app.services.broker_service import BrokerService
from app.connectors.base import SyncResult
from app.services.computation_cache import PortfolioComputationScope
from app.services.portfolio_manager import PortfolioManagerService
from app.services.snapshot_service import SnapshotService
from app.services.upload_v2_service import run_background_enrichment
from app.services.portfolio_service import PortfolioReadService
from app.data_providers.uploaded_provider import UploadedPortfolioProvider
from app.services.history_service import build_and_store_portfolio_history
from app.services import upload_confirm_service
from app.commands.backfill_portfolio_revisions import audit, inventory, main as backfill_main


# External adapters are exercised with mocked transports in this integration profile.
pytestmark = pytest.mark.provider_integration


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
        connection.exec_driver_sql("INSERT INTO portfolios (user_id, name, source, is_active) VALUES (1, 'Demo', 'mock', 0)")
        connection.exec_driver_sql(
            "INSERT INTO holdings (portfolio_id, ticker, name, quantity, average_cost) "
            "VALUES (1, 'OLD', 'Old Holding', 2, 100)"
        )
    command.upgrade(config, "head")
    assert {"source_objects", "portfolio_revisions", "holding_revisions"} <= set(inspect(engine).get_table_names())
    assert "data_classification" in {column["name"] for column in inspect(engine).get_columns("portfolios")}
    with engine.connect() as connection:
        row = connection.exec_driver_sql("SELECT name, active_revision_id FROM portfolios WHERE id=1").one()
        assert row == ("Old", None)
        assert connection.exec_driver_sql(
            "SELECT data_classification FROM portfolios WHERE id=1"
        ).scalar_one() == "unknown"
        assert connection.exec_driver_sql(
            "SELECT data_classification FROM portfolios WHERE id=2"
        ).scalar_one() == "synthetic"
    with pytest.raises(IntegrityError):
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "UPDATE portfolios SET data_classification='real' WHERE id=1"
            )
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


def test_backfill_audit_identifies_ownerless_inconsistent_and_projection_drift():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        ownerless = Portfolio(name="Ownerless", source="uploaded")
        inconsistent = Portfolio(user_id=user_id, name="Inconsistent", source="uploaded")
        empty_inconsistent = Portfolio(user_id=user_id, name="Empty inconsistent", source="uploaded")
        db.add_all([ownerless, inconsistent, empty_inconsistent])
        db.flush()
        ownerless_id, inconsistent_id = ownerless.id, inconsistent.id
        empty_inconsistent_id = empty_inconsistent.id
        for candidate_id in (portfolio_id, ownerless_id, inconsistent_id):
            db.add(Holding(
                portfolio_id=candidate_id, ticker="OLD", name="OLD",
                quantity=1, average_cost=100,
            ))
    with SessionLocal.begin() as db:
        accept(db, user_id, portfolio_id, 1, "OLD")
        accept(db, user_id, inconsistent_id, 2, "OLD")
        accept(db, user_id, empty_inconsistent_id, 3, "OLD")
        db.get(Portfolio, inconsistent_id).active_revision_id = None
        db.get(Portfolio, empty_inconsistent_id).active_revision_id = None
        db.scalar(select(Holding).where(Holding.portfolio_id == portfolio_id)).quantity = 2
    with SessionLocal() as db:
        report = audit(db)
        assert report["eligible_ids"] == []
        assert report["ownerless_ids"] == [ownerless_id]
        assert report["inconsistent_ids"] == [inconsistent_id, empty_inconsistent_id]
        assert report["projection_mismatch_ids"] == [portfolio_id]


def test_backfill_requires_explicit_review_of_ownerless_rows(monkeypatch, capsys):
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        ownerless = Portfolio(name="Ownerless", source="uploaded")
        db.add(ownerless)
        db.flush()
        ownerless_id = ownerless.id
        for candidate_id in (portfolio_id, ownerless_id):
            db.add(Holding(
                portfolio_id=candidate_id, ticker="OLD", name="OLD",
                quantity=1, average_cost=100,
            ))
    monkeypatch.setattr(sys, "argv", ["backfill_portfolio_revisions", "--audit"])
    backfill_main()
    assert json.loads(capsys.readouterr().out.splitlines()[-2]) == {
        "eligible_ids": [portfolio_id], "ownerless_ids": [ownerless_id],
        "inconsistent_ids": [], "projection_mismatch_ids": [],
    }
    monkeypatch.setattr(sys, "argv", [
        "backfill_portfolio_revisions", "--apply", "--expected-count", "1",
    ])
    with pytest.raises(SystemExit):
        backfill_main()
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id is None
        assert db.get(Portfolio, ownerless_id).active_revision_id is None
    monkeypatch.setattr(sys, "argv", [
        "backfill_portfolio_revisions", "--apply", "--expected-count", "1",
        "--ack-ownerless",
    ])
    backfill_main()
    with SessionLocal() as db:
        assert RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id)
        assert db.get(Portfolio, ownerless_id).active_revision_id is None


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
        assert portfolio.data_classification == "user_supplied"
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
        assert db.scalars(select(Snapshot).where(Snapshot.portfolio_id == portfolio_id)).all() == []


def test_pre_refresh_snapshot_failure_aborts_refresh(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv",
            source_content=b"ticker,quantity,average_cost\nOLD,1,100\n",
        )
        portfolio_id = portfolio.id

    original_capture = SnapshotService.capture

    def fail_after_snapshot_flush(self, portfolio_id, label=None, *, commit=True):
        snapshot = original_capture(self, portfolio_id, label, commit=commit)
        if not commit:
            raise RuntimeError("simulated snapshot failure after flush")
        return snapshot

    monkeypatch.setattr(SnapshotService, "capture", fail_after_snapshot_flush)
    with pytest.raises(RuntimeError, match="simulated snapshot failure"):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=user_id).refresh_portfolio(
                portfolio_id, [holding("NEW")], "new.csv",
                source_content=b"ticker,quantity,average_cost\nNEW,1,100\n",
            )

    with SessionLocal() as db:
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "OLD"
        snapshots = db.scalars(select(Snapshot).where(Snapshot.portfolio_id == portfolio_id)).all()
        assert snapshots == []
        assert len(db.scalars(select(PortfolioRevision).where(PortfolioRevision.portfolio_id == portfolio_id)).all()) == 1


def test_authenticated_broker_sync_records_a_revision_and_source_evidence(monkeypatch):
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        db.get(Portfolio, portfolio_id).source = "broker"
        db.add(BrokerConnection(
            user_id=user_id, portfolio_id=portfolio_id,
            broker_name="zerodha", connection_state="connected",
        ))
        db.add(Holding(
            portfolio_id=portfolio_id, ticker="OLD", name="OLD",
            quantity=1, average_cost=100,
        ))
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    broker_holding = holding("NEW").model_copy(update={"current_price": 125.0})
    monkeypatch.setattr(
        "app.services.broker_service.get_connector",
        lambda _name: SimpleNamespace(sync_holdings=lambda _config: SyncResult(holdings=[broker_holding])),
    )

    with SessionLocal() as db:
        response = BrokerService(db, user_id=user_id).sync(portfolio_id)
        assert response.success
    with SessionLocal() as db:
        portfolio = db.get(Portfolio, portfolio_id)
        revision = RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id)
        source = db.get(SourceObject, revision.source_object_id)
        assert portfolio.active_revision_id == revision.id
        assert portfolio.data_classification == "broker_reported"
        visible_holding = db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one()
        assert visible_holding.price_status == "broker_reported"
        assert visible_holding.price_source == "broker_reported"
        assert revision.number == 2
        old_revision = db.scalar(select(PortfolioRevision).where(
            PortfolioRevision.portfolio_id == portfolio_id,
            PortfolioRevision.number == 1,
        ))
        assert RevisionService(db, user_id=user_id).holdings(
            portfolio_id=portfolio_id, revision_id=old_revision.id,
        )[0].payload["ticker"] == "OLD"
        assert source.media_type == "application/vnd.pinsight.broker-holdings+json"
        expected = json.dumps({
            "broker": "zerodha", "portfolio_id": portfolio_id,
            "holdings": [broker_holding.model_dump(mode="json")],
        }, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        assert source.sha256_digest == sha256(expected).hexdigest()
        assert RevisionService(db, user_id=user_id).holdings(
            portfolio_id=portfolio_id, revision_id=revision.id,
        )[0].payload["ticker"] == "NEW"
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "NEW"
        connection = db.scalar(select(BrokerConnection).where(
            BrokerConnection.portfolio_id == portfolio_id,
        ))
        assert connection.connection_state == "connected"
        assert connection.last_sync_at is not None


def test_failed_authenticated_broker_sync_rolls_back_holdings_and_revision(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        portfolio = manager.save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id, old_revision_id = portfolio.id, portfolio.active_revision_id
        portfolio.source = "broker"
        db.add(BrokerConnection(
            user_id=user_id, portfolio_id=portfolio_id,
            broker_name="zerodha", connection_state="connected",
        ))
        db.commit()
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)
    monkeypatch.setattr(
        "app.services.broker_service.get_connector",
        lambda _name: SimpleNamespace(sync_holdings=lambda _config: SyncResult(holdings=[holding("NEW")])),
    )
    original_accept = RevisionService.accept

    def fail_after_staging(self, **kwargs):
        original_accept(self, **kwargs)
        raise RuntimeError("simulated broker revision failure")

    monkeypatch.setattr(RevisionService, "accept", fail_after_staging)
    with SessionLocal() as db:
        with pytest.raises(RuntimeError, match="simulated broker revision failure"):
            BrokerService(db, user_id=user_id).sync(portfolio_id)
    with SessionLocal() as db:
        assert db.get(Portfolio, portfolio_id).active_revision_id == old_revision_id
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "OLD"
        assert db.scalars(select(PortfolioRevision)).one().id == old_revision_id
        assert len(db.scalars(select(SourceObject)).all()) == 1
        assert db.scalar(select(BrokerConnection).where(
            BrokerConnection.portfolio_id == portfolio_id,
        )).connection_state == "error"


def test_slow_broker_sync_cannot_replace_newer_refresh(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        portfolio = manager.save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id = portfolio.id
        portfolio.source = "broker"
        db.add(BrokerConnection(
            user_id=user_id, portfolio_id=portfolio_id,
            broker_name="zerodha", connection_state="connected",
        ))
        db.commit()
    monkeypatch.setattr(settings, "AUTH_ENABLED", True)

    def slow_sync(_config):
        with SessionLocal() as other_db:
            PortfolioManagerService(other_db, user_id=user_id).refresh_portfolio(
                portfolio_id, [holding("NEW")], "new.csv",
                source_content=b"new-source",
            )
        return SyncResult(holdings=[holding("STALE")])

    monkeypatch.setattr(
        "app.services.broker_service.get_connector",
        lambda _name: SimpleNamespace(sync_holdings=slow_sync),
    )
    with SessionLocal() as db:
        with pytest.raises(RevisionConflict, match="changed during refresh"):
            BrokerService(db, user_id=user_id).sync(portfolio_id)
    with SessionLocal() as db:
        revision = RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id)
        assert revision.number == 2
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "NEW"
        assert RevisionService(db, user_id=user_id).holdings(
            portfolio_id=portfolio_id, revision_id=revision.id,
        )[0].payload["ticker"] == "NEW"


@pytest.mark.asyncio
async def test_main_reads_verify_active_revision_and_owner():
    user_id, other_user_id, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id = portfolio.id
    with SessionLocal() as db:
        assert PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)[0].ticker == "OLD"
        assert (await UploadedPortfolioProvider(
            db=db, user_id=user_id, portfolio_id=portfolio_id,
        ).get_holdings())[0].ticker == "OLD"
        assert PortfolioReadService(db, user_id=other_user_id).get_portfolio_holdings(portfolio_id) == []
        assert await UploadedPortfolioProvider(
            db=db, user_id=other_user_id, portfolio_id=portfolio_id,
        ).get_holdings() == []

    with SessionLocal.begin() as db:
        db.scalar(select(Holding).where(Holding.portfolio_id == portfolio_id)).quantity = 99
    with SessionLocal() as db:
        with pytest.raises(RevisionProjectionMismatch):
            PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)
        with pytest.raises(RevisionProjectionMismatch):
            await UploadedPortfolioProvider(
                db=db, user_id=user_id, portfolio_id=portfolio_id,
            ).get_holdings()


@pytest.mark.parametrize("field,value", [
    ("currency", "USD"),
    ("currency", None),
    ("asset_class", "Fund"),
    ("asset_class", None),
    ("purchase_date", "2024-01-01"),
    ("notes", "changed after acceptance"),
])
def test_immutable_position_metadata_drift_is_rejected(field, value):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id = portfolio.id
    with SessionLocal.begin() as db:
        setattr(db.scalar(select(Holding).where(Holding.portfolio_id == portfolio_id)), field, value)
    with SessionLocal() as db:
        with pytest.raises(RevisionProjectionMismatch):
            PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)


def test_enrichment_fields_remain_mutable_under_revision_guard():
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id = portfolio.id
    with SessionLocal.begin() as db:
        visible = db.scalar(select(Holding).where(Holding.portfolio_id == portfolio_id))
        visible.current_price = 120
        visible.name = "Enriched name"
        visible.sector = "Technology"
        visible.industry = "Software"
    with SessionLocal() as db:
        assert PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)[0].name == "Enriched name"


def test_null_source_classification_matches_persisted_defaults():
    user_id, _, _, _ = setup_portfolios()
    source_holding = holding("OLD").model_copy(update={"currency": None, "asset_class": None})
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [source_holding], "old.csv", source_content=b"old-source",
        )
        portfolio_id = portfolio.id
    with SessionLocal() as db:
        visible = PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)
        assert visible[0].currency == "INR"
        assert visible[0].asset_class == "Equity"


def test_legacy_backfilled_null_classification_remains_readable():
    user_id, _, portfolio_id, _ = setup_portfolios()
    with SessionLocal.begin() as db:
        visible = Holding(
            portfolio_id=portfolio_id, ticker="OLD", name="OLD", quantity=1,
            average_cost=100,
        )
        db.add(visible)
        db.flush()
        visible.currency = None
        visible.asset_class = None
    with SessionLocal.begin() as db:
        RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
    with SessionLocal() as db:
        rows = PortfolioReadService(db, user_id=user_id).get_portfolio_holdings(portfolio_id)
        assert len(rows) == 1
        assert rows[0].currency is None
        assert rows[0].asset_class is None


def test_superseded_history_cannot_replace_newer_history(monkeypatch):
    import pandas as pd
    import yfinance as yf

    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        portfolio = manager.save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id, old_revision_id = portfolio.id, portfolio.active_revision_id
    with SessionLocal.begin() as db:
        db.add(PortfolioHistory(portfolio_id=portfolio_id, date="2025-01-01", total_value=1234))

    def download_after_refresh(*_args, **_kwargs):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=user_id).refresh_portfolio(
                portfolio_id, [holding("NEW")], "new.csv", source_content=b"new-source",
            )
        return pd.DataFrame({"Close": [10]})

    monkeypatch.setattr(yf, "download", download_after_refresh)
    monkeypatch.setattr(
        "app.services.history_service._extract_closes",
        lambda *_args: {"OLD": pd.Series([10], index=pd.to_datetime(["2025-01-01"]))},
    )
    result = build_and_store_portfolio_history(
        portfolio_id, [holding("OLD")], SessionLocal,
        expected_user_id=user_id, expected_revision_id=old_revision_id,
    )
    assert result["error"] == "superseded"
    with SessionLocal() as db:
        assert db.scalars(select(PortfolioHistory).where(
            PortfolioHistory.portfolio_id == portfolio_id,
        )).all() == []  # Refresh invalidates the prior revision's history.


def test_legacy_upload_enrichment_and_price_patches_skip_superseded_revision(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        portfolio = manager.save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id, old_revision_id = portfolio.id, portfolio.active_revision_id
        manager.refresh_portfolio(
            portfolio_id, [holding("NEW")], "new.csv", source_content=b"new-source",
        )

    def fail(*_args, **_kwargs):
        pytest.fail("Superseded work tried to persist")

    monkeypatch.setattr(PortfolioManagerService, "patch_holdings_enrichment", fail)
    monkeypatch.setattr("app.services.price_enrichment_service.persist_price_outcomes", fail)
    upload_confirm_service._patch_legacy_enrichment(
        portfolio_id, [object()], expected_user_id=user_id,
        expected_revision_id=old_revision_id,
    )
    upload_confirm_service._persist_legacy_price_outcomes(
        portfolio_id, ["OLD"], {"OLD": 999},
        expected_user_id=user_id, expected_revision_id=old_revision_id,
    )
    with SessionLocal() as db:
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "NEW"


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
        with pytest.raises(ValueError, match="source evidence"):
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


@pytest.mark.asyncio
async def test_superseded_background_task_skips_before_enrichment(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=user_id)
        portfolio = manager.save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id, old_revision_id = portfolio.id, portfolio.active_revision_id
        manager.refresh_portfolio(
            portfolio_id, [holding("NEW")], "new.csv", source_content=b"new-source",
        )

    called = []
    monkeypatch.setattr(
        "app.ingestion.sector_enrichment.enrich_holdings",
        lambda *_args: called.append("enrich"),
    )
    await run_background_enrichment(
        portfolio_id, [holding("OLD")], SessionLocal,
        expected_user_id=user_id, expected_revision_id=old_revision_id,
    )
    assert called == []
    with SessionLocal() as db:
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "NEW"


@pytest.mark.asyncio
async def test_background_task_stops_when_refresh_happens_during_enrichment(monkeypatch):
    user_id, _, _, _ = setup_portfolios()
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            [holding("OLD")], "old.csv", source_content=b"old-source",
        )
        portfolio_id, old_revision_id = portfolio.id, portfolio.active_revision_id

    def refresh_during_enrichment(rows):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=user_id).refresh_portfolio(
                portfolio_id, [holding("NEW")], "new.csv", source_content=b"new-source",
            )
        return rows, [SimpleNamespace(ticker="OLD")], 1, None

    patched = []
    monkeypatch.setattr(
        "app.ingestion.sector_enrichment.enrich_holdings", refresh_during_enrichment,
    )
    monkeypatch.setattr(
        PortfolioManagerService, "patch_holdings_enrichment",
        lambda *_args, **_kwargs: patched.append("stale-write"),
    )
    await run_background_enrichment(
        portfolio_id, [holding("OLD")], SessionLocal,
        expected_user_id=user_id, expected_revision_id=old_revision_id,
    )
    assert patched == []
    with SessionLocal() as db:
        assert db.scalars(select(Holding).where(Holding.portfolio_id == portfolio_id)).one().ticker == "NEW"
        assert RevisionService(db, user_id=user_id).get_active(portfolio_id=portfolio_id).number == 2
