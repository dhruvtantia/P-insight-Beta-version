"""R1 current-revision snapshot and deterministic INR position ledger.

Exact decimal strings are authoritative; numeric aliases support older clients.
Money rounds once per position, half up to paise, before aggregation. P&L is
rounded value minus rounded cost, excluding fees, tax, dividends and FX. Share
allocation uses largest remainders at four decimal places with stable tie order.
"""
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_FLOOR, ROUND_HALF_UP, localcontext
from hashlib import sha256
import json
import os
from types import SimpleNamespace

from sqlalchemy import select, text

from app.core.errors import PublicServiceError
from app.core.public_errors import FailureReason, public_reason
from app.market_data.read import usable
from app.market_data.storage import current_observations, price_for
from app.models.portfolio import Holding, Portfolio
from app.models.revision import HoldingRevision, PortfolioRevision, SourceObject
from app.models.user import User
from app.models.jobs import DurableJob
from app.schemas.portfolio import (
    FundamentalsSummary,
    PortfolioBundleMeta,
    PortfolioConsistency,
    PortfolioFullResponse,
    PortfolioSummary,
    ReadProvenance,
    SectorAllocation,
)
from app.services.revision_service import verify_active_projection, RevisionProjectionMismatch

CENT = Decimal("0.01")
PERCENT = Decimal("0.0001")


def decimal_number(value):
    if isinstance(value, bool) or not isinstance(value, (int, float, str, Decimal)):
        raise ValueError("Invalid position number")
    result = Decimal(str(value))
    if not result.is_finite() or not 0 < result <= Decimal("1e12"):
        raise ValueError("Invalid position number")
    return result


def money(value):
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def exact(value):
    return format(value, ".2f") if value is not None else None


def percent(numerator, denominator):
    return (
        float((numerator / denominator * 100).quantize(PERCENT, rounding=ROUND_HALF_UP))
        if denominator
        else None
    )


def percent_exact(numerator, denominator):
    return (
        format((numerator / denominator * 100).quantize(PERCENT, rounding=ROUND_HALF_UP), ".4f")
        if denominator
        else None
    )


def coverage(priced, count):
    return (
        float((Decimal(priced) / count * 100).quantize(CENT, rounding=ROUND_HALF_UP))
        if count
        else 0
    )


def allocate(values):
    """Integer allocation units sum to 100.0000%, independent of float math."""
    total = sum((v for v in values if v is not None), Decimal(0))
    if not total:
        return [None] * len(values)
    raw = [v / total * 1_000_000 if v is not None else None for v in values]
    units = [int(v.to_integral_value(rounding=ROUND_FLOOR)) if v is not None else 0 for v in raw]
    order = sorted(
        (i for i, v in enumerate(raw) if v is not None), key=lambda i: (-(raw[i] - units[i]), i)
    )
    for i in order[: 1_000_000 - sum(units)]:
        units[i] += 1
    return [Decimal(units[i]) / 10000 if v is not None else None for i, v in enumerate(values)]


