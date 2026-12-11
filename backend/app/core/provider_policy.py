"""No external customer-facing feed is approved; tests must opt in explicitly."""
from app.core.config import settings


def external_provider_allowed():
    return (settings.APP_ENV == 'test' and settings.EXTERNAL_PROVIDER_INTEGRATION_ENABLED
            and settings.LIVE_API_ENABLED)
