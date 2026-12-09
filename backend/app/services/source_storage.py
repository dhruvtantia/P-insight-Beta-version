"""Transactional local storage adapter. Keys are identifiers, never public URLs.

Using the caller's database transaction avoids filesystem/database split commits.
Deployment, encryption, backup and India residency remain operational gates.
"""

from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.source_blob import SourceBlob


class DatabaseSourceStorage:
    def __init__(self, db: Session, *, user_id: int):
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            raise ValueError("Authenticated owner is required")
        self.db = db
        self.user_id = user_id

    def put(self, content: bytes) -> str:
        if not self.db.in_transaction():
            raise ValueError("Source storage requires a caller-owned transaction")
        if not content or len(content) > settings.UPLOAD_MAX_FILE_BYTES:
            raise ValueError("Source bytes exceed storage bounds")
        key = f"db:{uuid4().hex}"
        self.db.add(SourceBlob(storage_key=key, user_id=self.user_id, content=content))
        self.db.flush()
        return key

    def read(self, key: str) -> bytes | None:
        return self.db.scalar(select(SourceBlob.content).where(
            SourceBlob.storage_key == key, SourceBlob.user_id == self.user_id,
        ))

    def delete(self, key: str) -> None:
        if not self.db.in_transaction():
            raise ValueError("Source removal requires a caller-owned transaction")
        self.db.execute(delete(SourceBlob).where(
            SourceBlob.storage_key == key, SourceBlob.user_id == self.user_id,
        ))
