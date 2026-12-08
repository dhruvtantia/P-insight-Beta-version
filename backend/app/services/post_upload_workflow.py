"""
Post-upload workflow
--------------------
Coordinates side effects that happen after the base portfolio has been persisted.

The upload endpoint owns request parsing, row validation, and DB persistence.
This workflow owns downstream availability and background work:
  - schedule enrichment, price refresh, quant pre-warm, and history build.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Callable, Literal, Sequence

from fastapi import BackgroundTasks

from app.schemas.portfolio import HoldingBase
from app.services.upload_v2_service import run_background_enrichment

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class UploadCompleted:
    portfolio_id: int
    holdings:     Sequence[HoldingBase]
    filename:     str
    source:       Literal["uploaded"] = "uploaded"
    user_id:      int | None = None
    revision_id:  int | None = None


class PostUploadWorkflow:
    def __init__(
        self,
        background_tasks: BackgroundTasks,
        db_factory: Callable,
        enrichment_task: Callable = run_background_enrichment,
    ):
        self.background_tasks = background_tasks
        self.db_factory = db_factory
        self.enrichment_task = enrichment_task

    def run(self, event: UploadCompleted) -> None:
        """Run all post-upload side effects. Non-critical failures are logged."""
        self._schedule_background_enrichment(event)

    def _schedule_background_enrichment(self, event: UploadCompleted) -> None:
        try:
            revision_context = (
                {"expected_user_id": event.user_id, "expected_revision_id": event.revision_id}
                if event.revision_id is not None else {}
            )
            self.background_tasks.add_task(
                self.enrichment_task,
                event.portfolio_id,
                list(event.holdings),
                self.db_factory,
                **revision_context,
            )
            logger.info(
                "Scheduled post-upload enrichment for portfolio_id=%s (%d holdings)",
                event.portfolio_id,
                len(event.holdings),
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Could not schedule post-upload enrichment (non-fatal): %s", exc)
