"""Backfill W3 revisions from owned legacy holdings, one portfolio per transaction.

Run from backend/ or the app container:
python -m app.commands.backfill_portfolio_revisions
"""

import argparse

from sqlalchemy import exists, func, select

from app.db.database import SessionLocal
from app.models.portfolio import Holding, Portfolio
from app.models.revision import PortfolioRevision
from app.services.revision_service import RevisionService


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
        *pending, Portfolio.user_id.is_not(None), has_revision,
    ))
    return eligible, ownerless, inconsistent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true", help="Write the revisions")
    parser.add_argument("--expected-count", type=int, help="Required with --apply; must match dry-run count")
    args = parser.parse_args()
    if args.apply and (args.expected_count is None or args.expected_count < 0):
        parser.error("--apply requires a nonnegative --expected-count from the dry run")

    with SessionLocal() as db:
        eligible, ownerless, inconsistent = inventory(db)
    print(f"Eligible owned portfolios: {len(eligible)}")
    print(f"Ownerless portfolios with holdings left untouched: {ownerless}")
    print(f"Inconsistent portfolios needing review: {inconsistent}")
    if not args.apply:
        print("Dry run only; no rows changed.")
        return
    if inconsistent:
        parser.error("Resolve inconsistent portfolios before applying backfill")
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
