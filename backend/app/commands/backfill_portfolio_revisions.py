"""Backfill W3 revisions from owned legacy holdings, one portfolio per transaction.

Run from backend/ or the app container:
python -m app.commands.backfill_portfolio_revisions
"""

import argparse
import json

from sqlalchemy import exists, func, select

from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.models.revision import PortfolioRevision
from app.services.revision_service import (
    RevisionProjectionMismatch, RevisionService, verify_active_projection,
)


def inventory(db):
    has_holdings = exists(select(Holding.id).where(Holding.portfolio_id == Portfolio.id))
    has_revision = exists(select(PortfolioRevision.id).where(
        PortfolioRevision.portfolio_id == Portfolio.id,
    ))
    pending = (Portfolio.active_revision_id.is_(None), has_holdings)
    eligible = list(db.execute(select(Portfolio.id, Portfolio.user_id).where(
        *pending, Portfolio.user_id.is_not(None), ~has_revision,
    ).order_by(Portfolio.id)))
    ownerless = db.scalar(select(func.count()).select_from(Portfolio).where(
        *pending, Portfolio.user_id.is_(None),
    ))
    inconsistent = db.scalar(select(func.count()).select_from(Portfolio).where(
        Portfolio.active_revision_id.is_(None), Portfolio.user_id.is_not(None), has_revision,
    ))
    return eligible, ownerless, inconsistent


def audit(db) -> dict[str, list[int]]:
    """Read-only IDs for a write-paused backfill decision; never emit holdings."""
    has_holdings = exists(select(Holding.id).where(Holding.portfolio_id == Portfolio.id))
    has_revision = exists(select(PortfolioRevision.id).where(
        PortfolioRevision.portfolio_id == Portfolio.id,
    ))
    eligible, _, _ = inventory(db)
    ownerless_ids = list(db.scalars(select(Portfolio.id).where(
        Portfolio.active_revision_id.is_(None), Portfolio.user_id.is_(None), has_holdings,
    ).order_by(Portfolio.id)))
    inconsistent_ids = list(db.scalars(select(Portfolio.id).where(
        Portfolio.active_revision_id.is_(None), Portfolio.user_id.is_not(None),
        has_revision,
    ).order_by(Portfolio.id)))
    projection_mismatch_ids = []
    for portfolio in db.scalars(select(Portfolio).where(
        Portfolio.active_revision_id.is_not(None),
    ).order_by(Portfolio.id)):
        holdings = list(db.scalars(select(Holding).where(
            Holding.portfolio_id == portfolio.id,
        )))
        try:
            verify_active_projection(db, portfolio, holdings)
        except RevisionProjectionMismatch:
            projection_mismatch_ids.append(portfolio.id)
    return {
        "eligible_ids": [portfolio_id for portfolio_id, _ in eligible],
        "ownerless_ids": ownerless_ids,
        "inconsistent_ids": inconsistent_ids,
        "projection_mismatch_ids": projection_mismatch_ids,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write the revisions")
    parser.add_argument("--expected-count", type=int, help="Required with --apply; must match dry-run count")
    parser.add_argument("--audit", action="store_true", help="Print read-only portfolio IDs without holdings")
    parser.add_argument("--ack-ownerless", action="store_true", help="Leave reviewed ownerless rows untouched")
    args = parser.parse_args()
    if args.apply and (args.expected_count is None or args.expected_count < 0):
        parser.error("--apply requires a nonnegative --expected-count from the dry run")

    with SessionLocal() as db:
        eligible, _, _ = inventory(db)
        report = audit(db)
    print(f"Eligible owned portfolios: {len(report['eligible_ids'])}")
    print(f"Ownerless portfolios with holdings left untouched: {len(report['ownerless_ids'])}")
    print(f"Inconsistent portfolios needing review: {len(report['inconsistent_ids'])}")
    print(f"Revisioned portfolios with projection mismatch: {len(report['projection_mismatch_ids'])}")
    if args.audit:
        print(json.dumps(report, sort_keys=True))
    if not args.apply:
        print("Dry run only; no rows changed.")
        return
    if report["inconsistent_ids"] or report["projection_mismatch_ids"]:
        parser.error("Resolve inconsistent revisions or visible holdings before applying backfill")
    if report["ownerless_ids"] and not args.ack_ownerless:
        parser.error("Review ownerless IDs with --audit, then use --ack-ownerless to leave them untouched")
    if args.expected_count != len(eligible):
        parser.error("Eligible count changed; rerun dry run and review before applying")

    completed = 0
    for portfolio_id, user_id in eligible:
        with SessionLocal.begin() as db:
            revision = RevisionService(db, user_id=user_id).backfill(portfolio_id=portfolio_id)
            if revision is not None:
                completed += 1
    print(f"Backfilled portfolios: {completed}")


if __name__ == "__main__":
    main()
