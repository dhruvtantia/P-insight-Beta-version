"""Observation writes run only inside acceptance or the W5 fenced publisher."""
from datetime import timedelta
from hashlib import sha256
import json

from sqlalchemy import select

from app.models.market_observation import MarketObservation
from app.models.jobs import DurableJob
from app.market_data.contracts import Observation, unavailable


def store_observation(
    db,
    observation,
    *,
    user_id,
    portfolio_id,
    revision_id,
    stage_key,
    job_id=None,
    stage_id=None,
    now,
):
    observation = Observation.model_validate(observation)
    subject = sha256(
        json.dumps(
            [
                observation.kind,
                observation.ticker,
                observation.metric,
                observation.as_of.isoformat() if observation.as_of else None,
            ],
            separators=(",", ":"),
        ).encode()
    ).hexdigest()
    db.add(
        MarketObservation(
            user_id=user_id,
            portfolio_id=portfolio_id,
            revision_id=revision_id,
            job_id=job_id,
            stage_id=stage_id,
            stage_key=stage_key,
            subject=subject,
            ticker=observation.ticker,
            kind=observation.kind,
            payload=observation.model_dump(mode="json"),
            created_at=now,
        )
    )


def record_accepted_prices(db, portfolio, holdings, now):
    for h in holdings:
        if portfolio.source == "broker":
            observation = unavailable(
                h.ticker,
                "price",
                source="legacy_unverified",
                quality="unknown",
                reason="missing_provenance",
                as_of=now,
            )
        elif h.current_price is not None and h.current_price > 0 and h.currency == "INR":
            observation = Observation(
                ticker=h.ticker,
                kind="price",
                metric="close",
                value=h.current_price,
                currency="INR",
                unit="INR/share",
                as_of=now,
                timestamp_kind="recorded",
                source="uploaded",
                quality="uploaded_current_price",
                coverage=1,
            )
        else:
            observation = unavailable(
                h.ticker, "price", source="uploaded", as_of=now, reason="no_observation"
            )
        store_observation(
            db,
            observation,
            user_id=portfolio.user_id,
            portfolio_id=portfolio.id,
            revision_id=portfolio.active_revision_id,
            stage_key="accepted",
            now=now,
        )


_UNSELECTED = object()


def current_observations(db, portfolio, *, kind=None, job_id=_UNSELECTED):
    if portfolio is None or portfolio.user_id is None or portfolio.active_revision_id is None:
        return []
    latest = db.scalar(
        select(DurableJob.id)
        .where(
            DurableJob.portfolio_id == portfolio.id,
            DurableJob.revision_id == portfolio.active_revision_id,
            DurableJob.user_id == portfolio.user_id,
        )
        .order_by(DurableJob.run_number.desc())
        .limit(1)
    ) if job_id is _UNSELECTED else job_id
    query = select(MarketObservation).where(
        MarketObservation.portfolio_id == portfolio.id,
        MarketObservation.user_id == portfolio.user_id,
        MarketObservation.revision_id == portfolio.active_revision_id,
        (MarketObservation.job_id == latest) | (MarketObservation.job_id.is_(None)),
    )
    if kind:
        query = query.where(MarketObservation.kind == kind)
    return [
        Observation.model_validate(row.payload)
        for row in db.scalars(query.order_by(MarketObservation.id))
    ]


def price_for(db, portfolio, holding, *, now, observations=None):
    candidates = [
        o
        for o in (
            current_observations(db, portfolio, kind="price")
            if observations is None
            else observations
        )
        if o.ticker == holding.ticker
    ]
    uploaded = next((o for o in candidates if o.quality == "uploaded_current_price"), None)
    latest = candidates[-1] if candidates else None
    if (
        latest
        and latest.quality not in ("available", "synthetic", "uploaded_current_price")
        and uploaded
    ):
        latest = uploaded  # Missing provider data never erases a reported file price.
    if latest is None:
        return legacy_price(holding, now=now)
    if (
        latest.quality in ("available", "uploaded_current_price")
        and latest.as_of
        and now - latest.as_of > timedelta(days=7)
    ):
        return latest.model_copy(update={"quality": "stale"})
    if latest.as_of and latest.as_of > now + timedelta(minutes=5):
        return unavailable(
            holding.ticker,
            "price",
            source="legacy_unverified",
            quality="unknown",
            reason="missing_provenance",
        )
    return latest


def legacy_price(holding, *, now):
    # No migration invents a currency or timestamp for historical vendor values.
    if getattr(holding, "currency", None) != "INR":
        return unavailable(
            holding.ticker,
            "price",
            source="legacy_unverified",
            quality="unsupported",
            reason="unsupported_currency",
        )
    stamp = getattr(holding, "price_timestamp", None)
    if stamp and stamp.tzinfo is None:
        from datetime import timezone

        stamp = stamp.replace(tzinfo=timezone.utc)
    if stamp and stamp > now + timedelta(minutes=5):
        return unavailable(
            holding.ticker,
            "price",
            source="legacy_unverified",
            quality="unknown",
            reason="missing_provenance",
        )
    status = getattr(holding, "price_status", None)
    value = getattr(holding, "current_price", None)
    if (
        status == "uploaded_current_price"
        and value
        and stamp
        and getattr(holding, "currency", None) == "INR"
    ):
        quality = "stale" if now - stamp > timedelta(days=7) else "uploaded_current_price"
        return Observation(
            ticker=holding.ticker,
            kind="price",
            metric="close",
            value=value,
            currency="INR",
            unit="INR/share",
            as_of=stamp,
            timestamp_kind="recorded",
            source="uploaded",
            quality=quality,
            coverage=1,
        )
    quality = (
        status
        if status in ("missing", "provider_failed", "unsupported")
        else "unknown"
        if value is not None
        else "missing"
    )
    return unavailable(
        holding.ticker,
        "price",
        source="legacy_unverified",
        quality=quality,
        reason="missing_provenance",
    )


def record_price_failure(db, job, stage, reason, now):
    from app.models.portfolio import Holding
    from app.core.config import settings

    for holding in db.scalars(select(Holding).where(Holding.portfolio_id == job.portfolio_id)):
        observation = unavailable(
            holding.ticker,
            "price",
            quality="provider_failed",
            source="local_fixture" if settings.JOB_PROVIDER_MODE == "synthetic" else "offline",
            reason="timeout" if reason == "provider_timeout" else "provider_failed",
            as_of=now,
        )
        store_observation(
            db,
            observation,
            user_id=job.user_id,
            portfolio_id=job.portfolio_id,
            revision_id=job.revision_id,
            job_id=job.id,
            stage_id=stage.id,
            stage_key=f"job:{job.id}:failure:prices",
            now=now,
        )
