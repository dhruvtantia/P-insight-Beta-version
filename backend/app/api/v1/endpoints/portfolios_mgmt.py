"""
Portfolio Management Endpoints
--------------------------------
CRUD for portfolios as first-class entities: list, activate, rename, delete, create.
Separate from portfolio.py which handles analytics/data-mode portfolio reads.

Routes:
  GET    /portfolios/                     list all portfolios + active_id
  GET    /portfolios/active               get active portfolio metadata
  GET    /portfolios/{id}                 get a specific portfolio metadata
  POST   /portfolios/                     create a manual portfolio
  POST   /portfolios/{id}/activate        set a portfolio as active
  POST   /portfolios/{id}/refresh         re-import holdings from a new file upload
  PATCH  /portfolios/{id}/rename          rename a portfolio
  DELETE /portfolios/{id}                 delete a portfolio
"""


from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile

from app.core.dependencies import DbSession, CurrentUserId
from app.services.portfolio_manager import PortfolioManagerService
from app.services.feature_registry import feature_dependency
from app.services.upload_file_utils import (
    UploadServiceError, load_dataframe_from_upload, parse_column_mapping, read_bounded_upload,
    validate_column_mapping,
    reject_duplicate_holdings,
)
from app.schemas.portfolio_mgmt import (
    PortfolioMeta,
    PortfolioListResponse,
    PortfolioRenameRequest,
    PortfolioCreateRequest,
    ActivateResponse,
    DeleteResponse,
    RefreshResponse,
)
from app.schemas.revision import ActiveRevisionResponse
from app.services.revision_service import RevisionService

router = APIRouter(
    prefix="/portfolios",
    tags=["Portfolios"],
    dependencies=[Depends(feature_dependency("portfolio_core"))],
)


# ─── List + get ───────────────────────────────────────────────────────────────

@router.get("/", response_model=PortfolioListResponse, summary="List all portfolios")
async def list_portfolios(db: DbSession, user_id: CurrentUserId = None) -> PortfolioListResponse:
    """Return all saved portfolios and indicate which is currently active."""
    svc = PortfolioManagerService(db, user_id=user_id)
    return svc.list_portfolios()


@router.get("/active", response_model=PortfolioMeta, summary="Get active portfolio")
async def get_active_portfolio(db: DbSession, user_id: CurrentUserId = None) -> PortfolioMeta:
    """Return metadata for the currently active portfolio."""
    svc = PortfolioManagerService(db, user_id=user_id)
    active = svc.get_active()
    if active is None:
        raise HTTPException(status_code=404, detail="No active portfolio found")
    return svc._to_meta(active)


@router.get("/{portfolio_id}", response_model=PortfolioMeta, summary="Get a portfolio")
async def get_portfolio(portfolio_id: int, db: DbSession, user_id: CurrentUserId = None) -> PortfolioMeta:
    svc = PortfolioManagerService(db, user_id=user_id)
    p   = svc.get_by_id(portfolio_id)
    if p is None:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found")
    return svc._to_meta(p)


@router.get(
    "/{portfolio_id}/revisions/active",
    response_model=ActiveRevisionResponse,
    summary="Read the active accepted portfolio revision",
)
async def get_active_revision(
    portfolio_id: int, db: DbSession, user_id: CurrentUserId = None,
) -> ActiveRevisionResponse:
    if user_id is None:
        raise HTTPException(status_code=401, detail="Authenticated owner required")
    service = RevisionService(db, user_id=user_id)
    revision = service.get_active(portfolio_id=portfolio_id)
    if revision is None:
        raise HTTPException(status_code=404, detail="Active revision not found")
    return ActiveRevisionResponse(
        portfolio_id=portfolio_id,
        revision_id=revision.id,
        number=revision.number,
        accepted_at=revision.accepted_at,
        holdings=[row.payload for row in service.holdings(
            portfolio_id=portfolio_id, revision_id=revision.id,
        )],
    )


# ─── Create ───────────────────────────────────────────────────────────────────