def build_ledger(positions, *, now):
    """Pure calculations over detached accepted positions and normalized prices."""
    with localcontext() as context:
        context.prec = 60
        context.rounding = ROUND_HALF_UP
        rows, costs, values = [], [], []
        for position in positions:
            h = dict(position)
            quantity, average_cost = (
                decimal_number(h["quantity"]),
                decimal_number(h["average_cost"]),
            )
            observation = h["price_observation"]
            cost = money(quantity * average_cost) if h.get("currency") == "INR" else None
            value = (
                money(quantity * decimal_number(observation.value))
                if usable(observation, SimpleNamespace(**h))
                else None
            )
            pnl = value - cost if value is not None and cost is not None else None
            h.update(
                quantity_exact=format(quantity, "f"),
                average_cost_exact=format(average_cost, "f"),
                cost_basis=float(cost) if cost is not None else None,
                cost_basis_exact=exact(cost),
                market_value=float(value) if value is not None else None,
                market_value_exact=exact(value),
                pnl=float(pnl) if pnl is not None else None,
                pnl_exact=exact(pnl),
                pnl_pct=percent(pnl, cost) if pnl is not None else None,
                pnl_pct_exact=percent_exact(pnl, cost) if pnl is not None else None,
                current_price=observation.value,
                price_status=observation.quality,
                price_source=observation.source,
                price_timestamp=observation.as_of,
                price_failure_reason=public_reason(
                    h.get("price_failure_reason"), FailureReason.PRICE_FAILED
                ),
                price_observation=observation.model_dump(mode="json"),
                market_value_uses_fallback=False,
            )
            rows.append(h)
            costs.append(cost)
            values.append(value)
        count, priced = len(rows), sum(v is not None for v in values)
        invalid_currency = sum(c is None for c in costs)
        complete = priced == count and not invalid_currency
        total_value = (
            sum((v for v in values if v is not None), Decimal(0)) if priced or not count else None
        )
        total_cost = sum(costs, Decimal(0)) if not invalid_currency else None
        total_pnl = total_value - total_cost if complete else None
        shares = allocate(values)
        sectors = defaultdict(list)
        for index, h in enumerate(rows):
            share = shares[index]
            h["available_weight_pct"] = float(share) if share is not None else None
            h["weight"] = float(share) if complete and share is not None else None
            sectors[h.get("sector") or "Unknown"].append(index)
        sector_rows = []
        for sector, indices in sectors.items():
            priced_indices = [i for i in indices if values[i] is not None]
            if not priced_indices:
                continue  # Unpriced positions remain in holdings; no fabricated sector value.
            amount = sum((values[i] for i in priced_indices), Decimal(0))
            share = sum((shares[i] for i in priced_indices if shares[i] is not None), Decimal(0))
            stamps = [
                rows[i]["price_observation"]["as_of"]
                for i in priced_indices
                if rows[i]["price_observation"]["as_of"]
            ]
            sector_rows.append(
                SectorAllocation(
                    sector=sector,
                    value=float(amount),
                    value_exact=exact(amount),
                    weight_pct=float(share),
                    num_holdings=len(indices),
                    priced_holdings=len(priced_indices),
                    missing_holdings=len(indices) - len(priced_indices),
                    coverage_pct=coverage(len(priced_indices), len(indices)),
                    valuation_complete=complete,
                    allocation_available=bool(total_value),
                    price_sources=dict(Counter(rows[i]["price_source"] for i in priced_indices)),
                    price_qualities=dict(Counter(rows[i]["price_status"] for i in indices)),
                    price_as_of_min=min(stamps) if stamps else None,
                    price_as_of_max=max(stamps) if stamps else None,
                    classification_sources=dict(
                        Counter(rows[i].get("sector_status") or "unknown" for i in indices)
                    ),
                )
            )
        sector_rows.sort(key=lambda s: (-Decimal(s.value_exact), s.sector))
        summary = PortfolioSummary(
            total_value=float(total_value) if total_value is not None else None,
            total_cost=float(total_cost) if total_cost is not None else None,
            total_pnl=float(total_pnl) if total_pnl is not None else None,
            total_pnl_pct=percent(total_pnl, total_cost) if total_pnl is not None else None,
            total_pnl_pct_exact=percent_exact(total_pnl, total_cost)
            if total_pnl is not None
            else None,
            total_value_exact=exact(total_value),
            total_cost_exact=exact(total_cost),
            total_pnl_exact=exact(total_pnl),
            num_holdings=count,
            priced_holdings=priced,
            missing_holdings=count - priced,
            coverage_pct=coverage(priced, count),
            valuation_complete=complete,
            unsupported_currency_holdings=invalid_currency,
            allocation_available=bool(total_value),
            data_source="uploaded",
            top_sector=sector_rows[0].sector if sector_rows and total_value else None,
        )
        holding_sum = (
            sum(
                (
                    Decimal(h["market_value_exact"])
                    for h in rows
                    if h["market_value_exact"] is not None
                ),
                Decimal(0),
            )
            if total_value is not None
            else None
        )
        sector_sum = (
            sum((Decimal(s.value_exact) for s in sector_rows), Decimal(0))
            if total_value is not None
            else None
        )
        consistency = PortfolioConsistency(
            holdings_value_exact=exact(holding_sum),
            sectors_value_exact=exact(sector_sum),
            summary_value_exact=summary.total_value_exact,
            reconciled=holding_sum == sector_sum == total_value,
        )
        if not consistency.reconciled:
            raise ValueError("Position ledger does not reconcile")
        return rows, summary, sector_rows, consistency


