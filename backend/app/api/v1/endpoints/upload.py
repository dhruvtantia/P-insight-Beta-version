"""
Portfolio Upload Endpoints — Flexible Ingestion Pipeline
---------------------------------------------------------
Two-step upload flow:

  POST /upload/parse
    Accept CSV or Excel file, run column detection, return:
      - detected column mapping (canonical → original column name)
      - list of all original column names
      - preview of first 6 rows in canonical form
      - overall confidence flag

  POST /upload/confirm
    Accept CSV or Excel file + column_mapping JSON form field.
    Normalize all rows, persist the portfolio to the database,
    and return a summary.

Both endpoints accept multipart/form-data.
"""

from __future__ import annotations

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
)

from app.core.dependencies import DbSession, CurrentUserId
from app.core.errors import PublicServiceError
from app.schemas.upload import ConfirmResponse, ParseResponse
from app.schemas.jobs import DurableJobStatus, RetryJobRequest
from app.schemas.upload_v2 import V2ConfirmResponse, V2StatusResponse
from app.services.job_status_service import JobStatusNotFoundError, JobStatusService
from app.services.upload_confirm_service import confirm_legacy_upload
from app.services.upload_file_utils import UploadServiceError, read_bounded_upload
from app.services.upload_parse_service import parse_upload_file
from app.services.upload_v2_service import (
    confirm_upload_v2_file,
    run_background_enrichment,
)
from app.services.feature_registry import feature_dependency

router = APIRouter(
    prefix="/upload",
    tags=["Upload"],
    dependencies=[Depends(feature_dependency("upload_import"))],
)


@router.get('/jobs/{job_id}', response_model=DurableJobStatus)
def get_durable_job(job_id: int, db: DbSession, user_id: CurrentUserId):
    from app.services.durable_jobs import JobQueue
    from app.services.durable_job_status import status
    job = JobQueue(db).owned(job_id, user_id=user_id)
    if job is None:
        raise HTTPException(404, 'Job not found')
    return status(db, job)


@router.post('/jobs/{job_id}/cancel', response_model=DurableJobStatus)
def cancel_durable_job(job_id: int, db: DbSession, user_id: CurrentUserId):
    from app.services.durable_jobs import JobQueue
    from app.services.durable_job_status import status
    job = JobQueue(db).cancel(job_id, user_id=user_id)
    if job is None:
        raise HTTPException(404, 'Job not found')
    db.commit()
    return status(db, job)


@router.post('/jobs/{job_id}/retry', response_model=DurableJobStatus)
def retry_durable_job(job_id: int, body: RetryJobRequest,
                      db: DbSession, user_id: CurrentUserId):
    from app.services.durable_jobs import JobQueue, JobConflict
    from app.services.durable_job_status import status
    try:
        job = JobQueue(db).retry(job_id, user_id=user_id, command_id=body.command_id)
    except JobConflict as exc:
        raise HTTPException(409, str(exc)) from None
    if job is None:
        raise HTTPException(404, 'Job not found')
    db.commit()
    return status(db, job)


def _raise_upload_error(exc: UploadServiceError) -> None:
    raise HTTPException(status_code=exc.status_code, detail=exc.detail)


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.post("/parse", response_model=ParseResponse, summary="Parse and detect columns")
async def parse_upload(
    file: UploadFile = File(...),
    column_mapping: str | None = Form(None, description="Optional JSON mapping for reviewed preview"),
) -> ParseResponse:
    """
    Step 1 of the upload wizard.

    Reads the file, auto-detects column roles, returns a preview.
    No data is saved at this stage.
    """
    try:
        return await parse_upload_file(file.filename, await read_bounded_upload(file), column_mapping)
    except UploadServiceError as exc:
        _raise_upload_error(exc)


@router.post("/confirm", response_model=ConfirmResponse, summary="Import portfolio from upload")
async def confirm_upload(
    background_tasks: BackgroundTasks,
    user_id: CurrentUserId,
    file: UploadFile = File(...),
    column_mapping: str = Form(..., description="JSON object: canonical_field → original_column_name"),
    source_digest: str | None = Form(None),
    import_command_id: str | None = Form(None),
) -> ConfirmResponse:
    """
    Step 2 of the upload wizard.

    Accepts the file again plus the confirmed column mapping (possibly edited by the user).
    Normalises all rows, validates them, persists them to the database,
    and schedules enrichment.

    The column_mapping JSON looks like:
      {"ticker": "Symbol", "name": "Company Name", "quantity": "Qty", ...}
    """
    try:
        return await confirm_legacy_upload(
            filename=file.filename,
            content=await read_bounded_upload(file),
            column_mapping=column_mapping,
            background_tasks=background_tasks,
            user_id=user_id,
            source_digest=source_digest,
            import_command_id=import_command_id,
            enrichment_task=run_background_enrichment,
        )
    except UploadServiceError as exc:
        _raise_upload_error(exc)


