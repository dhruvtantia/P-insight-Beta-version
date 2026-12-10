"""
Live Data API Endpoints — Phase 2
-----------------------------------
Dedicated routes for querying live market data directly from the yfinance provider.
These endpoints are separate from /portfolio/ to allow the UI to:
  - Fetch a live quote without loading the full portfolio
  - Enrich watchlist items with live prices
  - Inspect provider capabilities and cache health

Active routes:
  GET /live/quotes?tickers=TCS.NS,INFY.NS   → bulk live prices
  GET /live/fundamentals?ticker=TCS.NS       → full fundamentals for one ticker
  GET /live/status                           → yfinance availability + cache stats

DEPRECATED route (no longer called by any UI path as of 2026-04-12):
  GET /live/indices                          → SUPERSEDED by GET /api/v1/market/overview
                                               (DB-free, per-symbol fetch, 11 indices,
                                                status/data_date/last_updated per entry)
"""

from app.core.provider_policy import external_provider_allowed
import asyncio
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query

from app.core.config import settings as settings
from app.core.public_errors import FailureReason, public_provider_result
from app.data_providers.live_provider import (
    LiveAPIProvider,
    YFINANCE_AVAILABLE,
    _fetch_live_prices_batch,
    _fetch_fundamentals_single,
    _fund_from_cache,
    _store_fund,
)
from app.services.feature_registry import feature_dependency

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/live", tags=["Live Data"])


# ─── GET /live/quotes ─────────────────────────────────────────────────────────

@router.get(
    "/quotes",
    summary="Batch live price quotes",
    dependencies=[Depends(feature_dependency("market_data"))],
)
async def get_live_quotes(
    tickers: str = Query(
        ...,
        description="Comma-separated ticker symbols, e.g. TCS.NS,INFY.NS,RELIANCE.NS",
        example="TCS.NS,INFY.NS",
    ),
) -> dict:
    """
    Returns the most recent closing price for each requested ticker.

    - Prices are fetched via yfinance (Yahoo Finance) and cached for 60 seconds.
    - Tickers not found on Yahoo Finance will be absent from the result.
    - If yfinance is not installed the endpoint returns an empty prices dict
      with a note explaining why.

    Use this to enrich watchlist items or show a live price strip without
    reloading the entire portfolio.
    """
    if not external_provider_allowed():
        raise HTTPException(
            status_code=503,
            detail="No customer-facing external feed is approved. Use stored portfolio data.",
        )

    ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]
    if not ticker_list:
        raise HTTPException(status_code=400, detail="No valid tickers provided.")
    if len(ticker_list) > 50:
        raise HTTPException(status_code=400, detail="Maximum 50 tickers per request.")

    if not YFINANCE_AVAILABLE:
        ticker_list = [t.strip().upper() for t in tickers.split(",") if t.strip()]
        return {
            "prices": {},
            "requested": ticker_list,
            "found": [],
            "missing": ticker_list,
            "note": "yfinance is not installed. Run `poetry add yfinance httpx` to enable live quotes.",
            "yfinance_available": False,
            "source": "yfinance",
            "timed_out": False,
            "status_by_ticker": {ticker: "provider_failed" for ticker in ticker_list},
            "price_timestamps": {},
        }

    # Run the blocking yf.download() call off the event loop with a hard timeout.
    # Without this, a slow or unresponsive Yahoo Finance connection can block the
    # entire backend for several minutes.
    try:
        prices = await asyncio.wait_for(
            asyncio.to_thread(_fetch_live_prices_batch, ticker_list),
            timeout=15.0,
        )
    except asyncio.TimeoutError:
        logger.warning("Live price fetch timed out after 15s for tickers: %s", ticker_list)
        prices = {}
        timed_out = True
    else:
        timed_out = False

    fetched_at = datetime.now(timezone.utc).isoformat()
    missing = [t for t in ticker_list if t not in prices]

    return {
        "prices": prices,
        "requested": ticker_list,
        "found": list(prices.keys()),
        "missing": missing,
        "yfinance_available": True,
        "source": "yfinance",
        "timed_out": timed_out,
        "status_by_ticker": {
            ticker: "live" if ticker in prices else ("provider_failed" if timed_out else "missing")
            for ticker in ticker_list
        },
        "price_timestamps": {
            ticker: fetched_at
            for ticker in prices
        },
    }


# ─── GET /live/fundamentals ───────────────────────────────────────────────────