def read_current_bundle(
    db, *, user_id, portfolio_id=None, revision_id=None, expected_read_token=None, now=None
):
    """Hold a shared portfolio lock through this request's read transaction.

    All import/worker/activation writes acquire that portfolio's exclusive lock.
    Identity, accepted positions, observations and derived metadata therefore
    belong to one revision/run. There are no provider or deferred-feature calls.
    """
    if db.bind.dialect.name == "postgresql":
        from app.core.config import settings

        for option, seconds in (
            ("lock_timeout", settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS),
            ("statement_timeout", settings.UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS),
        ):
            db.execute(
                text("select set_config(:option, :budget, true)"),
                {"option": option, "budget": f"{max(1, int(seconds * 1000))}ms"},
            )
        if user_id is None:
            from app.services.import_lock import LEGACY_OWNER_LOCK_ID

            db.execute(
                text("select pg_advisory_xact_lock_shared(:scope)"), {"scope": LEGACY_OWNER_LOCK_ID}
            )
    if user_id is not None:
        owner = db.scalar(
            select(User)
            .where(User.id == user_id)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        if owner is None or owner.is_disabled:
            raise PublicServiceError(403, "Account is unavailable.")
    query = select(Portfolio).where(
        Portfolio.user_id == user_id if user_id is not None else Portfolio.user_id.is_(None)
    )
    query = (
        query.where(Portfolio.id == portfolio_id)
        if portfolio_id is not None
        else query.where(Portfolio.is_active.is_(True))
    )
    candidates = list(
        db.scalars(
            query.order_by(Portfolio.id)
            .limit(2)
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
    )
    if len(candidates) > 1:
        raise PublicServiceError(
            409, "Portfolio selection is ambiguous. Select a portfolio explicitly."
        )
    portfolio = candidates[0] if candidates else None
    now = now or datetime.now(timezone.utc)
    if portfolio_id is not None and portfolio is None:
        raise PublicServiceError(404, "Portfolio not found")
    current_revision_id = portfolio.active_revision_id if portfolio else None
    if revision_id is not None and current_revision_id != revision_id:
        raise PublicServiceError(409, "Portfolio revision changed. Reload the portfolio.")
    revision, holdings, observations, accepted, job = None, [], [], [], None
    source_kind = "legacy_projection" if portfolio else "empty"
    if portfolio:
        holdings = list(
            db.scalars(
                select(Holding)
                .where(Holding.portfolio_id == portfolio.id)
                .order_by(Holding.id)
                .execution_options(populate_existing=True)
            )
        )
        try:
            verify_active_projection(db, portfolio, holdings)
        except RevisionProjectionMismatch:
            raise PublicServiceError(
                409, "Portfolio revision is inconsistent. Reload the portfolio."
            ) from None
        if current_revision_id is not None:
            source_row = db.execute(
                select(PortfolioRevision, SourceObject.media_type)
                .join(
                    SourceObject,
                    PortfolioRevision.source_object_id == SourceObject.id,
                )
                .where(
                    PortfolioRevision.id == current_revision_id,
                    PortfolioRevision.portfolio_id == portfolio.id,
                    PortfolioRevision.user_id == user_id,
                    SourceObject.user_id == user_id,
                )
            ).first()
            if source_row is None:
                raise PublicServiceError(
                    409, "Portfolio revision is inconsistent. Reload the portfolio."
                )
            revision, media_type = source_row
            source_kind = {
                "text/csv": "uploaded_file",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "uploaded_file",
                "application/vnd.pinsight.legacy-holdings+json": "legacy_db_snapshot",
                "application/vnd.pinsight.broker-holdings+json": "broker_reported",
            }.get(media_type, "unknown")
            accepted = list(
                db.scalars(
                    select(HoldingRevision)
                    .where(HoldingRevision.revision_id == revision.id)
                    .order_by(HoldingRevision.ordinal)
                )
            )
        try:
            job = db.scalar(
                select(DurableJob)
                .where(
                    DurableJob.portfolio_id == portfolio.id,
                    DurableJob.user_id == user_id,
                    DurableJob.revision_id == current_revision_id,
                )
                .order_by(DurableJob.run_number.desc())
                .limit(1)
            )
            observations = current_observations(db, portfolio, job_id=job.id if job else None)
        except (ValueError, ArithmeticError):
            raise PublicServiceError(
                409, "Portfolio observations are inconsistent. Reload the portfolio."
            ) from None
    from app.core.config import settings

    by_ticker = defaultdict(list)
    profiles = {}
    for observation in observations:
        if observation.kind == "price":
            by_ticker[observation.ticker].append(observation)
        elif (
            observation.kind == "profile"
            and observation.value is not None
            and (
                observation.quality == "available"
                or observation.quality == "synthetic"
                and settings.APP_ENV == "test"
                and os.environ.get("PINSIGHT_SYNTHETIC_ONLY") == "true"
            )
        ):
            profiles[observation.ticker] = observation
    projection = {h.ticker: h for h in holdings}
    if len(projection) != len(holdings):
        raise PublicServiceError(409, "Portfolio contains duplicate instruments.")
    positions = []
    for record in accepted if revision else holdings:
        base = (
            dict(record.payload)
            if revision
            else {
                column.name: getattr(record, column.name)
                for column in Holding.__table__.columns
                if column.name not in ("id", "portfolio_id")
            }
        )
        holding = projection[base["ticker"]]
        # Accepted annotations win; fallback classification comes only from this run's
        # normalized profile, never a leftover mutable projection from an older run.
        if revision:
            profile = profiles.get(base["ticker"])
            sector_from_file = base.get("sector") not in (None, "", "Unknown")
            for key in ("name", "sector", "industry"):
                empty = (None, "", base["ticker"]) if key == "name" else (None, "", "Unknown")
                if base.get(key) in empty:
                    base[key] = (
                        profile.value[key]
                        if profile
                        else base["ticker"]
                        if key == "name"
                        else "Unknown"
                        if key == "sector"
                        else None
                    )
            base["sector_status"] = (
                ("from_file" if source_kind == "uploaded_file" else "legacy_unverified")
                if sector_from_file
                else "synthetic"
                if profile and profile.source == "local_fixture"
                else "unknown"
            )
        else:
            base["sector_status"] = "legacy_unverified"
        for key in (
            "enrichment_status",
            "fundamentals_status",
            "price_failure_reason",
        ):
            base[key] = getattr(holding, key, None)
        try:
            base["price_observation"] = price_for(
                db, portfolio, holding, now=now, observations=by_ticker.get(holding.ticker, [])
            )
        except (ValueError, ArithmeticError):
            raise PublicServiceError(
                409, "Portfolio observations are inconsistent. Reload the portfolio."
            ) from None
        base["data_source"] = (
            "uploaded"
            if base["price_observation"].source == "uploaded"
            else "synthetic"
            if base["price_observation"].source == "local_fixture"
            else "unavailable"
        )
        positions.append(base)
    # Accepted ordinal is stable, including ties in allocation rounding.
    try:
        rows, summary, sectors, consistency = build_ledger(positions, now=now)
    except (ValueError, ArithmeticError):
        raise PublicServiceError(409, "Portfolio contains unsupported position numbers.") from None
    token_input = {
        "portfolio": portfolio.id if portfolio else None,
        "revision": current_revision_id,
        "job": job.id if job else None,
        "name": portfolio.name if portfolio else None,
        "classification": portfolio.data_classification if portfolio else None,
        "source_kind": source_kind,
        "holdings": rows,
        "methodology": "positions_decimal_v1",
    }
    token = sha256(
        json.dumps(
            token_input, sort_keys=True, separators=(",", ":"), default=str, allow_nan=False
        ).encode()
    ).hexdigest()
    if expected_read_token is not None and token != expected_read_token:
        raise PublicServiceError(409, "Portfolio observations changed. Reload the portfolio.")
    stamps = [
        h["price_observation"]["as_of"]
        for h in rows
        if h["market_value_exact"] is not None and h["price_observation"]["as_of"]
    ]
    provenance = ReadProvenance(
        portfolio_id=portfolio.id if portfolio else None,
        revision_id=current_revision_id,
        revision_number=revision.number if revision else None,
        job_id=job.id if job else None,
        accepted_at=(
            revision.accepted_at.replace(tzinfo=timezone.utc)
            if revision.accepted_at.tzinfo is None
            else revision.accepted_at
        )
        if revision
        else None,
        read_at=now,
        price_as_of_min=min(stamps) if stamps else None,
        price_as_of_max=max(stamps) if stamps else None,
        sources=dict(Counter(h["price_source"] for h in rows)),
        qualities=dict(Counter(h["price_status"] for h in rows)),
        position_source="accepted_revision"
        if revision
        else "legacy_projection"
        if portfolio
        else "empty",
        source_kind=source_kind,
        read_token=token,
    )
    summary.provenance = provenance
    for row in rows:
        row["provenance"] = provenance
    for sector in sectors:
        sector.provenance = provenance
    pending = bool(job and job.state in ("queued", "running", "retrying"))
    partial = summary.missing_holdings > 0
    state = (
        "empty"
        if not rows
        else "enriching"
        if pending and partial
        else "degraded"
        if partial
        else "ready"
    )
    fundamentals = {
        o.ticker
        for o in observations
        if o.kind == "fundamentals"
        and o.value is not None
        and o.quality in ("available", "synthetic")
    }
    return PortfolioFullResponse(
        holdings=rows,
        summary=summary,
        sectors=sectors,
        consistency=consistency,
        risk_snapshot=None,
        fundamentals_summary=FundamentalsSummary(
            available=bool(fundamentals),
            total_holdings=len(rows),
            holdings_with_data=len(fundamentals),
            coverage_pct=100 * len(fundamentals) / len(rows) if rows else None,
        ),
        meta=PortfolioBundleMeta(
            mode="uploaded",
            portfolio_id=portfolio.id if portfolio else None,
            portfolio_name=portfolio.name if portfolio else None,
            revision_id=current_revision_id,
            data_classification=portfolio.data_classification if portfolio else "unknown",
            as_of=now.isoformat(),
            provenance=provenance,
            enrichment_complete=not pending,
            partial_data=partial,
            price_coverage=provenance.qualities,
            incomplete=partial,
            lifecycle_state=state,
            deferred_features=["history", "risk", "quant"],
        ),
    )
