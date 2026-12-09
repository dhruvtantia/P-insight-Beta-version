"""Private source bytes; access only through the owner-scoped storage adapter."""

from sqlalchemy import Column, ForeignKey, Integer, LargeBinary, String

from app.db.database import Base


class SourceBlob(Base):
    __tablename__ = "source_blobs"

    storage_key = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id"), nullable=False, index=True)
    content = Column(LargeBinary, nullable=False)
