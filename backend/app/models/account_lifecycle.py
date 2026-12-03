"""Durable account requests and server-side access-token rejection."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, text

from app.db.database import Base


class AccountRequest(Base):
    __tablename__ = "account_requests"
    __table_args__ = (Index(
        "uq_active_account_request", "user_id", "kind", unique=True,
        postgresql_where=text("status IN ('pending', 'processing')"),
        sqlite_where=text("status IN ('pending', 'processing')"),
    ),)

    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    kind = Column(String(16), nullable=False)
    status = Column(String(16), nullable=False, default="pending")
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class RevokedAccessToken(Base):
    __tablename__ = "revoked_access_tokens"

    token_digest = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
