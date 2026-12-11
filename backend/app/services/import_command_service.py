"""One import command for all HTTP wrappers; parsing has no persistence effects.

Acceptance, private source bytes, snapshots and the retry receipt commit once.
Post-acceptance enrichment remains a separate, best-effort W5 boundary.
"""
from dataclasses import dataclass
from hashlib import sha256
import json
import logging

from sqlalchemy import select
from sqlalchemy.exc import DBAPIError

from app.core.config import settings
from app.core.public_errors import FailureReason
from app.db.database import SessionLocal
from app.ingestion.column_detector import detect_columns
from app.ingestion.metadata import upload_label
from app.models.import_command import ImportCommand
from app.models.portfolio import Portfolio
from app.schemas.upload_v2 import V2ConfirmResponse
from app.services.portfolio_manager import PortfolioManagerService
from app.services.revision_service import RevisionConflict, RevisionService
from app.services.snapshot_service import SnapshotService
from app.services.upload_file_utils import (
    UploadServiceError, parse_column_mapping,
    reject_duplicate_holdings, validate_column_mapping, validate_import_command_id,
    verify_preview_digest,
)
from app.services.upload_parser import load_dataframe_isolated
from app.services.import_lock import lock_import_owner

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AcceptedImport:
    response: V2ConfirmResponse
    revision_id: int | None
    pre_snapshot_id: int | None = None
    post_snapshot_id: int | None = None
    replayed: bool = False


def save_receipt(db, **values):
    db.add(ImportCommand(**values))
    db.flush()


def commit_acceptance(db):
    db.commit()


def _lock_scope(db, user_id):
    if db.bind.dialect.name == 'sqlite':
        # SQLite ignores FOR UPDATE. Acquire its writer lock before any read.
        db.connection().exec_driver_sql('BEGIN IMMEDIATE')
    lock_import_owner(db, user_id=user_id)


