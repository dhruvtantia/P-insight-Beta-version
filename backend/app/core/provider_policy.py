"""No customer-facing feed is approved. Allowed only in tests, or on the owner's own dev machine."""
from app.core.config import settings


def external_provider_allowed():
    if (settings.APP_ENV == 'test' and settings.EXTERNAL_PROVIDER_INTEGRATION_ENABLED
            and settings.LIVE_API_ENABLED):
        return True
    return (settings.PERSONAL_LOCAL_FEED_ENABLED and settings.APP_ENV == 'development'
            and settings.is_sqlite() and settings.LIVE_API_ENABLED)
