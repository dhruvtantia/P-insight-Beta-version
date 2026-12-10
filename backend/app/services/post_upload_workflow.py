"""Compatibility adapter for callers predating atomic revision/job acceptance."""
from dataclasses import dataclass
from typing import Literal, Sequence

from app.core.config import settings
from app.schemas.portfolio import HoldingBase


@dataclass(frozen=True)
class UploadCompleted:
    portfolio_id: int
    holdings: Sequence[HoldingBase]
    filename: str
    source: Literal['uploaded'] = 'uploaded'
    user_id: int | None = None
    revision_id: int | None = None


class PostUploadWorkflow:
    def __init__(self, background_tasks, db_factory, enrichment_task=None):
        self.db_factory = db_factory

    def run(self, event: UploadCompleted):
        if not settings.UPLOAD_SCHEDULE_ENRICHMENT or event.user_id is None or event.revision_id is None:
            return
        from app.services.durable_jobs import JobQueue
        with self.db_factory.begin() as db:
            queue = JobQueue(db)
            queue._owner(event.user_id)
            queue.enqueue(portfolio_id=event.portfolio_id, revision_id=event.revision_id, user_id=event.user_id)
