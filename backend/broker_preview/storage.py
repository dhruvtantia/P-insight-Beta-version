"""W3 revisions in a dedicated, single-operator synthetic SQLite file."""
import json
from datetime import UTC, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import Session

from app.db.database import Base
from app.models.portfolio import Holding, Portfolio
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.revision_service import RevisionService, verify_active_projection

from . import samples
from .holdings import reconcile

OWNER = "local-sample-operator"
ACCOUNT = "zerodha-sample:" + samples.SAMPLE.owner


class Conflict(Exception):
    """A previously reviewed version can no longer be published."""


def content(case):
    # Only known fictional fixtures can reach disk. No browser or broker payloads.
    if case not in ("balanced", "changed"):
        raise Conflict
    rows = sorted(samples.holdings(case), key=lambda row: row["isin"])
    return json.dumps(rows, sort_keys=True, separators=(",", ":")).encode()


def changes(previous, report):
    def index(rows):
        return {r["isin"]: r for r in rows}

    old = index(previous["report"]["rows"] if previous else [])
    new = index(report["rows"])
    result = []
    for key in sorted(old.keys() | new.keys()):
        before, after = old.get(key), new.get(key)
        if not before:
            result.append(f"Add {after['symbol']} · {after['quantity']} units")
        elif not after:
            result.append(f"Remove {before['symbol']} · {before['quantity']} units")
        elif before != after:
            result.append(
                f"Update {after['symbol']} · {before['quantity']} → {after['quantity']} units, "
                f"price ₹{before['price']} → ₹{after['price']}"
            )
    return result


class MockPortfolio:
    def __init__(self, path: Path):
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.engine = create_engine(
            URL.create("sqlite", database=str(path)), connect_args={"timeout": 2}
        )

        @event.listens_for(self.engine, "connect")
        def configure(db, _):
            db.execute("PRAGMA foreign_keys=ON")

        Base.metadata.create_all(self.engine)

    def _portfolio(self, db):
        user = db.scalar(select(User).where(User.supabase_user_id == OWNER))
        if user is None:
            return None
        if user.is_disabled:
            raise Conflict
        return db.scalars(
            select(Portfolio).where(
                Portfolio.user_id == user.id,
                Portfolio.source == "broker",
                Portfolio.source_metadata == ACCOUNT,
                Portfolio.data_classification == "synthetic",
            )
        ).one_or_none()

    def _read(self, db):
        portfolio = self._portfolio(db)
        if portfolio is None:
            return None
        service = RevisionService(db, user_id=portfolio.user_id)
        revision = service.get_active(portfolio_id=portfolio.id)
        if revision is None:
            raise Conflict
        verify_active_projection(db, portfolio, portfolio.holdings)
        raw = service.source_content(portfolio_id=portfolio.id, revision_id=revision.id)
        report = reconcile(json.loads(raw))
        # Unlike live portfolios, samples have no enrichment or independent price feed.
        positions = sorted(
            (h.ticker, h.quantity, h.average_cost, h.current_price) for h in portfolio.holdings
        )
        if (
            report["flagged"]
            or not report["count"]
            or positions
            != sorted(
                (row["symbol"], row["quantity"], float(row["cost"]), float(row["price"]))
                for row in report["rows"]
            )
        ):
            raise Conflict

        def stamp(dt):
            return (
                dt.replace(tzinfo=UTC)
                .astimezone(ZoneInfo("Asia/Kolkata"))
                .strftime("%d %b %Y · %H:%M:%S IST")
            )

        return dict(
            version=revision.number,
            report=report,
            saved=stamp(revision.accepted_at),
            synced=stamp(portfolio.last_synced_at),
        )

    def read(self):
        with Session(self.engine) as db:
            db.execute(text("BEGIN"))
            return self._read(db)

    def save(self, case, report, expected):
        raw = content(case)
        verified = reconcile(json.loads(raw))
        if (
            verified["flagged"]
            or not verified["count"]
            or any(report.get(k) != v for k, v in verified.items())
        ):
            raise Conflict
        with Session(self.engine) as db, db.begin():
            # SQLite ignores FOR UPDATE. Serialize the read/check/write including first creation.
            db.execute(text("BEGIN IMMEDIATE"))
            current = self._read(db)
            if (current["version"] if current else 0) != expected:
                raise Conflict
            user = db.scalar(select(User).where(User.supabase_user_id == OWNER))
            if not user:
                user = User(supabase_user_id=OWNER)
                db.add(user)
                db.flush()
            portfolio = self._portfolio(db)
            if current and current["report"] == verified:
                portfolio.last_synced_at = datetime.now(UTC)
                db.flush()
                return self._read(db)
            if not portfolio:
                portfolio = Portfolio(
                    user_id=user.id,
                    name="Zerodha sample",
                    source="broker",
                    source_metadata=ACCOUNT,
                    data_classification="synthetic",
                    is_active=True,
                )
                db.add(portfolio)
                db.flush()
            lines = [
                HoldingBase(
                    ticker=row["symbol"],
                    name=row["symbol"],
                    quantity=row["quantity"],
                    average_cost=row["cost"],
                    current_price=row["price"],
                    data_source="mock",
                    price_source="synthetic",
                    price_status="unknown",
                )
                for row in verified["rows"]
            ]
            RevisionService(db, user_id=user.id).accept_upload(
                portfolio_id=portfolio.id,
                filename="zerodha-sample.json",
                media_type="application/json",
                content=raw,
                holdings=lines,
                idempotency_key="sample:" + report["id"],
            )
            portfolio.holdings = [
                Holding(**line.model_dump(exclude={"data_source"})) for line in lines
            ]
            portfolio.last_synced_at = datetime.now(UTC)
            db.flush()
            return self._read(db)
