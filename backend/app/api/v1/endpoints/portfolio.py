"""
Portfolio API Endpoints
------------------------
Handles portfolio data retrieval and file uploads.
All routes use the data provider pattern via dependency injection.
"""

from fastapi import APIRouter, Depends, UploadFile, File, HTTPException

from app.core.public_errors import FailureReason
from app.core.dependencies import DbSession, DataProvider, CurrentUserId
from app.services.portfolio_service import PortfolioService
from app.services.feature_registry import feature_dependency
from app.services.upload_file_utils import (
    UploadServiceError, load_dataframe_from_upload, read_bounded_upload, reject_duplicate_holdings,
)
from app.schemas.portfolio import (
    PortfolioSummary,
    HoldingBase,
    SectorAllocation,
    PortfolioFullResponse,
    UploadResponse,
)

router = APIRouter(prefix="/portfolio", tags=["Portfolio"])

@router.get(
    "/full",
    response_model=PortfolioFullResponse,
    summary="Get bundled portfolio intelligence",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_portfolio_full(db: DbSession, provider: DataProvider, user_id: CurrentUserId = None):
    """
    Bundled endpoint — returns holdings (with pre-computed metrics), summary,
    and sector allocation in a single response.

    Holdings include market_value, pnl, pnl_pct, and weight, removing the need
    for client-side recomputation.

    Replaces three separate calls to /portfolio/, /portfolio/summary, and
    /portfolio/sectors.  Old endpoints remain available for backward compatibility.
    """
    service = PortfolioService(db, provider, user_id=user_id)
    return await service.get_full()


@router.get(
    "/",
    response_model=list[HoldingBase],
    summary="Get all holdings",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_holdings(db: DbSession, provider: DataProvider, user_id: CurrentUserId = None):
    """Return all portfolio holdings from the active data source."""
    service = PortfolioService(db, provider, user_id=user_id)
    return await service.get_holdings()


@router.get(
    "/summary",
    response_model=PortfolioSummary,
    summary="Get portfolio KPI summary",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_summary(db: DbSession, provider: DataProvider, user_id: CurrentUserId = None):
    """Return high-level portfolio metrics: total value, P&L, sector concentration."""
    service = PortfolioService(db, provider, user_id=user_id)
    return await service.get_summary()


@router.get(
    "/sectors",
    response_model=list[SectorAllocation],
    summary="Get sector allocation",
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)
async def get_sector_allocation(db: DbSession, provider: DataProvider, user_id: CurrentUserId = None):
    """Return portfolio allocation broken down by sector."""
    service = PortfolioService(db, provider, user_id=user_id)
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
async def upload_portfolio(db: DbSession, user_id: CurrentUserId, file: UploadFile = File(...)):
    """
    Upload an Excel (.xlsx) or CSV (.csv) portfolio file.

    Required columns: ticker, quantity, average_cost
    Optional columns: name, current_price, sector

    After upload, switch Data Mode to 'uploaded' to use this data.
    """
    try:
        content = await read_bounded_upload(file)
        df = load_dataframe_from_upload(file.filename, content)
        if df.empty:
            raise UploadServiceError(422, "The uploaded file is empty.")
        from app.ingestion.column_detector import detect_columns
        from app.ingestion.normalizer import normalize_to_holdings

        mapping = detect_columns(list(df.columns)).mapping
        holdings, _skipped = normalize_to_holdings(df, mapping)
        if not holdings:
            raise UploadServiceError(422, "No valid rows could be parsed.")
        reject_duplicate_holdings(holdings)
    except UploadServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    try:
        from app.services.portfolio_manager import PortfolioManagerService
        PortfolioManagerService(db, user_id=user_id).save_uploaded_portfolio(
            holdings, filename=file.filename or "upload", source_content=content,
        )
    except Exception:
        raise HTTPException(status_code=500, detail=FailureReason.SAVE_FAILED.value) from None

    return UploadResponse(
        success=True,
        filename=file.filename,
        holdings_parsed=len(holdings),
        message=f"Successfully parsed {len(holdings)} holdings. Switch to 'Uploaded' mode to view.",
    )