@router.get(
    "/fundamentals",
    summary="Live fundamentals for a single ticker",
    dependencies=[Depends(feature_dependency("fundamentals"))],
)
async def get_live_fundamentals(
    ticker: str = Query(
        ...,
        description="Ticker symbol, e.g. TCS.NS",
        example="TCS.NS",
    ),
) -> dict:
    """
    Returns comprehensive fundamental data for a single ticker from Yahoo Finance.

    Includes: P/E, forward P/E, P/B, EV/EBITDA, PEG, market cap, dividend yield,
    ROE, ROA, operating margin, profit margin, revenue growth, earnings growth,
    debt/equity, sector, industry.

    Results are cached for 4 hours. The `from_cache` flag indicates whether this
    response was served from cache.

    If Yahoo Finance returns an empty or invalid response, a 404 is raised.
    No mock fallback is used — callers receive an explicit error rather than
    silently receiving fabricated data.
    """
    if not external_provider_allowed():
        raise HTTPException(
            status_code=503,
            detail="No customer-facing external feed is approved. Use stored portfolio data.",
        )

    t = ticker.strip().upper()
    if not t:
        raise HTTPException(status_code=400, detail="Ticker must not be empty.")

    # Check 4-hour cache first
    cached = _fund_from_cache(t)
    if cached:
        return {"ticker": t, **public_provider_result(cached), "from_cache": True}

    if not YFINANCE_AVAILABLE:
        return {
            "ticker": t,
            "note": "yfinance is not installed. Run `poetry add yfinance httpx` to enable live fundamentals.",
            "yfinance_available": False,
            "source": "unavailable",
        }

    try:
        data = await asyncio.wait_for(
            asyncio.to_thread(_fetch_fundamentals_single, t),
            timeout=20.0,
        )
    except asyncio.TimeoutError:
        logger.warning("Fundamentals fetch timed out after 20s for ticker: %s", t)
        raise HTTPException(
            status_code=504,
            detail=f"Fundamentals fetch timed out for '{t}'. Yahoo Finance may be slow or rate-limiting.",
        )

    if data and data.get("source") != "yfinance_error":
        _store_fund(t, data)
        return {"ticker": t, **public_provider_result(data), "from_cache": False}

    raise HTTPException(
        status_code=404,
        detail=f"Could not fetch fundamentals for '{t}'. "
               f"The ticker may not exist on Yahoo Finance or the request was rate-limited.",
    )


# ─── GET /live/indices ────────────────────────────────────────────────────────

# Canonical index definitions: symbol → display label
_INDICES: list[tuple[str, str]] = [
    ("^NSEI",  "NIFTY 50"),
    ("^BSESN", "SENSEX"),
]


def _fetch_indices_sync() -> dict:
    """
    Synchronous worker that downloads NIFTY 50 and SENSEX from yfinance.
    Called via asyncio.to_thread() so the event loop is never blocked.
    """
    import yfinance as yf
    import pandas as pd

    label_map = {sym: label for sym, label in _INDICES}

    def _series_for_sym(sym: str, close_df) -> list:
        if close_df is None:
            raise ValueError("no close data in batch")
        if isinstance(close_df, pd.Series):
            return list(close_df.dropna().values)
        if sym in close_df.columns:
            return list(close_df[sym].dropna().values)
        raise ValueError(f"{sym} not found in batch close_df columns")

    def _parse_entry(sym: str, series: list) -> dict:
        if not series:
            raise ValueError("empty price series")
        current    = float(series[-1])
        prev       = float(series[-2]) if len(series) >= 2 else current
        change     = current - prev
        change_pct = (change / prev * 100) if prev else 0.0
        return {
            "symbol": sym, "name": label_map[sym], "unavailable": False,
            "value":      round(current, 2),
            "change":     round(change, 2),
            "change_pct": round(change_pct, 2),
        }

    def _fetch_single(sym: str) -> dict:
        try:
            raw   = yf.download(sym, period="5d", interval="1d",
                                 progress=False, auto_adjust=True)
            if raw.empty:
                raise ValueError("empty result")
            close = raw.get("Close")
            if close is None:
                raise ValueError("no Close column")
            series = (list(close.dropna().values)
                      if isinstance(close, pd.Series)
                      else list(close.iloc[:, 0].dropna().values))
            return _parse_entry(sym, series)
        except Exception as exc:
            logger.warning("Individual index fetch failed for %s: %s", sym, exc)
            return {"symbol": sym, "name": label_map[sym], "unavailable": True,
                    "reason": FailureReason.PROVIDER_FAILED.value}

    symbols      = [sym for sym, _ in _INDICES]
    indices_out: list = []
    batch_ok     = False

    try:
        raw      = yf.download(symbols, period="5d", interval="1d",
                               progress=False, auto_adjust=True, threads=True)
        close_df = raw.get("Close") if not raw.empty else None

        for sym in symbols:
            try:
                series = _series_for_sym(sym, close_df)
                indices_out.append(_parse_entry(sym, series))
            except Exception as exc:
                logger.warning("Batch parse failed for %s (%s) — retrying", sym, exc)
                indices_out.append(None)

        batch_ok = True
    except Exception as exc:
        logger.warning("Index batch download failed (%s) — per-symbol fallback", exc)
        indices_out = [None] * len(symbols)

    for i, (sym, entry) in enumerate(zip(symbols, indices_out)):
        if entry is None:
            indices_out[i] = _fetch_single(sym)

    n_ok = sum(1 for e in indices_out if not e.get("unavailable"))
    logger.info("Index fetch complete: %d/%d available (batch=%s)", n_ok, len(symbols), batch_ok)
    return {
        "indices":          indices_out,
        "live_api_enabled": True,
        "yfinance_available": True,
        "source":           "yfinance",
        "batch_ok":         batch_ok,
        "available_count":  n_ok,
    }


