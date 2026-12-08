"""
DB-backed uploaded portfolio provider.

Uploaded mode should read the active portfolio from durable storage. The
in-memory FileDataProvider remains as a legacy upload parser/helper, but it is
not the source of truth for portfolio display.
"""

import logging
from typing import Optional

from sqlalchemy.orm import Session

from app.data_providers.base import BaseDataProvider
from app.data_providers.file_provider import FileDataProvider
from app.schemas.portfolio import HoldingBase
from app.services.computation_cache import PortfolioComputationScope

logger = logging.getLogger(__name__)


class UploadedPortfolioProvider(BaseDataProvider):
    """Read DB-stored holdings for a selected or active uploaded portfolio."""

    def __init__(
        self,
        db: Optional[Session] = None,
        portfolio_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ):
        self._db = db
        self._portfolio_id = portfolio_id
        # Tenancy scope. None → legacy global active portfolio (AUTH_ENABLED off).
        self._user_id = user_id
        self._market_proxy = FileDataProvider()
        self._computation_scope = None

    @property
    def computation_cache_scope(self) -> PortfolioComputationScope | None:
        return self._computation_scope

    @property
    def mode_name(self) -> str:
        return "uploaded"

    @property
    def is_available(self) -> bool:
        return True

    async def get_holdings(self) -> list[HoldingBase]:
        self._computation_scope = None
        if self._db is None:
            logger.error("UploadedPortfolioProvider.get_holdings() called without a db session")
            raise RuntimeError("UploadedPortfolioProvider requires a database session")

        from app.models.portfolio import Holding, Portfolio

        query = self._db.query(Portfolio)
        if self._user_id is not None:
            query = query.filter(Portfolio.user_id == self._user_id)
        if self._portfolio_id is not None:
            active = query.filter(Portfolio.id == self._portfolio_id).with_for_update(read=True).populate_existing().first()
        else:
            active = query.filter(Portfolio.is_active.is_(True)).with_for_update(read=True).populate_existing().first()
        if active is None:
            return []

        from app.services.revision_service import verify_active_projection

        visible_holdings = self._db.query(Holding).filter(Holding.portfolio_id == active.id).all()
        verify_active_projection(self._db, active, visible_holdings)
        self._computation_scope = PortfolioComputationScope.from_portfolio(self._user_id, active)

        return [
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
                purchase_date=getattr(h, "purchase_date", None),
                notes=getattr(h, "notes", None),
                data_source=(
                    "unavailable" if h.current_price is None
                    else "live" if h.price_status == "live" and h.price_source == "yfinance"
                    else "uploaded" if h.price_source == "uploaded_csv"
                    else "broker" if h.price_source == "broker_reported"
                    else "db_only"
                ),
                price_status=getattr(h, "price_status", None) or (
                    "uploaded_current_price" if h.current_price is not None else "unknown"
                ),
                price_source=getattr(h, "price_source", None),
                price_timestamp=getattr(h, "price_timestamp", None),
                price_failure_reason=getattr(h, "price_failure_reason", None),
                sector_status=getattr(h, "sector_status", None),
                fundamentals_status=getattr(h, "fundamentals_status", None),
                enrichment_status=getattr(h, "enrichment_status", None),
            )
            for h in visible_holdings
        ]

    async def get_price_history(
        self,
        ticker: str,
        period: str = "1y",
        interval: str = "1d",
    ) -> dict:
        return await self._market_proxy.get_price_history(ticker, period, interval)

    async def get_fundamentals(self, ticker: str) -> dict:
        return await self._market_proxy.get_fundamentals(ticker)

    async def get_news(self, tickers: list[str], event_type: Optional[str] = None) -> list[dict]:
        return await self._market_proxy.get_news(tickers, event_type)

    async def get_events(self, tickers: list[str], event_type: Optional[str] = None) -> list[dict]:
        return await self._market_proxy.get_events(tickers, event_type)

    async def get_peers(self, ticker: str) -> list[str]:
        return await self._market_proxy.get_peers(ticker)

    async def get_peer_discovery(self, ticker: str) -> dict:
        return await self._market_proxy.get_peer_discovery(ticker)
