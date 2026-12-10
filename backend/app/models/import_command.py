"""Owner-scoped accepted command receipts, retained as tombstones after delete."""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint

from app.db.database import Base


class ImportCommand(Base):
    __tablename__ = 'import_commands'
    __table_args__ = (UniqueConstraint('owner_scope', 'command_key', name='uq_import_command_scope_key'),)

    id = Column(Integer, primary_key=True)
    owner_scope = Column(String(32), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=True, index=True)
    command_key = Column(String(128), nullable=False)
    fingerprint = Column(String(64), nullable=False)
    portfolio_id = Column(Integer, ForeignKey('portfolios.id', ondelete='SET NULL'), nullable=True, index=True)
    revision_id = Column(Integer, nullable=True)
    result = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(timezone.utc))
