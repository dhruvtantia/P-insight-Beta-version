"""W3 revision acceptance, supersession fencing, and read projection checks."""

from hashlib import sha256
from collections import Counter
import json
import re
from uuid import uuid4

from fastapi.encoders import jsonable_encoder
from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session

from app.models.portfolio import Holding, Portfolio
from app.models.revision import HoldingRevision, PortfolioRevision, SourceObject
from app.schemas.portfolio import HoldingBase
from app.services.source_storage import DatabaseSourceStorage

_DIGEST = re.compile(r"[0-9a-f]{64}\Z")
_LEGACY_BACKFILL_MEDIA_TYPE = "application/vnd.pinsight.legacy-holdings+json"


def lock_current_import(
    db: Session, *, portfolio_id: int, user_id: int | None,
    revision_id: int | None,
) -> bool:
    """Hold the portfolio row lock through the caller's write and commit."""
    portfolio = db.scalar(select(Portfolio).where(
        Portfolio.id == portfolio_id,
    ).with_for_update())
    return bool(
        portfolio is not None
        and portfolio.user_id == user_id
        and portfolio.active_revision_id == revision_id
    )


class RevisionProjectionMismatch(RuntimeError):
    """The visible holding rows no longer match the accepted active revision."""


def verify_active_projection(
    db: Session, portfolio: Portfolio, holdings: list[Holding],
) -> None:
    """Check immutable position fields; enrichment fields can change later."""
    if portfolio.active_revision_id is None:
        return
    revision = db.scalar(select(PortfolioRevision).where(
        PortfolioRevision.id == portfolio.active_revision_id,
        PortfolioRevision.portfolio_id == portfolio.id,
        PortfolioRevision.user_id == portfolio.user_id,
    ))
    if revision is None:
        raise RevisionProjectionMismatch("Active revision is missing")
    source_media_type = db.scalar(select(SourceObject.media_type).where(
        SourceObject.id == revision.source_object_id,
        SourceObject.user_id == portfolio.user_id,
    ))
    if source_media_type is None:
        raise RevisionProjectionMismatch("Active revision source is missing")
    legacy_backfill = source_media_type == _LEGACY_BACKFILL_MEDIA_TYPE

    def accepted_value(payload: dict, field: str, default: str) -> str | None:
        value = payload.get(field)
        return value if legacy_backfill else value or default

    accepted = list(db.scalars(select(HoldingRevision).where(
        HoldingRevision.revision_id == revision.id,
    )))
    accepted_positions = Counter(
        (
            row.payload.get("ticker"), row.payload.get("quantity"), row.payload.get("average_cost"),
            accepted_value(row.payload, "asset_class", "Equity"),
            accepted_value(row.payload, "currency", "INR"),
            row.payload.get("purchase_date"), row.payload.get("notes"),
        )
        for row in accepted
    )
    visible_positions = Counter(
        (
            row.ticker, row.quantity, row.average_cost,
            row.asset_class, row.currency,
            row.purchase_date, row.notes,
        )
        for row in holdings
    )
    if accepted_positions != visible_positions:
        raise RevisionProjectionMismatch("Visible holdings differ from active revision")


class RevisionConflict(ValueError):
    pass