async def execute_import(
    *, filename: str | None, content: bytes, column_mapping: str | None,
    user_id: int | None, source_digest: str | None = None,
    import_command_id: str | None = None, portfolio_id: int | None = None,
    expected_revision_id: int | None = None,
    background_tasks=None, enrichment_task=None,
) -> AcceptedImport:
    from app.services.upload_v2_service import classify_rows_v2, build_v2_response

    mapping = parse_column_mapping(column_mapping) if column_mapping is not None else None
    frame = await load_dataframe_isolated(filename, content)
    if frame.empty:
        raise UploadServiceError(422, 'The uploaded file has no data rows.')
    mapping = mapping if mapping is not None else detect_columns(list(frame.columns)).mapping
    validate_column_mapping(mapping, list(frame.columns))
    if settings.AUTH_ENABLED:
        if user_id is None:
            raise UploadServiceError(401, 'Authenticated owner required.')
        if source_digest is None or import_command_id is None:
            raise UploadServiceError(422, 'Preview digest and import command ID are required.')
    verify_preview_digest(content, source_digest)
    validate_import_command_id(import_command_id)
    accepted, rejected, warnings = classify_rows_v2(frame, mapping)
    if not accepted:
        raise UploadServiceError(422, 'No valid rows could be parsed.')
    reject_duplicate_holdings(accepted)

    request = {
        'contract': 'w4-v1', 'source_digest': sha256(content).hexdigest(),
        'filename': filename, 'target': portfolio_id, 'expected_revision_id': expected_revision_id,
        'mapping': {key: value for key, value in mapping.items() if value is not None},
        'holdings': [holding.model_dump(mode='json') for holding in accepted],
    }
    fingerprint = sha256(json.dumps(request, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()).hexdigest()
    # Explicitly retained auth-disabled compatibility: omitted evidence derives
    # a deterministic key, rather than silently creating a second portfolio.
    command_key = import_command_id or f'compat:{fingerprint}'
    owner_scope = f'user:{user_id}' if user_id is not None else 'local'
    try:
        with SessionLocal() as db:
            _lock_scope(db, user_id)
            previous = db.scalar(select(ImportCommand).where(
                ImportCommand.owner_scope == owner_scope, ImportCommand.command_key == command_key,
            ))
            if previous is not None:
                portfolio = db.get(Portfolio, previous.portfolio_id) if previous.portfolio_id else None
                if previous.fingerprint != fingerprint:
                    raise RevisionConflict('Import command key was used for different holdings or source')
                if (portfolio is None or portfolio.user_id != user_id
                        or portfolio.active_revision_id != previous.revision_id
                        or portfolio.source_metadata != previous.result.get('portfolio_version')
                        or (portfolio_id is None and not portfolio.is_active)):
                    raise RevisionConflict('Import command was deleted or superseded')
                if user_id is not None and RevisionService(db, user_id=user_id).source_content(
                    portfolio_id=portfolio.id, revision_id=previous.revision_id,
                ) != content:
                    raise RevisionConflict('Stored import source is unavailable')
                return AcceptedImport(
                    V2ConfirmResponse.model_validate(previous.result['response']),
                    previous.revision_id, previous.result.get('pre_snapshot_id'),
                    previous.result.get('post_snapshot_id'), True,
                )

            manager = PortfolioManagerService(db, user_id=user_id)
            pre_id = post_id = None
            if portfolio_id is None:
                portfolio = manager.save_uploaded_portfolio(
                    accepted, filename=filename, source_content=content,
                    idempotency_key=command_key, commit=False,
                )
                SnapshotService(db).capture(
                    portfolio.id, label=upload_label('Auto — upload (', filename, ')', limit=200), commit=False,
                )
            else:
                target = manager.get_by_id(portfolio_id)
                if target is None:
                    raise UploadServiceError(404, 'Portfolio not found.')
                if target.source not in ('uploaded', 'broker'):
                    raise UploadServiceError(400, 'Portfolio refresh unavailable. Check the portfolio and file.')
                portfolio, pre_id, post_id = manager.refresh_portfolio(
                    portfolio_id, accepted, filename, source_content=content,
                    expected_revision_id=expected_revision_id,
                    check_expected_revision=expected_revision_id is not None,
                    idempotency_key=command_key, commit=False,
                )
            response = build_v2_response(portfolio.id, filename, accepted, rejected, warnings, len(frame))
            if not settings.UPLOAD_SCHEDULE_ENRICHMENT or background_tasks is None:
                response = response.model_copy(update={
                    'enrichment_started': False,
                    'message': response.message.replace('Enrichment running in background.', 'Enrichment has not been started.'),
                })
            revision_id = portfolio.active_revision_id
            save_receipt(
                db, owner_scope=owner_scope, user_id=user_id, command_key=command_key,
                fingerprint=fingerprint, portfolio_id=portfolio.id, revision_id=revision_id,
                result={'response': response.model_dump(mode='json'),
                        'portfolio_version': portfolio.source_metadata,
                        'pre_snapshot_id': pre_id, 'post_snapshot_id': post_id},
            )
            commit_acceptance(db)
    except UploadServiceError:
        raise
    except RevisionConflict as error:
        raise UploadServiceError(409, str(error)) from None
    except DBAPIError as error:
        if getattr(error.orig, 'pgcode', None) in {'55P03', '57014', '40P01', '40001'}:
            raise UploadServiceError(503, 'Import acceptance is busy. Retry the same import shortly.') from None
        logger.error('Import database failure; transaction rolled back')
        raise UploadServiceError(500, FailureReason.SAVE_FAILED.value) from None
    except Exception:
        logger.error('Import acceptance failed; transaction rolled back')
        raise UploadServiceError(500, FailureReason.SAVE_FAILED.value) from None

    from app.services.computation_cache import invalidate_private_computations
    invalidate_private_computations()
    if background_tasks is not None and settings.UPLOAD_SCHEDULE_ENRICHMENT:
        from app.services.post_upload_workflow import PostUploadWorkflow, UploadCompleted
        from app.services.upload_v2_service import run_background_enrichment
        PostUploadWorkflow(background_tasks, SessionLocal, enrichment_task or run_background_enrichment).run(
            UploadCompleted(response.portfolio_id, accepted, filename, user_id=user_id, revision_id=revision_id),
        )
    return AcceptedImport(response, revision_id, pre_id, post_id)
