"""
Portfolio API Endpoints
------------------------
Handles portfolio data retrieval and file uploads.
All routes use the data provider pattern via dependency injection.
"""

from fastapi import APIRouter, Depends, UploadFile, File, Form, Query
from typing import Annotated

from app.core.dependencies import DbSession, DataProvider, CurrentUserId
from app.services.portfolio_service import PortfolioService
from app.services.feature_registry import feature_dependency
from app.services.upload_file_utils import (
    UploadServiceError, read_bounded_upload,
)
from app.schemas.portfolio import (
    PortfolioSummary,
    HoldingEnriched,
    SectorAllocation,
    PortfolioFullResponse,
    UploadResponse,
)

router = APIRouter(prefix="/portfolio", tags=["Portfolio"])


def read_selection(
    portfolio_id: int | None = Query(None, ge=1),
    revision_id: int | None = Query(None, ge=1),
    expected_read_token: str | None = Query(None, pattern=r'^[a-f0-9]{64}$'),
):
    return dict(portfolio_id=portfolio_id, revision_id=revision_id, expected_read_token=expected_read_token)


ReadSelection = Annotated[dict, Depends(read_selection)]

@router.get(
    "/full",
    response_model=PortfolioFullResponse,
    summary="Get bundled portfolio intelligence",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_portfolio_full(db: DbSession, provider: DataProvider, selection: ReadSelection, user_id: CurrentUserId = None):
    """
    Bundled endpoint — returns holdings (with pre-computed metrics), summary,
    and sector allocation in a single response.

    Holdings include market_value, pnl, pnl_pct, and weight, removing the need
    for client-side recomputation.

    Replaces three separate calls to /portfolio/, /portfolio/summary, and
    /portfolio/sectors.  Old endpoints remain available for backward compatibility.
    """
    service = PortfolioService(db, provider, user_id=user_id, **selection)
    return await service.get_full()


@router.get(
    "/",
    response_model=list[HoldingEnriched],
    summary="Get all holdings",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_holdings(db: DbSession, provider: DataProvider, selection: ReadSelection, user_id: CurrentUserId = None):
    """Return all portfolio holdings from the active data source."""
    service = PortfolioService(db, provider, user_id=user_id, **selection)
    return await service.get_holdings()


@router.get(
    "/summary",
    response_model=PortfolioSummary,
    summary="Get portfolio KPI summary",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_summary(db: DbSession, provider: DataProvider, selection: ReadSelection, user_id: CurrentUserId = None):
    """Return high-level portfolio metrics: total value, P&L, sector concentration."""
    service = PortfolioService(db, provider, user_id=user_id, **selection)
    return await service.get_summary()


@router.get(
    "/sectors",
    response_model=list[SectorAllocation],
    summary="Get sector allocation",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_sector_allocation(db: DbSession, provider: DataProvider, selection: ReadSelection, user_id: CurrentUserId = None):
    """Return portfolio allocation broken down by sector."""
    service = PortfolioService(db, provider, user_id=user_id, **selection)
    return await service.get_sector_allocation()


@router.post(
    "/upload",
    response_model=UploadResponse,
    summary="Upload portfolio file",
    dependencies=[
        Depends(feature_dependency("portfolio_core")),
        Depends(feature_dependency("upload_import")),
    ],
)
async def upload_portfolio(
    db: DbSession, user_id: CurrentUserId, file: UploadFile = File(...),
    column_mapping: str | None = Form(None), source_digest: str | None = Form(None),
    import_command_id: str | None = Form(None),
):
    """
    Upload an Excel (.xlsx) or CSV (.csv) portfolio file.

    Required columns: ticker, quantity, average_cost
    Optional columns: name, current_price, sector

    After upload, switch Data Mode to 'uploaded' to use this data.
    """
    from app.services.import_command_service import execute_import
    from app.core.errors import PublicServiceError
    try:
        result = await execute_import(
            filename=file.filename, content=await read_bounded_upload(file),
            column_mapping=column_mapping, user_id=user_id, source_digest=source_digest,
            import_command_id=import_command_id,
        )
    except UploadServiceError as error:
        raise PublicServiceError(status_code=error.status_code, detail=error.detail) from None
    response = result.response
    accepted = response.rows_valid + response.rows_valid_with_warning
    return UploadResponse(
        success=True, filename=response.filename, holdings_parsed=accepted,
        message=f"Successfully parsed {accepted} holdings. Switch to 'Uploaded' mode to view.",
    )