class RevisionService:
    def __init__(self, db: Session, *, user_id: int):
        if not isinstance(user_id, int) or user_id <= 0:
            raise ValueError("Authenticated owner is required")
        self.db = db
        self.user_id = user_id

    def get(self, *, portfolio_id: int, revision_id: int) -> PortfolioRevision | None:
        return self.db.scalar(select(PortfolioRevision).where(
            PortfolioRevision.id == revision_id,
            PortfolioRevision.portfolio_id == portfolio_id,
            PortfolioRevision.user_id == self.user_id,
        ))

    def get_active(self, *, portfolio_id: int) -> PortfolioRevision | None:
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == self.user_id,
        ))
        if portfolio is None or portfolio.active_revision_id is None:
            return None
        return self.get(portfolio_id=portfolio_id, revision_id=portfolio.active_revision_id)

    def source_content(self, *, portfolio_id: int, revision_id: int) -> bytes | None:
        revision = self.get(portfolio_id=portfolio_id, revision_id=revision_id)
        if revision is None:
            return None
        source = self.db.scalar(select(SourceObject).where(
            SourceObject.id == revision.source_object_id,
            SourceObject.user_id == self.user_id,
        ))
        if source is None or source.storage_key is None:
            return None  # Legacy metadata has no original bytes; never fabricate them.
        content = DatabaseSourceStorage(self.db, user_id=self.user_id).read(source.storage_key)
        if (content is None or len(content) != source.byte_size
                or sha256(content).hexdigest() != source.sha256_digest):
            raise RevisionConflict("Stored source failed integrity verification")
        return content

    def replay_upload(
        self, *, idempotency_key: str, content: bytes, holdings: list[HoldingBase],
    ) -> Portfolio | None:
        revision = self.db.scalar(select(PortfolioRevision).where(
            PortfolioRevision.user_id == self.user_id,
            PortfolioRevision.idempotency_key == idempotency_key,
        ))
        if revision is None:
            return None
        source = self.db.get(SourceObject, revision.source_object_id)
        accepted = list(self.db.scalars(select(HoldingRevision).where(
            HoldingRevision.revision_id == revision.id,
        ).order_by(HoldingRevision.ordinal)))
        if (
            source is None
            or source.sha256_digest != sha256(content).hexdigest()
            or [row.payload for row in accepted] != [holding.model_dump(mode="json") for holding in holdings]
        ):
            raise RevisionConflict("Import command key was used for different holdings or source")
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == revision.portfolio_id,
            Portfolio.user_id == self.user_id,
        ))
        if portfolio is None or portfolio.active_revision_id != revision.id or not portfolio.is_active:
            raise RevisionConflict("Import command was superseded")
        return portfolio

    def holdings(self, *, portfolio_id: int, revision_id: int) -> list[HoldingRevision]:
        if self.get(portfolio_id=portfolio_id, revision_id=revision_id) is None:
            return []
        return list(self.db.scalars(select(HoldingRevision).where(
            HoldingRevision.revision_id == revision_id,
        ).order_by(HoldingRevision.ordinal)))

    def remove_for_portfolio(self, *, portfolio_id: int) -> None:
        """Remove a deleted portfolio's revisions without deleting shared sources."""
        if not self.db.in_transaction():
            raise ValueError("Revision removal requires a caller-owned transaction")
        from app.services.import_lock import lock_import_owner
        lock_import_owner(self.db, user_id=self.user_id)
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == self.user_id,
        ).with_for_update())
        if portfolio is None:
            raise ValueError("Portfolio not found")
        from app.models.market_observation import MarketObservation
        self.db.execute(delete(MarketObservation).where(MarketObservation.portfolio_id == portfolio_id))
        from app.services.durable_jobs import remove_portfolio_jobs
        remove_portfolio_jobs(self.db, portfolio_id)
        rows = list(self.db.execute(select(
            PortfolioRevision.id, PortfolioRevision.source_object_id,
        ).where(
            PortfolioRevision.portfolio_id == portfolio_id,
            PortfolioRevision.user_id == self.user_id,
        )))
        if not rows:
            return
        revision_ids = [row.id for row in rows]
        source_ids = {row.source_object_id for row in rows}
        portfolio.active_revision_id = None
        self.db.flush()
        self.db.execute(delete(HoldingRevision).where(HoldingRevision.revision_id.in_(revision_ids)))
        self.db.execute(delete(PortfolioRevision).where(PortfolioRevision.id.in_(revision_ids)))
        still_referenced = exists(select(PortfolioRevision.id).where(
            PortfolioRevision.source_object_id == SourceObject.id,
        ))
        removable = select(SourceObject).where(
            SourceObject.id.in_(source_ids), SourceObject.user_id == self.user_id,
            ~still_referenced,
        )
        keys = [source.storage_key for source in self.db.scalars(removable) if source.storage_key]
        self.db.execute(delete(SourceObject).where(SourceObject.id.in_(
            select(SourceObject.id).where(
                SourceObject.id.in_(source_ids), SourceObject.user_id == self.user_id,
                ~still_referenced,
            )
        )))
        storage = DatabaseSourceStorage(self.db, user_id=self.user_id)
        for key in keys:
            storage.delete(key)

    def backfill(self, *, portfolio_id: int) -> PortfolioRevision | None:
        """Capture an owned legacy portfolio once; never invent original file bytes."""
        if not self.db.in_transaction():
            raise ValueError("Revision backfill requires a caller-owned transaction")
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == self.user_id,
        ).with_for_update())
        if portfolio is None:
            raise ValueError("Portfolio not found")
        if portfolio.active_revision_id is not None:
            return self.get(portfolio_id=portfolio_id, revision_id=portfolio.active_revision_id)
        if self.db.scalar(select(PortfolioRevision.id).where(
            PortfolioRevision.portfolio_id == portfolio_id,
        )) is not None:
            raise RevisionConflict("Portfolio has revisions but no active pointer")

        holdings = list(self.db.scalars(select(Holding).where(
            Holding.portfolio_id == portfolio_id,
        ).order_by(Holding.id)))
        if not holdings:
            return None
        payloads = [jsonable_encoder({
            column.name: getattr(holding, column.name)
            for column in Holding.__table__.columns
            if column.name not in {"id", "portfolio_id"}
        }) for holding in holdings]
        encoded = json.dumps(payloads, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
        digest = sha256(encoded).hexdigest()
        source = self.db.scalar(select(SourceObject).where(
            SourceObject.user_id == self.user_id, SourceObject.sha256_digest == digest,
        ))
        if source is None:
            source = SourceObject(
                user_id=self.user_id, sha256_digest=digest,
                filename="legacy-db-snapshot.json",
                media_type=_LEGACY_BACKFILL_MEDIA_TYPE,
                byte_size=len(encoded),
            )
            self.db.add(source)
            self.db.flush()
        revision = PortfolioRevision(
            portfolio_id=portfolio_id, user_id=self.user_id, number=1,
            source_object_id=source.id, idempotency_key=f"legacy-backfill:{portfolio_id}",
        )
        self.db.add(revision)
        self.db.flush()
        self.db.add_all([
            HoldingRevision(revision_id=revision.id, ordinal=ordinal, payload=payload)
            for ordinal, payload in enumerate(payloads)
        ])
        portfolio.active_revision_id = revision.id
        return revision

    def accept_upload(
        self, *, portfolio_id: int, filename: str, content: bytes,
        holdings: list[HoldingBase], media_type: str | None = None,
        idempotency_key: str | None = None,
    ) -> PortfolioRevision:
        lower = filename.lower()
        if media_type is None:
            if lower.endswith(".csv"):
                media_type = "text/csv"
            elif lower.endswith(".xlsx"):
                media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            else:
                media_type = "application/octet-stream"
        return self.accept(
            portfolio_id=portfolio_id, source_digest=sha256(content).hexdigest(),
            filename=filename, media_type=media_type, byte_size=len(content),
            idempotency_key=idempotency_key or f"upload:{uuid4().hex}", holdings=holdings,
            source_content=content,
        )

    def accept(
        self, *, portfolio_id: int, source_digest: str, filename: str,
        media_type: str, byte_size: int, idempotency_key: str,
        holdings: list[HoldingBase],
        source_content: bytes | None = None,
    ) -> PortfolioRevision:
        if not _DIGEST.fullmatch(source_digest):
            raise ValueError("Source digest must be lowercase SHA-256")
        if not idempotency_key or len(idempotency_key) > 128 or idempotency_key.strip() != idempotency_key:
            raise ValueError("Invalid idempotency key")
        if not filename or len(filename) > 255 or not media_type or len(media_type) > 100:
            raise ValueError("Invalid source metadata")
        if byte_size < 0 or not holdings:
            raise ValueError("Accepted revision requires a nonempty source")
        if source_content is not None and (
            len(source_content) != byte_size or sha256(source_content).hexdigest() != source_digest
        ):
            raise ValueError("Source bytes do not match metadata")

        if not self.db.in_transaction():
            raise ValueError("Revision acceptance requires a caller-owned transaction")
        from app.services.import_lock import lock_import_owner
        lock_import_owner(self.db, user_id=self.user_id)
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == portfolio_id, Portfolio.user_id == self.user_id,
        ).with_for_update())
        if portfolio is None:
            raise ValueError("Portfolio not found")

        previous = self.db.scalar(select(PortfolioRevision).where(
            PortfolioRevision.user_id == self.user_id,
            PortfolioRevision.idempotency_key == idempotency_key,
        ))
        if previous is not None:
            source = self.db.get(SourceObject, previous.source_object_id)
            rows = self.holdings(portfolio_id=previous.portfolio_id, revision_id=previous.id)
            if (previous.portfolio_id != portfolio_id or source is None
                    or source.sha256_digest != source_digest
                    or [row.payload for row in rows] != [holding.model_dump(mode='json') for holding in holdings]
                    or portfolio.active_revision_id != previous.id):
                raise RevisionConflict("Idempotency key already used for another source")
            return previous

        source = self.db.scalar(select(SourceObject).where(
            SourceObject.user_id == self.user_id,
            SourceObject.sha256_digest == source_digest,
        ))
        if source is None:
            source = SourceObject(
                user_id=self.user_id, sha256_digest=source_digest,
                filename=filename, media_type=media_type, byte_size=byte_size,
            )
            self.db.add(source)
            self.db.flush()

        if source_content is not None and source.storage_key is None:
            source.storage_key = DatabaseSourceStorage(
                self.db, user_id=self.user_id,
            ).put(source_content)

        number = 1 + (self.db.scalar(select(func.max(PortfolioRevision.number)).where(
            PortfolioRevision.portfolio_id == portfolio_id,
        )) or 0)
        revision = PortfolioRevision(
            portfolio_id=portfolio_id, user_id=self.user_id, number=number,
            source_object_id=source.id, idempotency_key=idempotency_key,
        )
        self.db.add(revision)
        self.db.flush()
        self.db.add_all([
            HoldingRevision(revision_id=revision.id, ordinal=index,
                            payload=holding.model_dump(mode="json"))
            for index, holding in enumerate(holdings)
        ])
        portfolio.active_revision_id = revision.id
        # The accepted revision and its work receipt are one atomic decision.
        # Refresh also invalidates the previous revision's history projection.
        from app.core.config import settings
        from app.models.history import PortfolioHistory
        from app.services.durable_jobs import JobQueue
        self.db.flush()
        self.db.execute(delete(PortfolioHistory).where(PortfolioHistory.portfolio_id == portfolio_id))
        from app.market_data.storage import record_accepted_prices
        record_accepted_prices(self.db, portfolio, holdings, revision.accepted_at)
        queue = JobQueue(self.db)
        queue.supersede(portfolio_id, revision.id)
        if settings.UPLOAD_SCHEDULE_ENRICHMENT:
            queue.enqueue(portfolio_id=portfolio_id, revision_id=revision.id, user_id=self.user_id)
        return revision
