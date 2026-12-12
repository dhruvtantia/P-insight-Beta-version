"""Common PostgreSQL lock order for import, activation and source deletion."""
from sqlalchemy import select, text

from app.models.user import User
from app.core.config import settings

LEGACY_OWNER_LOCK_ID = -7834137291


def _database_budgets(db):
    if db.bind.dialect.name == "postgresql":
        for option, seconds in (
            ("lock_timeout", settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS),
            ("statement_timeout", settings.UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS),
        ):
            db.execute(
                text("SELECT set_config(:option, :budget, true)"),
                {"option": option, "budget": f"{max(1, int(seconds * 1000))}ms"},
            )


def lock_import_owner(db, *, user_id, allow_disabled=False):
    _database_budgets(db)
    if user_id is None:
        if db.bind.dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock(:scope)"), {"scope": LEGACY_OWNER_LOCK_ID}
            )
        return
    owner = db.scalar(
        select(User).where(User.id == user_id).with_for_update()
        .execution_options(populate_existing=True)
    )
    if owner is None:
        raise ValueError("Upload owner does not exist")
    if owner.is_disabled and not allow_disabled:
        from app.core.errors import PublicServiceError
        raise PublicServiceError(403, 'Account is unavailable.')



def lock_read_owner(db, *, user_id):
    """Shared counterpart to the writer lock, including local legacy scope."""
    from app.core.errors import PublicServiceError

    _database_budgets(db)
    if user_id is None:
        if db.bind.dialect.name == "postgresql":
            db.execute(
                text("SELECT pg_advisory_xact_lock_shared(:scope)"), {"scope": LEGACY_OWNER_LOCK_ID}
            )
        return
    owner = db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if owner is None or owner.is_disabled:
        raise PublicServiceError(403, "Account is unavailable.")
