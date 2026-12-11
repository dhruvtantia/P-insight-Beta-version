"""Data-quality reads remain available when deferred history is disabled."""
from fastapi import APIRouter, Depends, HTTPException, Query
from app.core.dependencies import DbSession, CurrentUserId
from app.services.feature_registry import feature_dependency
from app.services.observation_service import ObservationPage, read_observations
from app.market_data.contracts import Kind

router = APIRouter(
    tags=["Data quality"], dependencies=[Depends(feature_dependency("portfolio_core"))]
)


@router.get("/portfolios/{portfolio_id}/observations", response_model=ObservationPage)
def observations(
    portfolio_id: int,
    db: DbSession,
    user_id: CurrentUserId,
    kind: Kind | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(200, ge=1, le=2000),
):
    result = read_observations(
        db, user_id=user_id, portfolio_id=portfolio_id, kind=kind, offset=offset, limit=limit
    )
    if result is None:
        raise HTTPException(404, "Portfolio not found")
    return result