@router.get(
    "/indices",
    summary="[DEPRECATED] Live NIFTY 50 and SENSEX prices with change",
    deprecated=True,
    dependencies=[Depends(feature_dependency("market_data"))],
)
async def get_live_indices() -> dict:
    """
    .. deprecated::
        **This endpoint is deprecated and no longer called by any frontend UI path.**

        Root causes that led to deprecation (2026-04-12):
          - Uses ``LiveAPIProvider`` internally, which opens a SQLite DB session
            and causes ``OperationalError('unable to open database file')`` under load.
          - Uses ``yf.download()`` batch fetch, which hits thread-startup failures
            (``getaddrinfo() thread failed to start``) when the market is closed
            or data is thin.
          - Only returned NIFTY 50 + SENSEX (2 indices); the market page needs 3+.

        **Replacement:** ``GET /api/v1/market/overview``
          - DB-free; uses per-symbol ``yf.Ticker(sym).history()`` with per-symbol
            timeout guards.
          - Returns all 11 indices concurrently via a single ``ThreadPoolExecutor``.
          - Has a 2-minute server-side cache; safe to poll at 120s intervals.
          - Exposes ``status`` (``live`` | ``last_close`` | ``unavailable``),
            ``data_date``, and ``last_updated`` per index.

        The code below is retained for reference only. Do not re-enable this route
        in production UI flows.

    Returns the most recent closing price and absolute / percentage change for
    NIFTY 50 (^NSEI) and SENSEX (^BSESN) from Yahoo Finance.
    """
    if not external_provider_allowed():
        return {
            "indices": [
                {"symbol": sym, "name": label, "unavailable": True,
                 "reason": "live_api_disabled"}
                for sym, label in _INDICES
            ],
            "live_api_enabled": False,
            "yfinance_available": YFINANCE_AVAILABLE,
            "source": "none",
        }

    if not YFINANCE_AVAILABLE:
        return {
            "indices": [
                {"symbol": sym, "name": label, "unavailable": True,
                 "reason": "yfinance_not_installed"}
                for sym, label in _INDICES
            ],
            "live_api_enabled": True,
            "yfinance_available": False,
            "source": "none",
        }

    # Run all yf.download() calls in a thread — they are blocking I/O and must
    # not run on the asyncio event loop.
    return await asyncio.to_thread(_fetch_indices_sync)


# ─── GET /live/status ─────────────────────────────────────────────────────────

@router.get(
    "/status",
    summary="Live data provider status and cache health",
    dependencies=[Depends(feature_dependency("market_data"))],
)
async def get_live_status() -> dict:
    """
    Returns:
    - Whether the live API feature flag is enabled
    - Whether yfinance is installed and available
    - Current in-process price and fundamentals cache sizes and entries
    - TTL configuration

    Use this endpoint in the /debug page to inspect provider health without
    triggering any new data fetches.
    """
    if not external_provider_allowed():
        return {'live_api_enabled':False,'provider':'external','available':False,'cache':None,
                'note':'No approved customer-facing external feed is enabled.'}
    base = {
        "live_api_enabled": external_provider_allowed(),
        "yfinance_available": YFINANCE_AVAILABLE,
        "provider": "yfinance (Yahoo Finance)",
        "note": (
            "Install yfinance to enable live data: `poetry add yfinance httpx`"
            if not YFINANCE_AVAILABLE
            else None
        ),
    }

    if not external_provider_allowed():
        return {**base, "cache": None}

    cache = LiveAPIProvider.cache_status()
    return {**base, "cache": cache}
