"""Transactional PostgreSQL queue/outbox, bounded leases and fenced publication."""
from dataclasses import dataclass
from datetime import timedelta, timezone
from hashlib import sha256
from uuid import uuid4

from sqlalchemy import delete, func, select

from app.core.config import settings
from app.models.jobs import DurableJob, JobStage, OutboxEvent, JobObservation
from app.models.portfolio import Portfolio, Holding
from app.models.revision import PortfolioRevision, HoldingRevision
from app.models.user import User
from app.services.import_lock import lock_import_owner
from app.services.revision_service import verify_active_projection

STAGES = ('enrichment', 'prices', 'history', 'finalize')
TERMINAL = {'succeeded', 'partial', 'failed', 'cancelled', 'superseded'}
REASONS = {'provider_disabled', 'provider_timeout', 'provider_failed', 'lease_expired',
           'attempts_exhausted', 'user_cancelled', 'revision_superseded', 'projection_mismatch',
           'invalid_stage_output', 'owner_disabled', 'dependency_failed'}


class JobConflict(ValueError):
    pass


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def safe_reason(value):
    return value if isinstance(value, str) and value in REASONS else 'provider_failed'


@dataclass(frozen=True)
class Lease:
    job_id: int
    user_id: int
    portfolio_id: int
    revision_id: int
    stage_id: int
    stage: str
    token: str


