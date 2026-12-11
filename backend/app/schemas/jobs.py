"""Public job status excludes lease tokens, raw provider payloads and exceptions."""
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

JobState = Literal['queued', 'running', 'retrying', 'succeeded', 'partial', 'failed', 'cancelled', 'superseded']
JobReason = Literal['provider_disabled', 'provider_timeout', 'provider_failed', 'lease_expired',
                    'attempts_exhausted', 'user_cancelled', 'revision_superseded', 'projection_mismatch',
                    'invalid_stage_output', 'owner_disabled', 'dependency_failed']


class StageStatus(BaseModel):
    name: str
    state: JobState
    attempts: int
    reason: JobReason | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None


class DurableJobStatus(BaseModel):
    job_id: int
    portfolio_id: int
    revision_id: int
    run_number: int
    state: JobState
    reason: JobReason | None = None
    attempts: int
    max_attempts: int
    stage_counts: dict[str, int]
    stages: list[StageStatus]
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    heartbeat_at: datetime | None = None
    next_attempt_at: datetime | None = None
    can_cancel: bool
    can_retry: bool


class RetryJobRequest(BaseModel):
    command_id: str = Field(min_length=1, max_length=128, pattern=r'^[A-Za-z0-9][A-Za-z0-9:_.-]*$')
