"""Durable account requests and server-side access-token rejection."""

from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, LargeBinary, text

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

    attempts = Column(Integer, nullable=False, default=0, server_default='0')
    lease_token = Column(String(32), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True)
    available_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    reason = Column(String(64), nullable=True)


class RevokedAccessToken(Base):
    __tablename__ = "revoked_access_tokens"

    token_digest = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    revoked_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))


class AccountCommandReceipt(Base):
    __tablename__ = 'account_command_receipts'
    __table_args__ = (Index('uq_account_owner_command', 'user_id', 'command_key', unique=True),)
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    command_key = Column(String(128), nullable=False)
    operation = Column(String(64), nullable=False)
    request_id = Column(Integer, ForeignKey('account_requests.id', ondelete='CASCADE'), nullable=False)


class AccountExport(Base):
    __tablename__ = 'account_exports'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    request_id = Column(Integer, ForeignKey('account_requests.id', ondelete='CASCADE'), nullable=False, unique=True)
    content = Column(LargeBinary, nullable=False)
    sha256_digest = Column(String(64), nullable=False)
    byte_size = Column(Integer, nullable=False)
    expires_at = Column(DateTime(timezone=True), nullable=False, index=True)


class AccountErasure(Base):
    __tablename__ = 'account_erasures'
    subject_digest = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, unique=True)
    erased_at = Column(DateTime(timezone=True), nullable=False)


class AccountAudit(Base):
    __tablename__ = 'account_audit'
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    request_id = Column(Integer, ForeignKey('account_requests.id', ondelete='CASCADE'), nullable=False)
    event = Column(String(32), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