class JobQueue:
    def __init__(self, db, *, clock=None):
        self.db = db
        self.clock = clock

    def now(self):
        if self.clock:
            return aware(self.clock())
        expression = func.clock_timestamp() if self.db.bind.dialect.name == 'postgresql' else func.current_timestamp()
        return aware(self.db.scalar(select(expression)))

    def _owner(self, user_id, *, allow_disabled=False):
        if self.db.bind.dialect.name == 'sqlite':
            connection = self.db.connection()
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql('BEGIN IMMEDIATE')
        lock_import_owner(self.db, user_id=user_id, allow_disabled=allow_disabled)

    def _locked(self, job_id, user_id=None):
        query = select(DurableJob.user_id, DurableJob.portfolio_id).where(DurableJob.id == job_id)
        if user_id is not None:
            query = query.where(DurableJob.user_id == user_id)
        candidate = self.db.execute(query).first()
        if candidate is None:
            return None, None
        self._owner(candidate.user_id, allow_disabled=True)
        portfolio = self.db.scalar(select(Portfolio).where(
            Portfolio.id == candidate.portfolio_id, Portfolio.user_id == candidate.user_id,
        ).with_for_update().execution_options(populate_existing=True))
        job = self.db.scalar(select(DurableJob).where(DurableJob.id == job_id).with_for_update()
                             .execution_options(populate_existing=True))
        return job, portfolio

    def stages(self, job_id):
        return list(self.db.scalars(select(JobStage).where(JobStage.job_id == job_id)
                                    .order_by(JobStage.ordinal)))

    def _current(self, job, portfolio):
        if portfolio is None or portfolio.active_revision_id != job.revision_id or portfolio.user_id != job.user_id:
            return False
        revision = self.db.get(PortfolioRevision, job.revision_id)
        latest = self.db.scalar(select(func.max(DurableJob.run_number)).where(DurableJob.revision_id == job.revision_id))
        return bool(revision and revision.user_id == job.user_id and revision.portfolio_id == portfolio.id
                    and latest == job.run_number)

    def _end(self, job, state, reason, now):
        job.state, job.reason, job.finished_at = state, reason, now
        job.lease_token = job.lease_expires_at = None
        for stage in self.stages(job.id):
            if stage.state not in TERMINAL:
                stage.state = state if state in {'cancelled', 'superseded'} else 'cancelled'
                stage.reason, stage.finished_at = reason, now

    def supersede(self, portfolio_id, revision_id):
        now = self.now()
        for job in self.db.scalars(select(DurableJob).where(
            DurableJob.portfolio_id == portfolio_id, DurableJob.revision_id != revision_id,
            DurableJob.state.not_in(TERMINAL),
        ).with_for_update()):
            self._end(job, 'superseded', 'revision_superseded', now)
        self.db.flush()

    def enqueue(self, *, portfolio_id, revision_id, user_id, command_key=None, run_number=1, retry_parent_id=None):
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            raise JobConflict('An authenticated job owner is required')
        self._owner(user_id)
        revision = self.db.get(PortfolioRevision, revision_id)
        portfolio = self.db.scalar(select(Portfolio).where(Portfolio.id == portfolio_id).with_for_update())
        if (revision is None or portfolio is None or revision.user_id != user_id
                or revision.portfolio_id != portfolio_id or portfolio.user_id != user_id
                or portfolio.active_revision_id != revision_id):
            raise JobConflict('Job requires the current owned accepted revision')
        existing = self.db.scalar(select(DurableJob).where(
            DurableJob.revision_id == revision_id, DurableJob.run_number == run_number,
        ))
        if existing:
            return existing
        now = self.now()
        job = DurableJob(user_id=user_id, portfolio_id=portfolio_id, revision_id=revision_id,
                         run_number=run_number, retry_parent_id=retry_parent_id,
                         command_key=command_key or f'revision:{revision_id}:initial',
                         state='queued', available_at=now, created_at=now, attempts=0)
        self.db.add(job)
        self.db.flush()
        for ordinal, name in enumerate(STAGES):
            self.db.add(JobStage(job_id=job.id, user_id=user_id, revision_id=revision_id,
                                name=name, ordinal=ordinal, state='queued', attempts=0))
        self.db.add(OutboxEvent(job_id=job.id, user_id=user_id, revision_id=revision_id, created_at=now))
        self.db.flush()
        return job

    def dispatch(self, *, limit=1):
        # One owner per transaction: never acquire a second owner's lock while
        # retaining the first. Call again in a new transaction to drain batches.
        limit = min(limit, 1)
        candidates = list(self.db.scalars(select(OutboxEvent.job_id).where(
            OutboxEvent.dispatched_at.is_(None),
        ).order_by(OutboxEvent.id).limit(limit)))
        count = 0
        for job_id in candidates:
            job, portfolio = self._locked(job_id)
            if job is None:
                continue
            event = self.db.scalar(select(OutboxEvent).where(OutboxEvent.job_id == job_id).with_for_update()
                                   .execution_options(populate_existing=True))
            if event is None or event.dispatched_at is not None:
                continue
            now = self.now()
            if not self._current(job, portfolio) and job.state not in TERMINAL:
                self._end(job, 'superseded', 'revision_superseded', now)
            job.dispatched_at = event.dispatched_at = now
            event.attempts += 1
            count += 1
        self.db.flush()
        return count

    def claim(self):
        now = self.now()
        candidates = list(self.db.scalars(select(DurableJob.id).where(
            DurableJob.state.in_(('queued', 'retrying')), DurableJob.dispatched_at.is_not(None),
            DurableJob.available_at <= now,
        ).order_by(DurableJob.available_at, DurableJob.id).limit(1)))
        for job_id in candidates:
            job, portfolio = self._locked(job_id)
            now = self.now()
            if job is None or job.state not in ('queued', 'retrying') or aware(job.available_at) > now:
                continue
            if not self._current(job, portfolio):
                self._end(job, 'superseded', 'revision_superseded', now)
                continue
            if self.db.get(User, job.user_id).is_disabled:
                self._end(job, 'cancelled', 'owner_disabled', now)
                continue
            try:
                verify_active_projection(self.db, portfolio, list(self.db.scalars(select(Holding).where(Holding.portfolio_id == portfolio.id))))
            except RuntimeError:
                self._end(job, 'failed', 'projection_mismatch', now)
                continue
            stage = next((stage for stage in self.stages(job.id) if stage.state not in TERMINAL), None)
            if stage is None:
                continue
            # A restart may lower the configured budget while a retry waits.
            # Never execute an additional attempt beyond that current limit.
            if stage.attempts >= settings.JOB_MAX_ATTEMPTS:
                self._failure(job, stage, 'attempts_exhausted', now)
                continue
            stage.state, stage.started_at = 'running', now
            stage.attempts += 1
            job.state, job.lease_token = 'running', uuid4().hex
            job.started_at = job.started_at or now
            job.attempts += 1
            job.heartbeat_at, job.lease_expires_at = now, now + timedelta(seconds=settings.JOB_LEASE_SECONDS)
            self.db.flush()
            return Lease(job.id, job.user_id, job.portfolio_id, job.revision_id, stage.id, stage.name, job.lease_token)
        self.db.flush()
        return None

    def _fence(self, lease):
        job, portfolio = self._locked(lease.job_id, lease.user_id)
        now = self.now()
        if (job is None or job.state != 'running' or job.lease_token != lease.token
                or job.revision_id != lease.revision_id or job.portfolio_id != lease.portfolio_id
                or job.lease_expires_at is None or aware(job.lease_expires_at) <= now):
            return None, None, now
        if not self._current(job, portfolio):
            self._end(job, 'superseded', 'revision_superseded', now)
            return None, None, now
        if self.db.get(User, job.user_id).is_disabled:
            self._end(job, 'cancelled', 'owner_disabled', now)
            return None, None, now
        stage = self.db.scalar(select(JobStage).where(
            JobStage.id == lease.stage_id, JobStage.job_id == job.id, JobStage.user_id == job.user_id,
            JobStage.revision_id == job.revision_id, JobStage.name == lease.stage, JobStage.state == 'running',
        ).with_for_update().execution_options(populate_existing=True))
        return job if stage else None, stage, now

    def heartbeat(self, lease):
        job, stage, now = self._fence(lease)
        if job is None:
            return False
        job.heartbeat_at, job.lease_expires_at = now, now + timedelta(seconds=settings.JOB_LEASE_SECONDS)
        self.db.flush()
        return True

    def inputs(self, lease):
        job, stage, _ = self._fence(lease)
        if job is None:
            return None
        rows = self.db.scalars(select(HoldingRevision).where(HoldingRevision.revision_id == job.revision_id)
                               .order_by(HoldingRevision.ordinal))
        return [row.payload for row in rows]

    def _failure(self, job, stage, reason, now):
        stage.reason = safe_reason(reason)
        job.reason = stage.reason
        job.lease_token = job.lease_expires_at = None
        if stage.attempts >= settings.JOB_MAX_ATTEMPTS:
            stage.state, stage.finished_at = 'failed', now
            self._end(job, 'failed', stage.reason, now)
            if stage.name=='prices':
                from app.market_data.storage import record_price_failure
                record_price_failure(self.db,job,stage,stage.reason,now)
            for holding in self.db.scalars(select(Holding).where(Holding.portfolio_id == job.portfolio_id)):
                if holding.enrichment_status == 'pending':
                    holding.enrichment_status, holding.failure_reason = 'failed', 'Enrichment incomplete. Check the ticker format or retry later.'
        else:
            job.state = stage.state = 'retrying'
            delay = min(settings.JOB_MAX_BACKOFF_SECONDS, settings.JOB_BACKOFF_SECONDS * 2 ** (stage.attempts - 1))
            job.available_at = now + timedelta(seconds=delay)

    def fail(self, lease, reason='provider_failed'):
        job, stage, now = self._fence(lease)
        if job is None:
            return False
        self._failure(job, stage, reason, now)
        self.db.flush()
        return True

    def recover(self, *, limit=1):
        limit = min(limit, 1)
        now = self.now()
        ids = list(self.db.scalars(select(DurableJob.id).where(
            DurableJob.state == 'running', DurableJob.lease_expires_at <= now,
        ).limit(limit)))
        recovered = 0
        for job_id in ids:
            job, portfolio = self._locked(job_id)
            now = self.now()
            if job is None or job.state != 'running' or aware(job.lease_expires_at) > now:
                continue
            if not self._current(job, portfolio):
                self._end(job, 'superseded', 'revision_superseded', now)
            elif self.db.get(User, job.user_id).is_disabled:
                self._end(job, 'cancelled', 'owner_disabled', now)
            else:
                stage = next((s for s in self.stages(job.id) if s.state == 'running'), None)
                if stage:
                    self._failure(job, stage, 'lease_expired', now)
            recovered += 1
        self.db.flush()
        return recovered

    def publish(self, lease, result):
        # Validate before touching projections; no provider callback executes in
        # this transaction. The publisher is owned by the worker module.
        from app.services.job_effects import validate_result, apply_result
        validated = validate_result(lease.stage, result)
        job, stage, now = self._fence(lease)
        if job is None:
            return False
        portfolio = self.db.get(Portfolio, job.portfolio_id)
        verify_active_projection(self.db, portfolio, list(self.db.scalars(select(Holding).where(Holding.portfolio_id == portfolio.id))))
        summary = apply_result(self.db, lease, validated, now)
        stage.state, stage.reason = validated['state'], validated.get('reason')
        stage.result, stage.finished_at = summary, now
        job.lease_token = job.lease_expires_at = None
        self.db.flush()
        stages = self.stages(job.id)
        if all(s.state in TERMINAL for s in stages):
            job.state = 'partial' if any(s.state == 'partial' for s in stages) else 'succeeded'
            job.finished_at = now
            job.reason = next((s.reason for s in stages if s.reason), None)
        else:
            job.state, job.available_at, job.reason = 'queued', now, None
        self.db.flush()
        return True

    def owned(self, job_id, *, user_id):
        if not isinstance(user_id, int) or isinstance(user_id, bool) or user_id <= 0:
            return None
        return self.db.scalar(select(DurableJob).where(DurableJob.id == job_id, DurableJob.user_id == user_id))

    def cancel(self, job_id, *, user_id):
        if self.owned(job_id, user_id=user_id) is None:
            return None
        job, portfolio = self._locked(job_id, user_id)
        if job is None:
            return None
        if job.state not in TERMINAL:
            self._end(job, 'cancelled', 'user_cancelled', self.now())
        self.db.flush()
        return job

    def retry(self, job_id, *, user_id, command_id):
        from app.services.upload_file_utils import validate_import_command_id
        validate_import_command_id(command_id)
        if not command_id:
            raise JobConflict('A retry command ID is required')
        if self.owned(job_id, user_id=user_id) is None:
            return None
        job, portfolio = self._locked(job_id, user_id)
        if job is None:
            return None
        key = 'retry:' + sha256(command_id.encode()).hexdigest()
        previous = self.db.scalar(select(DurableJob).where(DurableJob.user_id == user_id, DurableJob.command_key == key))
        if previous:
            if previous.retry_parent_id != job_id or not self._current(previous, portfolio):
                raise JobConflict('Retry command was changed or superseded')
            return previous
        if not self._current(job, portfolio) or job.state not in {'failed', 'partial', 'cancelled'}:
            raise JobConflict('Only the current incomplete terminal run can be retried')
        if job.run_number >= settings.JOB_MAX_RUNS:
            raise JobConflict('Manual retry limit reached')
        retry = self.enqueue(portfolio_id=job.portfolio_id, revision_id=job.revision_id, user_id=user_id,
                             run_number=job.run_number + 1, retry_parent_id=job.id, command_key=key)
        from app.models.history import PortfolioHistory
        self.db.execute(delete(PortfolioHistory).where(PortfolioHistory.portfolio_id == job.portfolio_id))
        return retry


def remove_portfolio_jobs(db, portfolio_id):
    ids = list(db.scalars(select(DurableJob.id).where(DurableJob.portfolio_id == portfolio_id)))
    if ids:
        from app.models.market_observation import MarketObservation
        db.execute(delete(MarketObservation).where(MarketObservation.job_id.in_(ids)))
        for model in (JobObservation, OutboxEvent, JobStage):
            db.execute(delete(model).where(model.job_id.in_(ids)))
        db.execute(delete(DurableJob).where(DurableJob.id.in_(ids)))
