"""
Upload V2 Service — Isolated fast-path pipeline
------------------------------------------------
Separates base persist (fast, < 2 s) from enrichment (slow, async background).

Pipeline stages:
  1. classify_rows_v2(df, col_map)
       → (accepted: list[HoldingBase], rejected: list[RejectedRow],
          warning_rows: list[WarningRow])
     Uses the same normaliser helpers as the existing path.
     Adds a new tier: valid_with_warning — accepted but flagged.

  2. persist_base_portfolio(accepted, filename, db, user_id=user_id)
       → (portfolio_id, revision_id, replayed)
     Single session, single commit.  All holdings enter the DB with
     enrichment_status="pending".

  3. [background] run_background_enrichment(portfolio_id, holdings, db_factory)
     Runs enrich_holdings() + price batch fetch + DB-backed quant pre-warm
     + history build — identical to what the old confirm endpoint did inline,
     but now as a background task so the HTTP response is not blocked.

  4. get_enrichment_status(portfolio_id, db) → V2StatusResponse
     Reads current per-holding enrichment state from the DB for polling.

Downstream compatibility:
  HoldingBase is the same schema as before.  The same Holding ORM model is
  written. Existing downstream routes (/portfolio/full, /analytics/ratios,
  /quant/full) still read that projection. With authenticated uploads, W3 source
  metadata and an accepted revision commit alongside it.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Optional

from fastapi import BackgroundTasks
from app.core.config import settings
from app.core.public_errors import FailureReason

from app.ingestion.column_detector import REQUIRED_FIELDS
from app.schemas.portfolio import HoldingBase
from app.schemas.upload_v2 import (
    RejectedRow,
    WarningRow,
    HoldingEnrichmentStatus,
    V2StatusResponse,
    V2ConfirmResponse,
)
from app.services.upload_file_utils import (
    UploadServiceError,
    load_dataframe_from_upload,
    parse_column_mapping,
    reject_duplicate_holdings,
    upload_filename,
    validate_column_mapping,
    validate_import_command_id,
    verify_preview_digest,
)
from app.services.revision_service import RevisionConflict, RevisionService, lock_current_import
from app.models.user import User
from app.ingestion.normalizer import (
    _clean_ticker,
    _clean_numeric,
    _clean_date,
    invalid_optional_price,
    isin_warning,
)

import pandas as pd
from sqlalchemy import select

logger = logging.getLogger(__name__)

# ─── Thresholds for warnings ──────────────────────────────────────────────────

_WARN_LARGE_QTY    = 500_000   # shares — warn but accept
_WARN_LARGE_PRICE  = 200_000   # INR per unit — warn but accept (MRF ~₹130k is valid)


# ─── Row classification (V2) ──────────────────────────────────────────────────

def classify_rows_v2(
    df: "pd.DataFrame",
    column_mapping: dict[str, Optional[str]],
) -> tuple[list[HoldingBase], list[RejectedRow], list[WarningRow]]:
    """
    Classify every row as valid, valid_with_warning, or invalid.

    Accepted (valid + valid_with_warning) rows are returned as HoldingBase objects.
    Invalid rows are returned as RejectedRow objects.
    Rows with warnings also appear in warning_rows (with ticker + warning messages).

    Classification rules:
      invalid             — missing ticker / invalid quantity / invalid average_cost
      valid_with_warning  — ISIN-format ticker; very large quantity; very high unit price
      valid               — everything else
    """
    accepted:     list[HoldingBase] = []
    rejected:     list[RejectedRow] = []
    warning_rows: list[WarningRow]  = []

    def _get(field: str, row: pd.Series):
        col = column_mapping.get(field)
        if col is None or col not in row.index:
            return None
        v = row[col]
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

    for idx, raw in df.iterrows():
        row_idx = int(idx)  # type: ignore[arg-type]

        # ── Required field extraction ──────────────────────────────────────────
        raw_ticker = _get("ticker", raw)
        ticker     = _clean_ticker(raw_ticker)
        qty        = _clean_numeric(_get("quantity", raw))
        avg_cost   = _clean_numeric(_get("average_cost", raw))

        # ── Optional field extraction ──────────────────────────────────────────
        name_val  = _get("name", raw)
        name      = str(name_val).strip() if name_val else (ticker or "Unknown")
        raw_price = _get("current_price", raw)
        cur_price = _clean_numeric(raw_price)
        sector_v  = _get("sector", raw)
        sector    = str(sector_v).strip() if sector_v else None
        industry_v = _get("industry", raw)
        industry  = str(industry_v).strip() if industry_v else None
        pur_date  = _clean_date(_get("purchase_date", raw))
        notes_v   = _get("notes", raw)
        notes     = str(notes_v).strip() if notes_v else None

        # ── Invalid check — required fields ───────────────────────────────────
        reasons: list[str] = []
        if not ticker:
            reasons.append("missing ticker — column is blank or unrecognised")
        if qty is None:
            reasons.append(f"missing quantity — could not parse {_get('quantity', raw)!r}")
        elif qty <= 0:
            reasons.append(f"invalid quantity {qty!r} — must be > 0")
        if avg_cost is None:
            reasons.append(f"missing average_cost — could not parse {_get('average_cost', raw)!r}")
        elif avg_cost <= 0:
            reasons.append(f"invalid average_cost {avg_cost!r} — must be > 0")
        if invalid_optional_price(raw_price, cur_price):
            reasons.append(f"invalid current_price {raw_price!r} — must be a nonnegative number or blank")

        if reasons:
            rejected.append(RejectedRow(
                row_index=row_idx,
                raw_ticker=str(raw_ticker) if raw_ticker is not None else None,
                reasons=reasons,
            ))
            continue

        # ── Warning check — valid but flagged ─────────────────────────────────
        warnings: list[str] = []

        identifier_warning = isin_warning(ticker)
        if identifier_warning:
            warnings.append(identifier_warning)

        if qty is not None and qty > _WARN_LARGE_QTY:
            warnings.append(
                f"Very large quantity {qty:,.0f} — please verify this is correct."
            )

        if avg_cost is not None and avg_cost > _WARN_LARGE_PRICE:
            warnings.append(
                f"High unit price ₹{avg_cost:,.2f} — please verify "
                f"(MRF, Shree Cement etc. are valid; most others are not this expensive)."
            )

        # ── Build HoldingBase and accept ──────────────────────────────────────
        try:
            h = HoldingBase(
                ticker=ticker,
                name=name,
                quantity=qty,
                average_cost=avg_cost,
                current_price=cur_price,
                price_status="uploaded_current_price" if cur_price is not None else None,
                price_source="uploaded_csv" if cur_price is not None else None,
                sector=sector,
                industry=industry,
                purchase_date=pur_date,
                notes=notes,
                asset_class="Equity",
                currency="INR",
                data_source="uploaded",
            )
        except Exception:
            rejected.append(RejectedRow(
                row_index=row_idx,
                raw_ticker=ticker,
                reasons=[FailureReason.INVALID_ROW.value],
            ))
            continue

        accepted.append(h)

        if warnings:
            warning_rows.append(WarningRow(
                row_index=row_idx,
                ticker=ticker,
                warnings=warnings,
            ))

    return accepted, rejected, warning_rows


# ─── Base portfolio persistence ───────────────────────────────────────────────

def persist_base_portfolio(
    holdings: list[HoldingBase],
    filename: str,
    db,                   # sqlalchemy Session
    *,
    user_id: Optional[int],
    source_content: bytes | None = None,
    idempotency_key: str | None = None,
) -> tuple[int, int | None, bool]:
    """
    Persist the base portfolio (no enrichment data) as a single transaction.
    Returns portfolio ID, active revision ID, and whether this command replayed.

    Uses PortfolioManagerService.save_uploaded_portfolio() so the logic is
    identical to the existing path — no duplication. `user_id` stamps ownership
    (None in legacy single-user mode).
    """
    from app.services.portfolio_manager import PortfolioManagerService
    from app.services.snapshot_service import SnapshotService

    if idempotency_key and user_id is not None:
        if db.scalar(select(User).where(User.id == user_id).with_for_update()) is None:
            raise ValueError("Upload owner does not exist")
        previous = RevisionService(db, user_id=user_id).replay_upload(
            idempotency_key=idempotency_key, content=source_content or b"", holdings=holdings,
        )
        if previous is not None:
            return previous.id, previous.active_revision_id, True

    mgr = PortfolioManagerService(db, user_id=user_id)
    portfolio = mgr.save_uploaded_portfolio(
        holdings, filename=filename, source_content=source_content,
        idempotency_key=idempotency_key if user_id is not None else None,
    )

    # Auto-snapshot on upload
    try:
        SnapshotService(db).capture(portfolio.id, label=f"Auto — upload ({filename})")
    except Exception as exc:
        logger.warning("Could not create upload snapshot: %s", exc)

    return portfolio.id, portfolio.active_revision_id, False


# ─── DB-backed quant pre-warm ────────────────────────────────────────────────

async def pre_warm_uploaded_quant_cache(
    db_factory,
    portfolio_id: int,
    period: str = "1y",
    *,
    expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> None:
    """
    Pre-warm quant analytics from durable DB state, not FileDataProvider memory.

    The active uploaded portfolio can change while background work is still
    running. To avoid warming the shared "uploaded" quant cache with stale
    holdings, skip the job if this portfolio is no longer active.
    """
    if not settings.LIVE_API_ENABLED:
        return
    db = db_factory()
    try:
        from app.analytics.quant_service import pre_warm_cache
        from app.data_providers.uploaded_provider import UploadedPortfolioProvider
        from app.models.portfolio import Portfolio

        portfolio = db.query(Portfolio).filter(Portfolio.id == portfolio_id).first()
        if portfolio is None:
            logger.info("Skipping quant pre-warm; portfolio_id=%s no longer exists", portfolio_id)
            return
        if not portfolio.is_active:
            logger.info("Skipping quant pre-warm; portfolio_id=%s is no longer active", portfolio_id)
            return
        if (expected_revision_id is not None and (
            portfolio.user_id != expected_user_id
            or portfolio.active_revision_id != expected_revision_id
        )):
            logger.info("Skipping superseded quant pre-warm for portfolio_id=%s", portfolio_id)
            return

        await pre_warm_cache(
            UploadedPortfolioProvider(db=db, portfolio_id=portfolio_id, user_id=portfolio.user_id),
            period,
        )
    except Exception as exc:
        logger.warning("V2 quant pre-warm failed (non-fatal): %s", exc)
    finally:
        db.close()


# ─── Background enrichment task ──────────────────────────────────────────────

async def run_background_enrichment(
    portfolio_id: int,
    holdings: list[HoldingBase],
    db_factory,            # callable → Session (e.g. SessionLocal)
    *,
    expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> None:
    """
    Background task: enrich holdings, fetch live prices, update DB,
    pre-warm quant cache from DB-backed holdings, and build portfolio history.

    Designed to be fire-and-forget via FastAPI BackgroundTasks.  All errors
    are caught and logged — they must NEVER surface to the user or crash the
    background thread.

    This is functionally identical to what the old /upload/confirm endpoint
    did inline (via asyncio.to_thread) — now it runs after the HTTP response
    has already been sent.
    """
    logger.info(
        "V2 background enrichment started: portfolio_id=%s, %d holdings",
        portfolio_id, len(holdings),
    )

    def current(db) -> bool:
        return lock_current_import(
            db, portfolio_id=portfolio_id, user_id=expected_user_id,
            revision_id=expected_revision_id,
        )

    check_db = db_factory()
    try:
        if not current(check_db):
            logger.info("Skipping superseded enrichment for portfolio_id=%s", portfolio_id)
            return
    finally:
        check_db.close()

    # ── 1. Sector/name/industry enrichment ────────────────────────────────────
    try:
        from app.ingestion.sector_enrichment import enrich_holdings
        enriched_holdings, enrich_records, enriched_count, _ = await asyncio.to_thread(
            enrich_holdings, holdings
        )
        logger.info(
            "V2 enrichment: %d/%d holdings updated (portfolio_id=%s)",
            enriched_count, len(holdings), portfolio_id,
        )
    except Exception as exc:
        logger.error("V2 enrichment failed (non-fatal): %s", exc)
        enriched_holdings = holdings
        enrich_records = []

    # ── 2. Persist enrichment results to DB ───────────────────────────────────
    if enrich_records:
        try:
            db = db_factory()
            try:
                if not current(db):
                    return
                from app.services.portfolio_manager import PortfolioManagerService
                PortfolioManagerService(db).patch_holdings_enrichment(
                    portfolio_id, enrich_records
                )
            finally:
                db.close()
        except Exception as exc:
            logger.error(
                "V2 could not persist enrichment to DB (portfolio_id=%s): %s",
                portfolio_id, exc,
            )

    # ── 3. Batch live price fetch ──────────────────────────────────────────────
    prices: dict[str, float] = {}
    price_failure_reason: str | None = None
    try:
        from app.data_providers.live_provider import (
            YFINANCE_AVAILABLE as _YF_OK,
            _fetch_live_prices_batch,
        )
        if settings.LIVE_API_ENABLED and _YF_OK:
            ticker_list = [h.ticker for h in enriched_holdings]
            try:
                prices = await asyncio.wait_for(
                    asyncio.to_thread(_fetch_live_prices_batch, ticker_list),
                    timeout=25.0,
                )
                logger.info(
                    "V2 price fetch: %d/%d prices received (portfolio_id=%s)",
                    len(prices), len(ticker_list), portfolio_id,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "V2 price fetch timed out after 25s (portfolio_id=%s) — "
                    "proceeding without live prices", portfolio_id,
                )
                price_failure_reason = "live price fetch timed out after 25s"
        elif not settings.LIVE_API_ENABLED:
            price_failure_reason = FailureReason.MARKET_DISABLED.value
        else:
            price_failure_reason = "yfinance is not installed"
    except ImportError:
        price_failure_reason = "live price provider is not importable"

    # ── 4. Apply prices to enriched holdings and patch DB ─────────────────────
    enriched_holdings = [
        h.model_copy(update={"current_price": prices[h.ticker]})
        if h.ticker in prices else h
        for h in enriched_holdings
    ]
    try:
        from app.services.price_enrichment_service import persist_price_outcomes

        db = db_factory()
        try:
            if not current(db):
                return
            persist_price_outcomes(
                db=db,
                portfolio_id=portfolio_id,
                requested_tickers=[h.ticker for h in enriched_holdings],
                prices=prices,
                failure_reason=price_failure_reason,
                provider_attempted=settings.LIVE_API_ENABLED,
            )
        finally:
            db.close()
    except Exception as exc:
        logger.error(
            "V2 could not persist price outcomes to DB (portfolio_id=%s): %s",
            portfolio_id, exc,
        )

    # ── 5. Update peers_status based on enrichment outcome ───────────────────
    # peers_status starts as "pending" on every holding.  We don't do a full
    # peers analysis here (that's the /peers endpoint's job), but we do flip
    # the status to "found" (sector known → peer candidates plausible) or
    # "none" (sector unknown → peer lookup will likely fail) so that the
    # status endpoint doesn't show "pending" forever.
    if enrich_records:
        try:
            from app.models.portfolio import Holding as _DBHolding2
            db = db_factory()
            try:
                if not current(db):
                    return
                db_hs = (
                    db.query(_DBHolding2)
                    .filter(_DBHolding2.portfolio_id == portfolio_id)
                    .all()
                )
                ticker_to_peers: dict[str, str] = {}
                for rec in enrich_records:
                    # If sector was resolved from any real source → peers plausible
                    if rec.sector_status not in ("unknown", "ticker_fallback", None):
                        ticker_to_peers[rec.ticker] = "found"
                    else:
                        ticker_to_peers[rec.ticker] = "none"

                for db_h in db_hs:
                    ps = ticker_to_peers.get(db_h.ticker, "none")
                    db_h.peers_status = ps
                db.commit()
                logger.info(
                    "V2 peers_status updated for %d holdings (portfolio_id=%s)",
                    len(db_hs), portfolio_id,
                )
            finally:
                db.close()
        except Exception as exc:
            logger.error(
                "V2 could not update peers_status (portfolio_id=%s): %s",
                portfolio_id, exc,
            )

    # ── 6. Crash recovery — mark any holdings still "pending" as "failed" ────
    # If enrichment crashed or a ticker was silently skipped, its DB row stays
    # at enrichment_status="pending", which keeps enrichment_complete=False
    # forever.  Flush them to "failed" now so polling can resolve.
    try:
        from app.models.portfolio import Holding as _DBHolding3
        from datetime import timezone as _tz
        db = db_factory()
        try:
            if not current(db):
                return
            stuck = (
                db.query(_DBHolding3)
                .filter(
                    _DBHolding3.portfolio_id == portfolio_id,
                    _DBHolding3.enrichment_status == "pending",
                )
                .all()
            )
            if stuck:
                now = datetime.now(_tz.utc)
                for db_h in stuck:
                    db_h.enrichment_status   = "failed"
                    db_h.fundamentals_status = "unavailable"
                    db_h.failure_reason      = "enrichment_not_reached"
                    db_h.last_enriched_at    = now
                db.commit()
                logger.warning(
                    "V2 crash recovery: marked %d stuck-pending holdings as 'failed' "
                    "(portfolio_id=%s)",
                    len(stuck), portfolio_id,
                )
        finally:
            db.close()
    except Exception as exc:
        logger.error(
            "V2 crash-recovery step failed (portfolio_id=%s): %s",
            portfolio_id, exc,
        )

    # ── 7. Quant cache pre-warm ───────────────────────────────────────────────
    await pre_warm_uploaded_quant_cache(
        db_factory, portfolio_id, "1y",
        expected_user_id=expected_user_id,
        expected_revision_id=expected_revision_id,
    )

    # ── 8. Portfolio history build ────────────────────────────────────────────
    try:
        from app.services.history_service import (
            build_and_store_portfolio_history,
            set_history_build_status,
        )
        check_db = db_factory()
        try:
            if not current(check_db):
                return
        finally:
            check_db.close()
        set_history_build_status(portfolio_id, "pending", revision_id=expected_revision_id)
        await asyncio.to_thread(
            build_and_store_portfolio_history,
            portfolio_id,
            list(enriched_holdings),
            db_factory,
            expected_user_id=expected_user_id,
            expected_revision_id=expected_revision_id,
        )
    except Exception as exc:
        logger.warning(
            "V2 history build failed (non-fatal, portfolio_id=%s): %s",
            portfolio_id, exc,
        )

    logger.info(
        "V2 background enrichment complete: portfolio_id=%s", portfolio_id
    )


# ─── V2 confirm orchestration ────────────────────────────────────────────────

async def confirm_upload_v2_file(
    *,
    filename: str | None,
    content: bytes,
    column_mapping: str,
    background_tasks: BackgroundTasks,
    user_id: Optional[int],
    source_digest: str | None = None,
    import_command_id: str | None = None,
    enrichment_task=run_background_enrichment,
) -> V2ConfirmResponse:
    """
    Confirm a V2 upload from raw file bytes.

    Route handlers own HTTP concerns; this service owns row classification,
    base persistence, post-upload side-effect scheduling, and response assembly.
    """
    col_map = _parse_v2_column_mapping(column_mapping)
    df = load_dataframe_from_upload(filename, content)
    if settings.AUTH_ENABLED and user_id is not None:
        if source_digest is None or import_command_id is None:
            raise UploadServiceError(422, "Preview digest and import command ID are required.")
    verify_preview_digest(content, source_digest)
    if df.empty:
        raise UploadServiceError(422, "The uploaded file has no data rows.")
    validate_column_mapping(col_map, list(df.columns))
    validate_import_command_id(import_command_id)

    total_rows = len(df)
    accepted, rejected, warning_rows = classify_rows_v2(df, col_map)

    if not accepted:
        raise UploadServiceError(
            422,
            (
                f"No valid rows could be parsed. "
                f"{len(rejected)} row(s) had errors: "
                f"{[row.reasons for row in rejected[:3]]}"
            ),
        )
    reject_duplicate_holdings(accepted)

    resolved_filename = upload_filename(filename)
    portfolio_id, revision_id, replayed = _persist_v2_base_portfolio(
        accepted, resolved_filename, user_id=user_id, source_content=content,
        idempotency_key=import_command_id,
    )

    from app.db.database import SessionLocal
    from app.services.post_upload_workflow import PostUploadWorkflow, UploadCompleted

    if not replayed:
        PostUploadWorkflow(
            background_tasks=background_tasks,
            db_factory=SessionLocal,
            enrichment_task=enrichment_task,
        ).run(UploadCompleted(
            portfolio_id=portfolio_id,
            holdings=list(accepted),
            filename=resolved_filename,
            user_id=user_id,
            revision_id=revision_id,
        ))

    result = build_v2_response(
        portfolio_id=portfolio_id,
        filename=resolved_filename,
        accepted=accepted,
        rejected=rejected,
        warning_rows=warning_rows,
        total_rows=total_rows,
    )

    logger.info(
        "V2 confirm: portfolio_id=%s, accepted=%d (warnings=%d), rejected=%d",
        portfolio_id,
        len(accepted),
        len(warning_rows),
        len(rejected),
    )
    return result


def _parse_v2_column_mapping(column_mapping: str) -> dict[str, Optional[str]]:
    col_map = parse_column_mapping(column_mapping)

    missing_required = [field for field in REQUIRED_FIELDS if col_map.get(field) is None]
    if missing_required:
        raise UploadServiceError(
            422,
            (
                f"Required columns are not mapped: {missing_required}. "
                f"ticker, quantity, and average_cost must all be mapped."
            ),
        )
    return col_map


def _persist_v2_base_portfolio(
    accepted: list[HoldingBase], filename: str, *, user_id: Optional[int],
    source_content: bytes | None = None, idempotency_key: str | None = None,
) -> tuple[int, int | None, bool]:
    try:
        from app.db.database import SessionLocal

        db = SessionLocal()
        try:
            return persist_base_portfolio(
                accepted, filename, db, user_id=user_id, source_content=source_content,
                idempotency_key=idempotency_key,
            )
        finally:
            db.close()
    except RevisionConflict as exc:
        raise UploadServiceError(409, str(exc)) from None
    except Exception as exc:
        logger.error("V2 DB persist failed: %s", exc)
        raise UploadServiceError(500, FailureReason.SAVE_FAILED.value) from exc


# ─── Enrichment status polling ────────────────────────────────────────────────

def get_enrichment_status(portfolio_id: int, db) -> V2StatusResponse:
    """
    Read current per-holding enrichment state from the DB.
    Called by GET /upload/v2/status/{portfolio_id} and
    GET /upload/status?portfolio_id=...
    """
    from app.models.portfolio import Holding as _DBHolding

    db_holdings = (
        db.query(_DBHolding)
        .filter(_DBHolding.portfolio_id == portfolio_id)
        .all()
    )

    status_list: list[HoldingEnrichmentStatus] = []
    counts = {"enriched": 0, "partial": 0, "pending": 0, "failed": 0}

    for h in db_holdings:
        es = h.enrichment_status or "pending"
        if es not in counts:
            es = "pending"
        counts[es] += 1

        le_at: Optional[str] = None
        if h.last_enriched_at:
            try:
                le_at = h.last_enriched_at.isoformat()
            except Exception:
                pass
        price_ts: Optional[str] = None
        if h.price_timestamp:
            try:
                price_ts = h.price_timestamp.isoformat()
            except Exception:
                pass

        status_list.append(HoldingEnrichmentStatus(
            ticker=h.ticker,
            normalized_ticker=h.normalized_ticker,
            enrichment_status=es,
            sector_status=h.sector_status,
            name_status=h.name_status,
            fundamentals_status=h.fundamentals_status or "pending",
            peers_status=h.peers_status or "pending",
            price_status=h.price_status,
            price_source=h.price_source,
            price_timestamp=price_ts,
            price_failure_reason=h.price_failure_reason,
            failure_reason=h.failure_reason,
            last_enriched_at=le_at,
        ))

    enrichment_complete = (counts["pending"] == 0)

    # Compute overall: spec-required field
    # "done"        — no holdings pending (could be mix of enriched/partial/failed)
    # "failed"      — no holdings pending AND every holding is "failed"
    # "in_progress" — at least one holding is still pending
    if not enrichment_complete:
        overall: str = "in_progress"
    elif counts["failed"] == len(db_holdings) and len(db_holdings) > 0:
        overall = "failed"
    else:
        overall = "done"

    return V2StatusResponse(
        portfolio_id=portfolio_id,
        total_holdings=len(db_holdings),
        enriched=counts["enriched"],
        partial=counts["partial"],
        pending=counts["pending"],
        failed=counts["failed"],
        enrichment_complete=enrichment_complete,
        overall=overall,
        holdings=status_list,
    )


# ─── Result builder ───────────────────────────────────────────────────────────

def build_v2_response(
    portfolio_id: int,
    filename: str,
    accepted: list[HoldingBase],
    rejected: list[RejectedRow],
    warning_rows: list[WarningRow],
    total_rows: int,
) -> V2ConfirmResponse:
    """Assemble the V2ConfirmResponse after a successful DB persist."""

    rows_valid = len(accepted) - len(warning_rows)
    rows_with_warning = len(warning_rows)
    rows_invalid = len(rejected)

    # Next action hint
    if rows_invalid > 0 and len(accepted) == 0:
        next_action = "fix_rejected"
    elif rows_with_warning > 0:
        next_action = "review_warnings"
    else:
        next_action = "dashboard"

    parts = [f"Successfully imported {len(accepted)} holding(s)."]
    if rows_invalid:
        parts.append(f"{rows_invalid} row(s) could not be imported.")
    if rows_with_warning:
        parts.append(
            f"{rows_with_warning} row(s) imported with warnings "
            f"(e.g. ISIN tickers — check enrichment status)."
        )
    parts.append("Enrichment running in background.")

    return V2ConfirmResponse(
        portfolio_id=portfolio_id,
        filename=filename,
        imported_at=datetime.now(timezone.utc).isoformat(),
        total_rows=total_rows,
        rows_valid=max(rows_valid, 0),
        rows_valid_with_warning=rows_with_warning,
        rows_invalid=rows_invalid,
        rejected_rows=rejected[:20],
        warning_rows=warning_rows[:20],
        enrichment_started=True,
        enrichment_complete=False,
        portfolio_usable=True,
        next_action=next_action,
        message=" ".join(parts),
    )
