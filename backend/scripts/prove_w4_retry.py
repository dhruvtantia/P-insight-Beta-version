"""Synthetic-only PostgreSQL proof for concurrent W4 import retries."""

from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import uuid4

from sqlalchemy import func, select

from app.db.database import SessionLocal, engine
from app.local_runtime import validate_local
from app.models.portfolio import Holding, Portfolio
from app.models.revision import PortfolioRevision
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.upload_v2_service import persist_base_portfolio


def main() -> None:
    validate_local()
    if engine.dialect.name != "postgresql":
        raise RuntimeError("This proof requires synthetic-only PostgreSQL")

    marker = uuid4().hex
    with SessionLocal() as db:
        user = User(supabase_user_id=f"w4-proof-{marker}")
        db.add(user)
        db.commit()
        user_id = user.id

    holdings = [HoldingBase(
        ticker="TESTW4", name="Synthetic holding", quantity=3,
        average_cost=100, current_price=110, sector="Technology",
    )]
    content = b"ticker,name,quantity,average_cost,current_price,sector\nTESTW4,Synthetic holding,3,100,110,Technology\n"
    barrier = Barrier(2)

    def confirm() -> tuple[int, int | None, bool]:
        with SessionLocal() as db:
            barrier.wait(timeout=10)
            return persist_base_portfolio(
                holdings, "synthetic.csv", db, user_id=user_id,
                source_content=content, idempotency_key=f"w4-proof-{marker}",
            )

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(confirm)
        second = pool.submit(confirm)
        results = [first.result(timeout=30), second.result(timeout=30)]

    assert results[0][:2] == results[1][:2], results
    assert sorted(result[2] for result in results) == [False, True], results
    with SessionLocal() as db:
        portfolio_count = db.scalar(select(func.count()).select_from(Portfolio).where(Portfolio.user_id == user_id))
        revision_count = db.scalar(select(func.count()).select_from(PortfolioRevision).where(PortfolioRevision.user_id == user_id))
        holding_count = db.scalar(select(func.count()).select_from(Holding).where(Holding.portfolio_id == results[0][0]))
    assert (portfolio_count, revision_count, holding_count) == (1, 1, 1)
    print(f"W4 PostgreSQL concurrent retry passed: portfolio={results[0][0]}, results={results}")


if __name__ == "__main__":
    main()
