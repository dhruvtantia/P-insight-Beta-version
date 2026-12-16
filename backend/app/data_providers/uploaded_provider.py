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

from app.schemas.portfolio import HoldingBase, ObservedHolding
from app.services.computation_cache import PortfolioComputationScope

logger = logging.getLogger(__name__)


def history_source(rows):
    """Label for stored history: only real stored feeds count as usable by analytics."""
    sources = {o.source for o in rows if o.value is not None}
    if "local_fixture" in sources:
        return "local_fixture"
    return "personal_feed" if "personal_feed" in sources else "unavailable"


def holding_price_status(quality):
    """Analytics trust 'live' prices; a stored personal-feed close is that."""
    return "live" if quality == "available" else quality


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

        from datetime import datetime, timezone
        from app.market_data.storage import price_for, current_observations
        now=datetime.now(timezone.utc)
        observations=current_observations(self._db,active,kind='price')
        grouped={}
        for observation in observations:
            grouped.setdefault(observation.ticker,[]).append(observation)
        prices={h.ticker:price_for(self._db,active,h,now=now,observations=grouped.get(h.ticker,[])) for h in visible_holdings}
        return [
            ObservedHolding(
                ticker=h.ticker,
                name=h.name,
                quantity=h.quantity,
                average_cost=h.average_cost,
                current_price=prices[h.ticker].value,
                price_observation=prices[h.ticker],
                sector=h.sector,
                industry=getattr(h, "industry", None),
                asset_class=h.asset_class or "Equity",
                currency=h.currency,
                purchase_date=getattr(h, "purchase_date", None),
                notes=getattr(h, "notes", None),
                data_source=('unavailable' if prices[h.ticker].value is None else
                             'uploaded' if prices[h.ticker].source=='uploaded' else 'synthetic'),
                price_status=holding_price_status(prices[h.ticker].quality),
                price_source=prices[h.ticker].source,
                price_timestamp=prices[h.ticker].as_of,
                price_failure_reason=getattr(h, "price_failure_reason", None),
                sector_status=getattr(h, "sector_status", None),
                fundamentals_status=getattr(h, "fundamentals_status", None),
                enrichment_status=getattr(h, "enrichment_status", None),
            )
            for h in visible_holdings
        ]

    def _observations(self,kind,ticker):
        from app.models.portfolio import Portfolio
        from app.market_data.storage import current_observations
        if self._db is None:
            return []
        query=self._db.query(Portfolio)
        if self._user_id is not None:
            query=query.filter(Portfolio.user_id==self._user_id)
        query=query.filter(Portfolio.id==self._portfolio_id) if self._portfolio_id is not None else query.filter(Portfolio.is_active.is_(True))
        portfolio=query.with_for_update(read=True).populate_existing().first()
        return [o for o in current_observations(self._db,portfolio,kind=kind) if o.ticker==ticker]

    async def get_price_history(self,ticker,period='1y',interval='1d'):
        rows=self._observations('history',ticker)
        return {'ticker':ticker,'period':period,'interval':interval,
            'data':[{'date':o.as_of.date().isoformat(),'close':o.value} for o in rows if o.value is not None],
            'source':history_source(rows),
            'note':'Stored normalized observations only; synthetic observations are not market data.'}

    async def get_fundamentals(self,ticker):
        rows=self._observations('fundamentals',ticker)
        point=rows[-1] if rows else None
        return {'ticker':ticker,'pe_ratio':point.value if point else None,
            'source':point.source if point and point.value is not None else 'unavailable',
            'currency':point.currency if point else None,'as_of':point.as_of.isoformat() if point and point.as_of else None,
            'quality':point.quality if point else 'missing','unit':'multiple'}

    async def get_news(self,tickers,event_type=None): return []
    async def get_events(self,tickers,event_type=None): return []
    async def get_peers(self,ticker):
        rows=self._observations('peers',ticker)
        return rows[-1].value if rows and rows[-1].value is not None else []
    async def get_peer_discovery(self,ticker):
        peers=await self.get_peers(ticker)
        return {'tickers':peers,'peer_source':'normalized_observations','peer_source_label':'Stored provider observations',
            'peer_discovery_status':'found' if peers else 'not_found','peer_universe_static':False,
            'peer_discovery_reason':'No external peer lookup runs in an uploaded portfolio request.'}
