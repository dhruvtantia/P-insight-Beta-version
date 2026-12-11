"""Owner/revision-scoped normalized observation reads."""
from app.market_data.storage import current_observations
from pydantic import BaseModel
from app.market_data.contracts import Observation
from app.models.portfolio import Portfolio
from app.services.import_lock import lock_read_owner
from app.core.errors import PublicServiceError
from sqlalchemy import select
from sqlalchemy.exc import OperationalError


class ObservationPage(BaseModel):
    portfolio_id: int
    revision_id: int | None
    total: int
    observations: list[Observation]


def read_observations(db, *, user_id, portfolio_id, kind=None, offset=0, limit=200):
    try:
        return _read_page(
            db, user_id=user_id, portfolio_id=portfolio_id, kind=kind, offset=offset, limit=limit
        )
    except OperationalError as error:
        if getattr(error.orig, "pgcode", None) in ("55P03", "57014"):
            raise PublicServiceError(
                503, "Portfolio is busy. Retry the read.", headers={"Retry-After": "1"}
            ) from None
        raise


def _read_page(db, *, user_id, portfolio_id, kind, offset, limit):
    lock_read_owner(db, user_id=user_id)
    portfolio = db.scalar(
        select(Portfolio)
        .where(
            Portfolio.id == portfolio_id,
            Portfolio.user_id == user_id if user_id is not None else Portfolio.user_id.is_(None),
        )
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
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
