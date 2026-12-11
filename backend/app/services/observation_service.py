"""Owner/revision-scoped normalized observation reads."""
from app.market_data.storage import current_observations
from app.repositories.portfolio_repository import PortfolioRepository
from pydantic import BaseModel
from app.market_data.contracts import Observation


class ObservationPage(BaseModel):
    portfolio_id: int
    revision_id: int | None
    total: int
    observations: list[Observation]


def read_observations(db, *, user_id, portfolio_id, kind=None, offset=0, limit=200):
    portfolio = PortfolioRepository(db, user_id=user_id).get_by_id(portfolio_id)
    if portfolio is None:
        return None
    rows = current_observations(db, portfolio, kind=kind)
    # An uploaded observation and provider attempt are both retained. Clients
    # can inspect attempts, while valuation applies the explicit trust policy.
    return ObservationPage(
        portfolio_id=portfolio.id,
        revision_id=portfolio.active_revision_id,
        total=len(rows),
        observations=rows[offset : offset + limit],
    )