# ─── Spec-compliant status endpoint (query param) ────────────────────────────
#
# GET /upload/status?portfolio_id=17
#
# This is the URL contract specified in the module spec.
# Both status endpoint variants delegate to JobStatusService and return the same
# V2StatusResponse shape.


@router.get(
    "/status",
    response_model=V2StatusResponse,
    summary="Poll enrichment status for an uploaded portfolio (spec-compliant URL)",
)
async def get_upload_status(
    db: DbSession,
    user_id: CurrentUserId,
    portfolio_id: int = Query(..., description="ID of the portfolio to check"),
) -> V2StatusResponse:
    """
    Spec-required query-param variant of the enrichment status endpoint.

    Returns per-holding enrichment state from the DB.
    Identical response shape to GET /upload/v2/status/{portfolio_id}.
    Poll after POST /upload/v2/confirm to track background enrichment progress.
    """
    try:
        return JobStatusService(db).get_upload_enrichment_status(portfolio_id, user_id=user_id)
    except JobStatusNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found") from exc
    except Exception as exc:
        raise PublicServiceError(
            status_code=500,
            detail="Could not read enrichment status",
        ) from exc


# ═══════════════════════════════════════════════════════════════════════════════
# Upload V2 — Fast-path routes
# ═══════════════════════════════════════════════════════════════════════════════
#
# These routes replace the slow inline-enrichment pattern with a two-phase
# approach: base persist (fast, < 2 s) + background enrichment (async).
#
# The legacy /parse and /confirm response contracts remain unchanged.
#
# New routes:
#   POST /upload/v2/confirm          — fast import; enrichment fires in background
#   GET  /upload/v2/status/{id}      — poll enrichment progress by portfolio_id


@router.post(
    "/v2/confirm",
    response_model=V2ConfirmResponse,
    summary="[V2] Import portfolio — fast path with background enrichment",
)
async def confirm_upload_v2(
    background_tasks: BackgroundTasks,
    user_id: CurrentUserId,
    file: UploadFile = File(...),
    column_mapping: str = Form(
        ..., description="JSON object: canonical_field → original_column_name"
    ),
    source_digest: str | None = Form(None, description="SHA-256 digest returned by /upload/parse"),
    import_command_id: str | None = Form(None, description="Retry-stable command ID returned by /upload/parse"),
) -> V2ConfirmResponse:
    """
    Upload V2 fast-path confirm.

    Accepts the same file + column_mapping as the legacy /confirm endpoint.
    Returns in < 2 s (base persist only).  Enrichment runs in the background.

    Response includes:
      - portfolio_id for status polling
      - row classification (valid / valid_with_warning / invalid)
      - rejected_rows and warning_rows details
      - enrichment_complete: false (poll /v2/status/{portfolio_id} for progress)
      - portfolio_usable: true (dashboard/holdings/fundamentals work immediately)
    """
    try:
        return await confirm_upload_v2_file(
            filename=file.filename,
            content=await read_bounded_upload(file),
            column_mapping=column_mapping,
            source_digest=source_digest,
            import_command_id=import_command_id,
            background_tasks=background_tasks,
            enrichment_task=run_background_enrichment,
            user_id=user_id,
        )
    except UploadServiceError as exc:
        _raise_upload_error(exc)


@router.get(
    "/v2/status/{portfolio_id}",
    response_model=V2StatusResponse,
    summary="[V2] Poll enrichment status for an uploaded portfolio",
)
async def get_upload_status_v2(
    portfolio_id: int, db: DbSession, user_id: CurrentUserId
) -> V2StatusResponse:
    """
    Returns current per-holding enrichment state from the DB.

    Poll this endpoint after /v2/confirm to track background enrichment progress.
    enrichment_complete becomes True once all holdings have left "pending" state.
    Typically completes within 10–60 seconds depending on portfolio size and
    yfinance response times.
    """
    try:
        return JobStatusService(db).get_upload_enrichment_status(portfolio_id, user_id=user_id)
    except JobStatusNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Portfolio {portfolio_id} not found") from exc
    except Exception as exc:
        raise PublicServiceError(
            status_code=500,
            detail="Could not read enrichment status",
        ) from exc
