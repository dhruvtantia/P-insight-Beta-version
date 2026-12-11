"""
Portfolio Manager Service
--------------------------
Business logic for portfolio CRUD: create, list, activate, rename, delete.
Also handles the upload→persist pipeline (called by the upload endpoint).

Keeps persistence logic separate from analytics (PortfolioService handles analytics).
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy.orm import Session
from sqlalchemy import select

from app.core.config import settings
from app.ingestion.metadata import upload_label, upload_portfolio_name, validate_source_filename, portfolio_display_name
from app.core.public_errors import FailureReason, public_reason
from app.services.computation_cache import invalidate_private_computations
from app.services.import_lock import lock_import_owner
from app.models.portfolio import Portfolio, Holding
from app.repositories.portfolio_repository import PortfolioRepository
from app.schemas.portfolio import HoldingBase
from app.schemas.portfolio_mgmt import (
    PortfolioMeta,
    PortfolioListResponse,
    ActivateResponse,
    DeleteResponse,
)

logger = logging.getLogger(__name__)


class PortfolioManagerService:

    def __init__(self, db: Session, user_id: Optional[int] = None):
        self.db   = db
        # Tenancy scope. None → legacy global behavior (AUTH_ENABLED off).
        self.user_id = user_id
        self.repo = PortfolioRepository(db, user_id=user_id)

    def _scope(self, query):
        """Restrict a Portfolio query to the current tenant when scoped."""
        if self.user_id is not None:
            return query.filter(Portfolio.user_id == self.user_id)
        return query

    # ─── Listing ──────────────────────────────────────────────────────────────

    def list_portfolios(self) -> PortfolioListResponse:
        all_p = (
            self._scope(self.db.query(Portfolio))
            .order_by(Portfolio.updated_at.desc())
            .all()
        )
        active_id = next((p.id for p in all_p if p.is_active), None)
        return PortfolioListResponse(
            portfolios=[self._to_meta(p) for p in all_p],
            active_id=active_id,
        )

    def get_active(self) -> Optional[Portfolio]:
        return (
            self._scope(self.db.query(Portfolio))
            .filter(Portfolio.is_active.is_(True))
            .first()
        )

    def get_by_id(self, portfolio_id: int) -> Optional[Portfolio]:
        return (
            self._scope(self.db.query(Portfolio))
            .filter(Portfolio.id == portfolio_id)
            .first()
        )

    # ─── Activation ───────────────────────────────────────────────────────────

    def activate(self, portfolio_id: int) -> ActivateResponse:
        """Set portfolio_id as active. All others are deactivated."""
        lock_import_owner(self.db, user_id=self.user_id)
        target = self.get_by_id(portfolio_id)
        if target is None:
            raise ValueError(f"Portfolio {portfolio_id} not found")

        prev_active = self.get_active()
        # Only deactivate THIS tenant's portfolios — never touch other users'.
        self._scope(self.db.query(Portfolio)).update({Portfolio.is_active: False})
        target.is_active = True
        target.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        invalidate_private_computations()

        return ActivateResponse(
            success=True,
            activated_id=target.id,
            activated_name=target.name,
            previously_active=prev_active.id if prev_active else None,
        )

    # ─── Rename ───────────────────────────────────────────────────────────────

    def rename(self, portfolio_id: int, name: str) -> Optional[PortfolioMeta]:
        name = portfolio_display_name(name)
        p = self.get_by_id(portfolio_id)
        if p is None:
            return None
        p.name = name
        p.updated_at = datetime.now(timezone.utc)
        self.db.commit()
        invalidate_private_computations()
        self.db.refresh(p)
        return self._to_meta(p)

    # ─── Delete ───────────────────────────────────────────────────────────────

    def delete(self, portfolio_id: int) -> DeleteResponse:
        lock_import_owner(self.db, user_id=self.user_id)
        p = self.get_by_id(portfolio_id)
        if p is None:
            return DeleteResponse(
                success=False, deleted_id=portfolio_id, message="Portfolio not found"
            )
        if self.user_id is None and p.user_id is not None:
            lock_import_owner(self.db, user_id=p.user_id)
        p = self.db.scalar(self._scope(select(Portfolio)).where(Portfolio.id == portfolio_id)
                           .with_for_update().execution_options(populate_existing=True))
        if p is None:
            return DeleteResponse(success=False, deleted_id=portfolio_id, message="Portfolio not found")
        was_active = p.is_active
        from app.models.import_command import ImportCommand
        self.db.query(ImportCommand).filter(
            ImportCommand.portfolio_id == p.id,
            ImportCommand.user_id == self.user_id,
        ).update({ImportCommand.portfolio_id: None, ImportCommand.revision_id: None, ImportCommand.result: {}})
        if p.user_id is not None:
            from app.services.revision_service import RevisionService

            RevisionService(self.db, user_id=p.user_id).remove_for_portfolio(portfolio_id=p.id)
        self.db.delete(p)
        if was_active:
            latest = (
                self._scope(self.db.query(Portfolio))
                .filter(Portfolio.id != portfolio_id)
                .order_by(Portfolio.updated_at.desc(), Portfolio.id.desc())
                .first()
            )
            if latest:
                latest.is_active = True
        # Source removal, deletion and replacement selection are one decision.
        # Retain the owner lock until all effects commit or all roll back.
        self.db.commit()

        invalidate_private_computations()
        return DeleteResponse(
            success=True,
            deleted_id=portfolio_id,
            message=f"Portfolio '{p.name}' deleted.",
        )

    # ─── Upload persist pipeline ──────────────────────────────────────────────

    def save_uploaded_portfolio(
        self,
        holdings: list[HoldingBase],
        filename: str,
        name: Optional[str] = None,
        *,
        source_content: bytes | None = None,
        idempotency_key: str | None = None,
        commit: bool = True,
    ) -> Portfolio:
        """
        Persist a confirmed upload as a Portfolio + holdings in the DB.
        Sets is_active=True and deactivates only this owner's other portfolios.
        Unscoped compatibility behavior is allowed only when authentication is disabled.
        Returns the created Portfolio ORM object.
        """
        if settings.AUTH_ENABLED and self.user_id is None:
            raise ValueError("Authenticated owner context is required for uploads")
        if settings.AUTH_ENABLED and not source_content:
            raise ValueError("Authenticated upload requires original source bytes")

        now = datetime.now(timezone.utc)
        portfolio_name = upload_portfolio_name(filename, name)

        # Direct service callers must use the same owner -> portfolio order as
        # canonical imports, workers and coherent reads.
        lock_import_owner(self.db, user_id=self.user_id)
        # Deactivate only this tenant's other portfolios.
        self._scope(self.db.query(Portfolio)).update({Portfolio.is_active: False})

        meta = json.dumps({
            "filename":    filename,
            "row_count":   len(holdings),
            "import_time": now.isoformat(),
        })

        p = Portfolio(
            user_id=self.user_id,
            name=portfolio_name,
            source="uploaded",
            data_classification="user_supplied",
            is_active=True,
            upload_filename=filename,
            description=f"Uploaded from {filename}",
            last_synced_at=now,
            source_metadata=meta,
        )
        self.db.add(p)
        self.db.flush()

        db_holdings = [
            Holding(
                portfolio_id=p.id,
                ticker=h.ticker,
                name=h.name,
                quantity=h.quantity,
                average_cost=h.average_cost,
                current_price=h.current_price,
                price_status=(
                    getattr(h, "price_status", None)
                    or ("uploaded_current_price" if h.current_price is not None else "pending")
                ),
                price_source=(
                    getattr(h, "price_source", None)
                    or ("uploaded_csv" if h.current_price is not None else None)
                ),
                price_timestamp=getattr(h, "price_timestamp", None) or (now if h.current_price is not None else None),
                price_failure_reason=getattr(h, "price_failure_reason", None),
                sector=h.sector,
                industry=getattr(h, "industry", None),
                purchase_date=getattr(h, "purchase_date", None),
                notes=getattr(h, "notes", None),
                asset_class=h.asset_class or "Equity",
                currency=h.currency or "INR",
                # Enrichment fields — explicitly set to "pending" so DB state is
                # deterministic.  Background enrichment overwrites these; if it
                # crashes, the crash-recovery step in run_background_enrichment
                # will flip them to "failed" so enrichment_complete can resolve.
                enrichment_status="pending",
                fundamentals_status="pending",
                peers_status="pending",
            )
            for h in holdings
        ]
        self.db.add_all(db_holdings)
        if source_content is not None and self.user_id is not None:
            from app.services.revision_service import RevisionService

            RevisionService(self.db, user_id=self.user_id).accept_upload(
                portfolio_id=p.id, filename=filename, content=source_content,
                holdings=holdings, idempotency_key=idempotency_key,
            )
        if commit:
            self.db.commit()
            invalidate_private_computations()
            self.db.refresh(p)
        else:
            self.db.flush()

        logger.info(
            "Saved uploaded portfolio id=%s with %d holdings",
            p.id, len(db_holdings),
        )
        return p

    # ─── Refresh / re-import ─────────────────────────────────────────────────

    def refresh_portfolio(
        self,
        portfolio_id: int,
        holdings: list[HoldingBase],
        filename: str,
        *,
        source_content: bytes | None = None,
        source_media_type: str | None = None,
        expected_revision_id: int | None = None,
        check_expected_revision: bool = False,
        idempotency_key: str | None = None,
        commit: bool = True,
    ) -> tuple[Portfolio, Optional[int], Optional[int]]:
        """
        Replace an existing uploaded portfolio's holdings with new data.

        Steps:
          1. Capture a pre-refresh snapshot (preserves history)
          2. Delete existing holdings
          3. Insert new holdings
          4. Update source metadata + last_synced_at
          5. Capture a post-refresh snapshot
          6. Return (updated portfolio, pre_snap_id, post_snap_id)
        """
        from app.services.snapshot_service import SnapshotService

        validate_source_filename(filename)
        lock_import_owner(self.db, user_id=self.user_id)
        p = self.get_by_id(portfolio_id)
        if p is None:
            raise ValueError(f"Portfolio {portfolio_id} not found")
        if p.source not in ("uploaded", "broker"):
            raise ValueError(f"Portfolio '{p.name}' (source={p.source}) is not refreshable")
        if settings.AUTH_ENABLED and not source_content:
            raise ValueError("Authenticated refresh requires source evidence")

        if self.user_id is None and p.user_id is not None:
            lock_import_owner(self.db, user_id=p.user_id)

        # Serialize replacement with background writes against the same portfolio.
        locked = self.db.scalar(self._scope(select(Portfolio)).where(Portfolio.id == portfolio_id)
                                .with_for_update().execution_options(populate_existing=True))
        if locked is None:
            raise ValueError(f"Portfolio {portfolio_id} not found")
        p = locked
        if check_expected_revision and p.active_revision_id != expected_revision_id:
            from app.services.revision_service import RevisionConflict

            raise RevisionConflict("Portfolio revision changed during refresh")

        snap_svc = SnapshotService(self.db)
        now = datetime.now(timezone.utc)

        # 1. Pre-refresh snapshot (capture the "before" state)
        pre_snap = snap_svc.capture(p.id, label=upload_label("Pre-refresh (", filename, ")", limit=200), commit=False)
        pre_snap_id = pre_snap.id

        revision_service = None
        if source_content is not None and self.user_id is not None:
            from app.services.revision_service import RevisionService

            revision_service = RevisionService(self.db, user_id=self.user_id)
            if p.active_revision_id is None:
                revision_service.backfill(portfolio_id=p.id)

        # 2. Replace all holdings
        self.db.query(Holding).filter(Holding.portfolio_id == p.id).delete()
        broker_reported_price = source_media_type == "application/vnd.pinsight.broker-holdings+json"
        new_holdings = [
            Holding(
                portfolio_id=p.id,
                ticker=h.ticker,
                name=h.name,
                quantity=h.quantity,
                average_cost=h.average_cost,
                current_price=h.current_price,
                price_status=(
                    getattr(h, "price_status", None)
                    or (
                        "broker_reported" if broker_reported_price and h.current_price is not None
                        else "uploaded_current_price" if h.current_price is not None else "pending"
                    )
                ),
                price_source=(
                    getattr(h, "price_source", None)
                    or (
                        "broker_reported" if broker_reported_price and h.current_price is not None
                        else "uploaded_csv" if h.current_price is not None else None
                    )
                ),
                price_timestamp=getattr(h, "price_timestamp", None) or (now if h.current_price is not None else None),
                price_failure_reason=getattr(h, "price_failure_reason", None),
                sector=h.sector,
                industry=getattr(h, "industry", None),
                purchase_date=getattr(h, "purchase_date", None),
                notes=getattr(h, "notes", None),
                asset_class=h.asset_class or "Equity",
                currency=h.currency or "INR",
                # Enrichment fields reset to "pending" on refresh so downstream
                # pages don't display stale enrichment state from the previous import.
                enrichment_status="pending",
                fundamentals_status="pending",
                peers_status="pending",
            )
            for h in holdings
        ]
        self.db.add_all(new_holdings)

        # 3. Update source metadata
        meta = json.dumps({
            "filename":     filename,
            "row_count":    len(holdings),
            "import_time":  now.isoformat(),
        })
        p.upload_filename  = filename
        p.data_classification = (
            "broker_reported" if source_media_type == "application/vnd.pinsight.broker-holdings+json"
            else "user_supplied"
        )
        p.last_synced_at   = now
        p.source_metadata  = meta
        p.updated_at       = now
        if revision_service is not None:
            revision_service.accept_upload(
                portfolio_id=p.id, filename=filename, content=source_content,
                holdings=holdings, media_type=source_media_type,
                idempotency_key=idempotency_key,
            )
        self.db.flush()
        # Both snapshots, accepted revision, holdings and source share the same
        # transaction; a failed post-snapshot cannot leave partial acceptance.
        post_snap = snap_svc.capture(p.id, label=upload_label("Post-refresh (", filename, ")", limit=200), commit=False)
        post_snap_id = post_snap.id
        if commit:
            self.db.commit()
            invalidate_private_computations()
            self.db.refresh(p)

        logger.info(
            "Refreshed portfolio id=%s: %d holdings",
            p.id, len(new_holdings),
        )
        return p, pre_snap_id, post_snap_id

    # ─── Post-import enrichment persistence ──────────────────────────────────

    def patch_holdings_enrichment(
        self,
        portfolio_id: int,
        records: "list",   # list[EnrichmentRecord] — imported lazily to avoid circulars
    ) -> int:
        """
        Persist enrichment results (sector, name, industry, and all metadata fields)
        back to the DB so the data survives backend restarts.

        Accepts a list of EnrichmentRecord objects (from sector_enrichment.py).
        Only non-None / non-empty values overwrite existing DB values.

        Returns the count of DB rows actually updated.
        """
        if not records:
            return 0

        holdings_by_ticker: dict[str, Holding] = {
            h.ticker: h
            for h in self.db.query(Holding).filter(Holding.portfolio_id == portfolio_id).all()
        }

        updated = 0
        for rec in records:
            db_h = holdings_by_ticker.get(rec.ticker)
            if db_h is None:
                continue
            changed = False

            # ── Resolved sector ────────────────────────────────────────────────
            if rec.sector_source and rec.sector_status not in ("from_file",):
                if not db_h.sector or db_h.sector == "Unknown":
                    db_h.sector = rec.sector_source
                    changed = True

            # ── Resolved name ──────────────────────────────────────────────────
            if rec.name_source and rec.name_status not in ("from_file", "ticker_fallback"):
                if not db_h.name or db_h.name == db_h.ticker:
                    db_h.name = rec.name_source
                    changed = True

            # ── Industry ───────────────────────────────────────────────────────
            if rec.industry_source and not db_h.industry:
                db_h.industry = rec.industry_source
                changed = True

            # ── Enrichment metadata (always written) ───────────────────────────
            db_h.normalized_ticker   = rec.normalized_ticker
            db_h.sector_status       = rec.sector_status
            db_h.name_status         = rec.name_status
            db_h.enrichment_reason   = public_reason(rec.enrichment_reason, FailureReason.ENRICHMENT_FAILED)
            # Phase 3 — per-holding ingest status
            db_h.enrichment_status   = rec.enrichment_status
            db_h.fundamentals_status = rec.fundamentals_status
            db_h.peers_status        = "pending"   # not fetched at upload time
            if rec.last_enriched_at is not None:
                from datetime import timezone as _tz
                db_h.last_enriched_at = datetime.fromtimestamp(rec.last_enriched_at, tz=_tz.utc)
            db_h.failure_reason = db_h.enrichment_reason
            changed = True   # always mark changed to persist metadata

            if changed:
                updated += 1

        if updated:
            self.db.commit()
            invalidate_private_computations()
            logger.info(
                "Patched %d/%d holdings with enrichment data (portfolio_id=%s)",
                updated, len(records), portfolio_id,
            )
        return updated

    # ─── Create manual portfolio ──────────────────────────────────────────────

    def create_manual(self, name: str, description: Optional[str] = None) -> Portfolio:
        """Create an empty manual portfolio (no holdings yet)."""
        name = portfolio_display_name(name)
        p = Portfolio(
            user_id=self.user_id,
            name=name,
            source="manual",
            data_classification="user_supplied",
            is_active=False,
            description=description,
        )
        self.db.add(p)
        self.db.commit()
        invalidate_private_computations()
        self.db.refresh(p)
        return p

    # ─── Internal helpers ─────────────────────────────────────────────────────

    def _to_meta(self, p: Portfolio) -> PortfolioMeta:
        num_holdings = (
            self.db.query(Holding)
            .filter(Holding.portfolio_id == p.id)
            .count()
        )
        return PortfolioMeta(
            id=p.id,
            name=p.name,
            source=p.source,
            data_classification=p.data_classification,
            is_active=p.is_active,
            active_revision_id=p.active_revision_id,
            description=p.description,
            upload_filename=p.upload_filename,
            num_holdings=num_holdings,
            last_synced_at=getattr(p, "last_synced_at", None),
            source_metadata=getattr(p, "source_metadata", None),
            created_at=p.created_at,
            updated_at=p.updated_at,
        )
