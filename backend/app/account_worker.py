"""One-shot account recovery/fulfillment CLI for the guarded synthetic runtime."""
from app.core.config import settings
from app.db.init_db import verify_managed_schema
from app.services.account_fulfillment import AccountProcessor

if __name__ == '__main__':
    if not settings.ACCOUNT_FULFILLMENT_ENABLED:
        raise SystemExit('Account fulfillment is disabled')
    verify_managed_schema()
    AccountProcessor().once()
