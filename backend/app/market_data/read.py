"""Public price trust/coverage policy; unknown inputs never become market zero."""
from datetime import datetime, timezone, timedelta
import os

from app.market_data.contracts import Observation, unavailable
from app.market_data.storage import legacy_price


def observation_for(holding, *, now=None):
    now = now or datetime.now(timezone.utc)
    value = getattr(holding, "price_observation", None)
    point = (
        Observation.model_validate(value) if value is not None else legacy_price(holding, now=now)
    )
    if point.kind != "price" or point.ticker != holding.ticker or point.unit != "INR/share":
        return unavailable(
            holding.ticker,
            "price",
            source="legacy_unverified",
            quality="provider_failed",
            reason="invalid_response",
        )
    if point.as_of and point.as_of > now + timedelta(minutes=5):
        return unavailable(
            holding.ticker,
            "price",
            source="legacy_unverified",
            quality="unknown",
            reason="missing_provenance",
        )
    if (
        point.quality in ("available", "uploaded_current_price")
        and point.as_of
        and now - point.as_of > timedelta(days=7)
    ):
        return point.model_copy(update={"quality": "stale"})
    return point


def usable(observation, holding):
    from app.core.config import settings

    if (
        observation.kind != "price"
        or observation.ticker != holding.ticker
        or observation.unit != "INR/share"
        or observation.currency != "INR"
        or getattr(holding, "currency", None) != "INR"
        or observation.value is None
    ):
        return False
    if observation.quality in ("available", "uploaded_current_price"):
        return True
    return (
        observation.quality == "synthetic"
        and settings.APP_ENV == "test"
        and os.environ.get("PINSIGHT_SYNTHETIC_ONLY") == "true"
    )
