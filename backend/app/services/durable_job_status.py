"""Durable status projections shared by HTTP and history reads."""
from collections import Counter

from sqlalchemy import select

from app.core.config import settings
from app.models.jobs import DurableJob, JobStage, JobObservation
from app.models.portfolio import Portfolio
from app.schemas.jobs import DurableJobStatus, StageStatus
from app.services.durable_jobs import TERMINAL, REASONS, aware


def latest_job(db, portfolio):
    if portfolio is None or portfolio.active_revision_id is None or portfolio.user_id is None:
        return None
    return db.scalar(select(DurableJob).where(
        DurableJob.portfolio_id == portfolio.id, DurableJob.user_id == portfolio.user_id,
        DurableJob.revision_id == portfolio.active_revision_id,
    ).order_by(DurableJob.run_number.desc()).limit(1))


def status(db, job):
    stages = list(db.scalars(select(JobStage).where(JobStage.job_id == job.id).order_by(JobStage.ordinal)))
    current = latest_job(db, db.get(Portfolio, job.portfolio_id))
    is_current = current is not None and current.id == job.id
    return DurableJobStatus(
        job_id=job.id, portfolio_id=job.portfolio_id, revision_id=job.revision_id,
        run_number=job.run_number, state=job.state, attempts=job.attempts,
        max_attempts=settings.JOB_MAX_ATTEMPTS, reason=job.reason if job.reason in REASONS else None,
        stage_counts=dict(Counter(s.state for s in stages)),
        stages=[StageStatus(name=s.name, state=s.state, attempts=s.attempts,
            reason=s.reason if s.reason in REASONS else None,
            started_at=aware(s.started_at) if s.started_at else None,
            finished_at=aware(s.finished_at) if s.finished_at else None) for s in stages],
        created_at=aware(job.created_at), started_at=aware(job.started_at) if job.started_at else None,
        finished_at=aware(job.finished_at) if job.finished_at else None,
        heartbeat_at=aware(job.heartbeat_at) if job.heartbeat_at else None,
        next_attempt_at=aware(job.available_at) if job.state == 'retrying' else None,
        can_cancel=is_current and job.state not in TERMINAL,
        can_retry=is_current and job.state in {'partial', 'failed', 'cancelled'} and job.run_number < settings.JOB_MAX_RUNS,
    )


def history_status(db, portfolio_id):
    job = latest_job(db, db.get(Portfolio, portfolio_id))
    if job is None:
        return None
    stage = db.scalar(select(JobStage).where(JobStage.job_id == job.id, JobStage.name == 'history'))
    # A terminal job cannot leave a waiting stage looking like active work.
    state = stage.state if stage else 'failed'
    mapped = 'done' if state == 'succeeded' else ('failed' if state in TERMINAL else 'building')
    count = (stage.result or {}).get('effects', 0) if stage else 0
    synthetic = bool(stage and (stage.result or {}).get('source') == 'synthetic')
    return {'status': mapped, 'rows_written': count, 'benchmark_rows': count if synthetic else 0,
            'error': None if mapped != 'failed' else 'History is unavailable for this run.',
            'note': 'Synthetic test observations; not market data.' if synthetic else 'Live providers are disabled; no history is invented.',
            'started_at': aware(stage.started_at).isoformat() if stage and stage.started_at else None,
            'finished_at': aware(stage.finished_at).isoformat() if stage and stage.finished_at else None}


def _history_observations(db, portfolio_id):
    job = latest_job(db, db.get(Portfolio, portfolio_id))
    if job is None:
        return None
    return list(db.scalars(select(JobObservation).join(JobStage, JobObservation.stage_id == JobStage.id).where(
        JobObservation.job_id == job.id, JobObservation.user_id == job.user_id,
        JobObservation.revision_id == job.revision_id, JobStage.name == 'history',
        JobStage.state.in_(('succeeded', 'partial')),
    ).order_by(JobObservation.subject)))


def history_points(db, portfolio_id):
    observations = _history_observations(db, portfolio_id)
    if observations is None:
        return None
    return [{'date': row.payload['date'], 'total_value': row.payload['total_value']} for row in observations]


def benchmark_points(db, portfolio_id, ticker):
    observations = _history_observations(db, portfolio_id)
    if observations is None:
        return None
    return [{'date': row.payload['date'], 'close_price': row.payload['benchmark']}
            for row in observations] if ticker == '^NSEI' else []
