"""
File Upload Data Provider
---------------------------
Legacy parser and market-data proxy for uploaded Excel/CSV files.

Uploaded portfolio display now reads from the database through
UploadedPortfolioProvider. This provider's in-memory holdings list remains only
for legacy parser compatibility and should not be treated as product state.

Fundamentals & Peers:
  - Proxied to yfinance (via live_provider helpers) so that uploaded portfolios
    get real fundamentals data without requiring the user to switch to live mode.
  - Bare tickers (e.g. "TCS" from Zerodha CSVs) are resolved to ".NS"/".BO"
    automatically by live_provider._resolve_ticker_variants().
  - Price history is also proxied to yfinance when available.
  - All proxy calls return an explicit unavailable state (never raise) if yfinance
    is not installed or the network is unavailable.
"""

from app.core.provider_policy import external_provider_allowed
import logging
from app.core.config import settings
from app.core.public_errors import FailureReason, public_provider_result
from pathlib import Path
from typing import Optional
import pandas as pd

from app.data_providers.base import BaseDataProvider
from app.schemas.portfolio import HoldingBase

logger = logging.getLogger(__name__)

# Legacy in-memory cache. UploadedPortfolioProvider is the canonical read path.
_uploaded_holdings: list[HoldingBase] = []


class FileDataProvider(BaseDataProvider):

    @property
    def mode_name(self) -> str:
        return "uploaded"

    @property
    def is_available(self) -> bool:
        return True  # Always available; returns empty if nothing uploaded yet

    async def get_holdings(self) -> list[HoldingBase]:
        return _uploaded_holdings

    @classmethod
    def load_from_file(cls, filepath: str) -> list[HoldingBase]:
        """
        Parse a CSV or Excel file and populate the legacy in-memory list.

        New upload paths should persist parsed holdings to the database and read
        them back through UploadedPortfolioProvider.

        Required columns: ticker, name, quantity, average_cost
        Optional columns: current_price, sector, asset_class, currency
        """
        path = Path(filepath)
        if not path.exists():
            raise FileNotFoundError(f"Uploaded file not found: {filepath}")

        if path.suffix.lower() == ".csv":
            df = pd.read_csv(filepath)
        elif path.suffix.lower() in {".xlsx", ".xls"}:
            df = pd.read_excel(filepath)
        else:
            raise ValueError(f"Unsupported file type: {path.suffix}")

        # Normalise column names
        df.columns = df.columns.str.lower().str.strip().str.replace(" ", "_")

        required = {"ticker", "name", "quantity", "average_cost"}
        missing = required - set(df.columns)
        if missing:
            raise ValueError(
                f"Missing required columns: {missing}. "
                f"File has: {list(df.columns)}"
            )

        global _uploaded_holdings
        _uploaded_holdings = []

        for _, row in df.iterrows():
            _uploaded_holdings.append(
                HoldingBase(
                    ticker=str(row["ticker"]).strip().upper(),
                    name=str(row["name"]).strip(),
                    quantity=float(row["quantity"]),
                    average_cost=float(row["average_cost"]),
                    current_price=(
                        float(row["current_price"])
                        if "current_price" in row and pd.notna(row["current_price"])
                        else None
                    ),
                    price_status=(
                        "uploaded_current_price"
                        if "current_price" in row and pd.notna(row["current_price"])
                        else "unknown"
                    ),
                    price_source=(
                        "uploaded_csv"
                        if "current_price" in row and pd.notna(row["current_price"])
                        else None
                    ),
                    sector=str(row.get("sector", "Unknown")).strip()
                    if "sector" in row
                    else None,
                )
            )

        return _uploaded_holdings

    async def get_price_history(
        self, ticker: str, period: str = "1y", interval: str = "1d"
    ) -> dict:
        """
        Proxy to yfinance when available, trying exchange-suffix variants for
        bare Indian equity tickers.  Returns an explicit unavailable response
        (never raises) if yfinance is not installed or the fetch fails.
        """
        if not external_provider_allowed():
            return {"ticker": ticker, "period": period, "interval": interval,
                    "data": [], "source": "unavailable",
                    "note": FailureReason.MARKET_DISABLED.value}
        try:
            from app.data_providers.live_provider import (
                YFINANCE_AVAILABLE,
                _resolve_ticker_variants,
            )
            if not YFINANCE_AVAILABLE:
                raise ImportError("yfinance not installed")

            import yfinance as yf

            for variant in _resolve_ticker_variants(ticker):
                try:
                    data = yf.Ticker(variant).history(
                        period=period, interval=interval, auto_adjust=True
                    )
                    if data.empty:
                        continue
                    records = [
                        {
                            "date":   str(dt.date()),
                            "open":   round(float(row["Open"]),  2),
                            "high":   round(float(row["High"]),  2),
                            "low":    round(float(row["Low"]),   2),
                            "close":  round(float(row["Close"]), 2),
                            "volume": int(row.get("Volume", 0)),
                        }
                        for dt, row in data.iterrows()
                    ]
                    return {
                        "ticker":   ticker,
                        "period":   period,
                        "interval": interval,
                        "data":     records,
                        "source":   "yfinance",
                    }
                except Exception as exc:
                    logger.debug("Price history attempt failed for %s: %s", variant, exc)
        except Exception as exc:
            logger.debug("Price history proxy failed for %s: %s", ticker, exc)

        return {
            "ticker":   ticker,
            "period":   period,
            "interval": interval,
            "data":     [],
            "source":   "unavailable",
            "note":     "Price history unavailable. Install yfinance or switch to Live mode.",
        }

    async def get_fundamentals(self, ticker: str) -> dict:
        """
        Proxy to yfinance when available so that uploaded portfolios display real
        fundamentals data.  Tries ".NS" / ".BO" variants for bare tickers.
        Returns explicit unavailable state (never raises) if yfinance fails.
        """
        if not external_provider_allowed():
            return {"ticker": ticker, "source": "unavailable",
                    "error": FailureReason.MARKET_DISABLED.value}
        try:
            from app.data_providers.live_provider import (
                YFINANCE_AVAILABLE,
                _fetch_fundamentals_single,
                _fund_from_cache,
                _store_fund,
                _resolve_ticker_variants,
            )

            if not YFINANCE_AVAILABLE:
                return {
                    "ticker": ticker,
                    "source": "unavailable",
                    "error":  "yfinance not installed — install it to see fundamentals",
                }

            # Check in-process cache first (shared with LiveAPIProvider)
            for variant in _resolve_ticker_variants(ticker):
                cached = _fund_from_cache(variant)
                if cached:
                    return {"ticker": ticker, **public_provider_result(cached), "from_cache": True}

            # Fetch from yfinance (handles variant resolution internally)
            data = _fetch_fundamentals_single(ticker)
            if not data:
                return {
                    "ticker": ticker,
                    "source": "unavailable",
                    "error":  "yfinance returned no data for this ticker",
                }

            # Persist to shared cache
            resolved = data.get("resolved_ticker", ticker)
            _store_fund(resolved, data)
            if resolved != ticker:
                _store_fund(ticker, data)

            return {"ticker": ticker, **public_provider_result(data)}

        except Exception as exc:
            logger.warning("Fundamentals proxy failed for %s: %s", ticker, exc)
            return {
                "ticker": ticker,
                "source": "unavailable",
                "error":  FailureReason.PROVIDER_FAILED.value,
            }

    async def get_news(self, tickers: list[str], event_type: Optional[str] = None) -> list[dict]:
        """
        Returns real news from NewsAPI when NEWS_API_KEY is configured.
        Returns empty list otherwise — never returns fake articles.
        """
        if external_provider_allowed() and settings.NEWS_API_KEY:
            from app.data_providers.live_provider import _fetch_newsapi_articles
            return _fetch_newsapi_articles(tickers, event_type)
        return []

    async def get_peers(self, ticker: str) -> list[str]:
        discovery = await self.get_peer_discovery(ticker)
        return discovery["tickers"]

    async def get_peer_discovery(self, ticker: str) -> dict:
        """
        Return peer list plus provenance from the shared static peer map.

        Uploaded mode intentionally does not call external peer discovery here;
        fundamentals are still proxied to yfinance/FMP where available.
        Resolves bare tickers (e.g. "TCS" → "TCS.NS") automatically.
        """
        try:
            from app.data_providers.live_provider import _PEER_MAP, _resolve_ticker_variants
            if ticker in _PEER_MAP:
                return {
                    "tickers": _PEER_MAP[ticker],
                    "peer_source": "static_curated_map",
                    "peer_source_label": "Static curated peer map",
                    "peer_discovery_status": "found",
                    "peer_discovery_reason": "Ticker matched the curated peer map.",
                    "peer_universe_static": True,
                }
            for variant in _resolve_ticker_variants(ticker):
                if variant in _PEER_MAP:
                    return {
                        "tickers": _PEER_MAP[variant],
                        "peer_source": "static_curated_map",
                        "peer_source_label": "Static curated peer map",
                        "peer_discovery_status": "found",
                        "peer_discovery_reason": f"Ticker resolved to {variant} in the curated peer map.",
                        "peer_universe_static": True,
                    }
        except Exception as exc:
            logger.debug("Peer lookup failed for %s: %s", ticker, exc)
            return {
                "tickers": [],
                "peer_source": "none",
                "peer_source_label": "No peer universe found",
                "peer_discovery_status": "error",
                "peer_discovery_reason": FailureReason.PEERS_FAILED.value,
                "peer_universe_static": False,
            }
        return {
            "tickers": [],
            "peer_source": "none",
            "peer_source_label": "No peer universe found",
            "peer_discovery_status": "not_found",
            "peer_discovery_reason": "No curated peer-map match for this ticker in uploaded mode.",
            "peer_universe_static": False,
        }