@router.post("/", response_model=PortfolioMeta, summary="Create a manual portfolio")
async def create_portfolio(body: PortfolioCreateRequest, db: DbSession, user_id: CurrentUserId = None) -> PortfolioMeta:
    """Create a new empty portfolio with a given name."""
    svc = PortfolioManagerService(db, user_id=user_id)
    p   = svc.create_manual(name=body.name, description=body.description)
    return svc._to_meta(p)


# ─── Activate ─────────────────────────────────────────────────────────────────

@router.post("/{portfolio_id}/activate", response_model=ActivateResponse, summary="Activate a portfolio")
async def activate_portfolio(portfolio_id: int, db: DbSession, user_id: CurrentUserId = None) -> ActivateResponse:
    """Set the specified portfolio as active, deactivating all others."""
    svc = PortfolioManagerService(db, user_id=user_id)
    try:
        return svc.activate(portfolio_id)
    except ValueError:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found") from None


# ─── Refresh (re-import) ──────────────────────────────────────────────────────

@router.post(
    "/{portfolio_id}/refresh",
    response_model=RefreshResponse,
    summary="Re-import holdings into an existing portfolio",
    dependencies=[Depends(feature_dependency("upload_import"))],
)
async def refresh_portfolio(
    portfolio_id: int,
    db: DbSession,
    user_id: CurrentUserId = None,
    file: UploadFile = File(...),
    column_mapping: str = Form(..., description="JSON: canonical_field → original_column_name"),
) -> RefreshResponse:
    """
    Re-import a new CSV/Excel file into an existing uploaded portfolio.

    This preserves history by creating a pre- and post-refresh snapshot,
    then replaces all holdings with the new file's data.

    Architecture note: this is the same as /upload/confirm but targets an
    existing portfolio rather than creating a new one — designed to support
    future broker-sync refresh flows.
    """
    try:
        col_map = parse_column_mapping(column_mapping)
        content = await read_bounded_upload(file)
        df = load_dataframe_from_upload(file.filename, content)
        validate_column_mapping(col_map, list(df.columns))
    except UploadServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail)

    if df.empty:
        raise HTTPException(status_code=422, detail="The file has no data rows.")

    from app.ingestion.normalizer import normalize_to_holdings
    holdings, skipped = normalize_to_holdings(df, col_map)
    if not holdings:
        raise HTTPException(status_code=422, detail="No valid rows could be parsed.")
    try:
        reject_duplicate_holdings(holdings)
    except UploadServiceError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from None

    filename = file.filename or "upload"
    svc = PortfolioManagerService(db, user_id=user_id)

    try:
        p, pre_snap_id, post_snap_id = svc.refresh_portfolio(
            portfolio_id, holdings, filename, source_content=content,
        )
    except ValueError:
        raise HTTPException(status_code=400, detail="Portfolio refresh unavailable. Check the portfolio and file.") from None

    return RefreshResponse(
        success=True,
        portfolio_id=p.id,
        filename=filename,
        holdings_parsed=len(holdings),
        rows_skipped=len(skipped),
        pre_refresh_snapshot_id=pre_snap_id,
        post_refresh_snapshot_id=post_snap_id,
        message=(
            f"Refreshed {len(holdings)} holding(s) from '{filename}'. "
            + (f"{len(skipped)} row(s) skipped." if skipped else "All rows imported.")
        ),
    )


# ─── Rename / Delete ──────────────────────────────────────────────────────────

@router.patch("/{portfolio_id}/rename", response_model=PortfolioMeta, summary="Rename a portfolio")
async def rename_portfolio(
    portfolio_id: int, body: PortfolioRenameRequest, db: DbSession, user_id: CurrentUserId = None
) -> PortfolioMeta:
    svc  = PortfolioManagerService(db, user_id=user_id)
    meta = svc.rename(portfolio_id, body.name)
    if meta is None:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found")
    return meta


@router.delete("/{portfolio_id}", response_model=DeleteResponse, summary="Delete a portfolio")
async def delete_portfolio(portfolio_id: int, db: DbSession, user_id: CurrentUserId = None) -> DeleteResponse:
    svc = PortfolioManagerService(db, user_id=user_id)
    result = svc.delete(portfolio_id)
    if not result.success:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found")
    return result
