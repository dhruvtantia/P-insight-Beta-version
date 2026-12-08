"""
Legacy upload confirm service.

This preserves the existing /upload/confirm behavior while moving orchestration
out of the route layer. V2 confirm remains the preferred fast path.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Optional

import pandas as pd
from fastapi import BackgroundTasks

from app.core.public_errors import FailureReason
from app.core.config import settings
from app.data_providers.file_provider import UPLOADS_PATH
from app.ingestion.column_detector import REQUIRED_FIELDS
from app.ingestion.normalizer import normalize_to_holdings
from app.ingestion.sector_enrichment import enrich_holdings
from app.schemas.upload import ConfirmResponse
from app.services.upload_file_utils import (
    UploadServiceError,
    load_dataframe_from_upload,
    parse_column_mapping,
    upload_filename,
    validate_column_mapping,
)
from app.services.upload_v2_service import pre_warm_uploaded_quant_cache
from app.services.revision_service import lock_current_import

logger = logging.getLogger(__name__)


def _parse_legacy_column_mapping(column_mapping: str) -> dict[str, Optional[str]]:
    col_map = parse_column_mapping(column_mapping)

    missing_required = [field for field in REQUIRED_FIELDS if col_map.get(field) is None]
    if missing_required:
        raise UploadServiceError(
            422,
            (
                f"Required columns are not mapped: {missing_required}. "
                f"These columns must be present: ticker (or symbol/scrip/instrument), "
                f"quantity (or qty/shares/units), "
                f"average_cost (or avg_price/buy_price/cost_per_share). "
                f"Company name and sector are optional."
            ),
        )
    return col_map


async def confirm_legacy_upload(
    *,
    filename: str | None,
    content: bytes,
    column_mapping: str,
    background_tasks: BackgroundTasks,
    user_id: Optional[int],
    uploads_path: Path = UPLOADS_PATH,
) -> ConfirmResponse:
    col_map = _parse_legacy_column_mapping(column_mapping)
    df = load_dataframe_from_upload(filename, content)
    if df.empty:
        raise UploadServiceError(422, "The uploaded file has no data rows.")
    validate_column_mapping(col_map, list(df.columns))

    holdings, skipped = normalize_to_holdings(df, col_map)
    if not holdings:
        raise UploadServiceError(
            422,
            (
                f"No valid rows could be parsed. "
                f"{len(skipped)} row(s) had invalid required values. Check the column mapping."
            ),
        )

    resolved_filename = upload_filename(filename)
    portfolio_id, revision_id = _persist_legacy_base_portfolio(
        holdings, resolved_filename, user_id=user_id, source_content=content,
    )

    holdings, enrich_records, enriched_count, enrichment_note = await asyncio.to_thread(
        enrich_holdings, holdings
    )
    _patch_legacy_enrichment(
        portfolio_id, enrich_records, expected_user_id=user_id,
        expected_revision_id=revision_id,
    )
    holdings = await _fetch_and_persist_prices(
        portfolio_id, holdings, expected_user_id=user_id,
        expected_revision_id=revision_id,
    )
    _schedule_legacy_background_work(
        background_tasks, portfolio_id, holdings, expected_user_id=user_id,
        expected_revision_id=revision_id,
    )
    _save_legacy_canonical_csv(uploads_path, holdings)

    rows_fully_enriched = sum(1 for record in enrich_records if record.fully_enriched)
    rows_partially_enriched = sum(1 for record in enrich_records if record.partially_enriched)
    rows_sector_unknown = sum(1 for record in enrich_records if record.sector_status == "unknown")
    rows_no_fundamentals = sum(
        1 for record in enrich_records if record.fundamentals_status == "unavailable"
    )
    enrichment_details = [record.to_dict() for record in enrich_records]

    logger.info(
        "Upload confirmed: %d holdings, %d skipped, %d enriched "
        "(fully=%d, partial=%d, unknown=%d, no_fundamentals=%d), portfolio_id=%s",
        len(holdings),
        len(skipped),
        enriched_count,
        rows_fully_enriched,
        rows_partially_enriched,
        rows_sector_unknown,
        rows_no_fundamentals,
        portfolio_id,
    )

    return ConfirmResponse(
        success=True,
        filename=resolved_filename,
        rows_accepted=len(holdings),
        rows_rejected=len(skipped),
        skipped_details=skipped[:10],
        rows_fully_enriched=rows_fully_enriched,
        rows_partially_enriched=rows_partially_enriched,
        rows_sector_unknown=rows_sector_unknown,
        rows_no_fundamentals=rows_no_fundamentals,
        enriched_count=enriched_count,
        enrichment_note=enrichment_note,
        enrichment_details=enrichment_details,
        holdings_parsed=len(holdings),
        message=(
            f"Successfully imported {len(holdings)} holding(s)."
            + (f" {len(skipped)} row(s) skipped." if skipped else " All rows imported.")
        ),
    )


def _persist_legacy_base_portfolio(
    holdings, filename: str, *, user_id: Optional[int], source_content: bytes | None = None,
) -> tuple[int, int | None]:
    try:
        from app.db.database import SessionLocal
        from app.services.portfolio_manager import PortfolioManagerService
        from app.services.snapshot_service import SnapshotService

        db_session = SessionLocal()
        try:
            manager = PortfolioManagerService(db_session, user_id=user_id)
            portfolio = manager.save_uploaded_portfolio(
                holdings, filename=filename, source_content=source_content,
            )
            SnapshotService(db_session).capture(portfolio.id, label=f"Auto — upload ({filename})")
            return portfolio.id, portfolio.active_revision_id
        finally:
            db_session.close()
    except Exception as exc:
        logger.error("Could not persist upload to DB: %s", exc)
        raise UploadServiceError(500, FailureReason.SAVE_FAILED.value) from exc


def _patch_legacy_enrichment(
    portfolio_id: int, enrich_records: list, *, expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> None:
    try:
        from app.db.database import SessionLocal
        from app.services.portfolio_manager import PortfolioManagerService

        patch_session = SessionLocal()
        try:
            if expected_revision_id is not None and not lock_current_import(
                patch_session, portfolio_id=portfolio_id, user_id=expected_user_id,
                revision_id=expected_revision_id,
            ):
                return
            PortfolioManagerService(patch_session).patch_holdings_enrichment(
                portfolio_id,
                enrich_records,
            )
        finally:
            patch_session.close()
    except Exception as exc:
        logger.warning("Could not persist enrichment to DB: %s", exc)


async def _fetch_and_persist_prices(
    portfolio_id: int, holdings: list, *, expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> list:
    if not settings.LIVE_API_ENABLED:
        _persist_legacy_price_outcomes(
            portfolio_id, [holding.ticker for holding in holdings], {},
            FailureReason.MARKET_DISABLED.value,
            provider_attempted=False,
            expected_user_id=expected_user_id, expected_revision_id=expected_revision_id,
        )
        return holdings
    try:
        from app.data_providers.live_provider import (
            YFINANCE_AVAILABLE as yfinance_available,
            _fetch_live_prices_batch,
        )
    except ImportError:
        _persist_legacy_price_outcomes(
            portfolio_id,
            [holding.ticker for holding in holdings],
            {},
            "live price provider is not importable",
            expected_user_id=expected_user_id, expected_revision_id=expected_revision_id,
        )
        return holdings

    if not yfinance_available:
        _persist_legacy_price_outcomes(
            portfolio_id,
            [holding.ticker for holding in holdings],
            {},
            "yfinance is not installed",
            expected_user_id=expected_user_id, expected_revision_id=expected_revision_id,
        )
        return holdings

    ticker_list = [holding.ticker for holding in holdings]
    prices: dict[str, float] = {}
    failure_reason: str | None = None
    try:
        prices = await asyncio.wait_for(
            asyncio.to_thread(_fetch_live_prices_batch, ticker_list),
            timeout=20.0,
        )
        logger.info("Upload price fetch: got %d/%d prices", len(prices), len(ticker_list))
    except asyncio.TimeoutError:
        logger.warning("Upload price fetch timed out after 20s — proceeding without live prices")
        failure_reason = "live price fetch timed out after 20s"

    updated_holdings = [
        holding.model_copy(update={"current_price": prices[holding.ticker]})
        if holding.ticker in prices else holding
        for holding in holdings
    ]
    _persist_legacy_price_outcomes(
        portfolio_id, ticker_list, prices, failure_reason,
        expected_user_id=expected_user_id, expected_revision_id=expected_revision_id,
    )

    return updated_holdings


def _persist_legacy_price_outcomes(
    portfolio_id: int,
    ticker_list: list[str],
    prices: dict[str, float],
    failure_reason: str | None = None,
    *, provider_attempted: bool = True, expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> None:
    try:
        from app.db.database import SessionLocal
        from app.services.price_enrichment_service import persist_price_outcomes

        price_session = SessionLocal()
        try:
            if expected_revision_id is not None and not lock_current_import(
                price_session, portfolio_id=portfolio_id, user_id=expected_user_id,
                revision_id=expected_revision_id,
            ):
                return
            persist_price_outcomes(
                db=price_session,
                portfolio_id=portfolio_id,
                requested_tickers=ticker_list,
                prices=prices,
                failure_reason=failure_reason,
                provider_attempted=provider_attempted,
            )
            logger.info(
                "Persisted price outcomes to DB: %d live prices (portfolio_id=%s)",
                len(prices),
                portfolio_id,
            )
        finally:
            price_session.close()
    except Exception as exc:
        logger.warning("Could not persist price outcomes to DB: %s", exc)


def _schedule_legacy_background_work(
    background_tasks: BackgroundTasks,
    portfolio_id: int,
    holdings: list,
    *, expected_user_id: int | None = None,
    expected_revision_id: int | None = None,
) -> None:
    try:
        from app.db.database import SessionLocal

        background_tasks.add_task(
            pre_warm_uploaded_quant_cache,
            SessionLocal,
            portfolio_id,
            "1y",
            expected_user_id=expected_user_id,
            expected_revision_id=expected_revision_id,
        )
    except Exception as exc:
        logger.warning("Could not schedule quant pre-warm (non-fatal): %s", exc)

    try:
        from app.db.database import SessionLocal as HistorySessionLocal
        from app.services.history_service import (
            build_and_store_portfolio_history,
            set_history_build_status,
        )

        set_history_build_status(portfolio_id, "pending", revision_id=expected_revision_id)
        background_tasks.add_task(
            build_and_store_portfolio_history,
            portfolio_id,
            list(holdings),
            HistorySessionLocal,
            expected_user_id=expected_user_id,
            expected_revision_id=expected_revision_id,
        )
        logger.info(
            "Scheduled portfolio history build for portfolio_id=%s (%d tickers)",
            portfolio_id,
            len(holdings),
        )
    except Exception as exc:
        logger.warning("Could not schedule portfolio history build (non-fatal): %s", exc)


def _save_legacy_canonical_csv(uploads_path: Path, holdings: list) -> None:
    uploads_path.mkdir(parents=True, exist_ok=True)
    rows_data = [
        {
            "ticker":        holding.ticker,
            "name":          holding.name,
            "quantity":      holding.quantity,
            "average_cost":  holding.average_cost,
            "current_price": holding.current_price,
            "price_status":  getattr(holding, "price_status", None) or (
                "uploaded_current_price" if holding.current_price is not None else "pending"
            ),
            "price_source":  getattr(holding, "price_source", None),
            "sector":        holding.sector or "Unknown",
            "asset_class":   holding.asset_class or "Equity",
            "currency":      holding.currency or "INR",
        }
        for holding in holdings
    ]
    pd.DataFrame(rows_data).to_csv(uploads_path / "portfolio_uploaded.csv", index=False)