# ─── Boot-time restore helper ─────────────────────────────────────────────────

def _restore_from_db_holdings(db_holdings: list) -> None:
    """
    Populate the legacy in-memory list from ORM Holding objects.

    Kept only for compatibility with older tests/tools. Application startup no
    longer uses this path because uploaded mode is DB-backed.
    """
    global _uploaded_holdings
    _uploaded_holdings = []
    for h in db_holdings:
        _uploaded_holdings.append(
            HoldingBase(
                ticker=h.ticker,
                name=h.name,
                quantity=h.quantity,
                average_cost=h.average_cost,
                current_price=h.current_price,
                sector=h.sector,
                industry=getattr(h, "industry", None),
                asset_class=h.asset_class or "Equity",
                currency=h.currency or "INR",
                data_source="uploaded",
                price_status=getattr(h, "price_status", None),
                price_source=getattr(h, "price_source", None),
                price_timestamp=getattr(h, "price_timestamp", None),
                price_failure_reason=getattr(h, "price_failure_reason", None),
                # Enrichment provenance (Phase 3 fields — None on older DB rows)
                sector_status=getattr(h, "sector_status", None),
                fundamentals_status=getattr(h, "fundamentals_status", None),
                enrichment_status=getattr(h, "enrichment_status", None),
            )
        )
