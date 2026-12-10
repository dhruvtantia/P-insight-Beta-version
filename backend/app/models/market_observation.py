"""Owned immutable normalized observations; accepted uploads do not need a job."""
from datetime import datetime, timezone
from sqlalchemy import Column, Integer, String, JSON, DateTime, ForeignKey, UniqueConstraint
from app.db.database import Base


class MarketObservation(Base):
    __tablename__ = "market_observations"
    __table_args__ = (
        UniqueConstraint(
            "revision_id", "stage_key", "subject", name="uq_market_revision_stage_subject"
        ),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    portfolio_id = Column(
        Integer, ForeignKey("portfolios.id", ondelete="CASCADE"), nullable=False, index=True
    )
    revision_id = Column(
        Integer,
        ForeignKey("portfolio_revisions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    job_id = Column(
        Integer, ForeignKey("durable_jobs.id", ondelete="CASCADE"), nullable=True, index=True
    )
    stage_id = Column(Integer, ForeignKey("job_stages.id", ondelete="CASCADE"), nullable=True)
    stage_key = Column(String(64), nullable=False)
    subject = Column(String(64), nullable=False)
    ticker = Column(String(20), nullable=False)
    kind = Column(String(16), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc)
    )
