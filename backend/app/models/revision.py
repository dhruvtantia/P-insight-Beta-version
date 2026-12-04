"""Append-only portfolio source and accepted revision records."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from app.db.database import Base


class SourceObject(Base):
    __tablename__ = "source_objects"
    __table_args__ = (UniqueConstraint("user_id", "sha256_digest", name="uq_source_owner_digest"),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    sha256_digest = Column(String(64), nullable=False)
    filename = Column(String(255), nullable=False)
    media_type = Column(String(100), nullable=False)
    byte_size = Column(Integer, nullable=False)
    storage_key = Column(String(512), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class PortfolioRevision(Base):
    __tablename__ = "portfolio_revisions"
    __table_args__ = (
        UniqueConstraint("portfolio_id", "number", name="uq_portfolio_revision_number"),
        UniqueConstraint("user_id", "idempotency_key", name="uq_revision_owner_command"),
    )

    id = Column(Integer, primary_key=True)
    portfolio_id = Column(Integer, ForeignKey("portfolios.id"), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    number = Column(Integer, nullable=False)
    source_object_id = Column(Integer, ForeignKey("source_objects.id"), nullable=False)
    idempotency_key = Column(String(128), nullable=False)
    accepted_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class HoldingRevision(Base):
    __tablename__ = "holding_revisions"
    __table_args__ = (UniqueConstraint("revision_id", "ordinal", name="uq_holding_revision_ordinal"),)

    id = Column(Integer, primary_key=True)
    revision_id = Column(Integer, ForeignKey("portfolio_revisions.id"), nullable=False, index=True)
    ordinal = Column(Integer, nullable=False)
    payload = Column(JSON, nullable=False)
