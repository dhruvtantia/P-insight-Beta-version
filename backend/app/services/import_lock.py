"""Common PostgreSQL lock order for import, activation and source deletion."""
from sqlalchemy import select, text

from app.models.user import User
from app.core.config import settings

LEGACY_OWNER_LOCK_ID = -7834137291

def lock_import_owner(db, *, user_id):
    if db.bind.dialect.name == 'postgresql':
        for option, seconds in (
            ('lock_timeout', settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS),
            ('statement_timeout', settings.UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS),
        ):
            db.execute(text('SELECT set_config(:option, :budget, true)'),
                       {'option': option, 'budget': f'{max(1, int(seconds * 1000))}ms'})
    if user_id is None:
        if db.bind.dialect.name == 'postgresql':
            db.execute(text('SELECT pg_advisory_xact_lock(:scope)'), {'scope': LEGACY_OWNER_LOCK_ID})
        return
    if db.scalar(select(User).where(User.id == user_id).with_for_update()
                 .execution_options(populate_existing=True)) is None:
        raise ValueError('Upload owner does not exist')
