"""Durable owner/revision-scoped work and idempotent stage effects."""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Integer, JSON, String, UniqueConstraint, CheckConstraint

from app.db.database import Base

STATES = ('queued', 'running', 'retrying', 'succeeded', 'partial', 'failed', 'cancelled', 'superseded')
_STATE_SQL = 'state IN (' + ','.join(repr(state) for state in STATES) + ')'


def utcnow():
    return datetime.now(timezone.utc)


class DurableJob(Base):
    __tablename__ = 'durable_jobs'
    __table_args__ = (
        UniqueConstraint('revision_id', 'run_number', name='uq_job_revision_run'),
        UniqueConstraint('user_id', 'command_key', name='uq_job_owner_command'),
        CheckConstraint(_STATE_SQL, name='ck_job_state'),
    )
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    portfolio_id = Column(Integer, ForeignKey('portfolios.id', ondelete='CASCADE'), nullable=False, index=True)
    revision_id = Column(Integer, ForeignKey('portfolio_revisions.id', ondelete='CASCADE'), nullable=False, index=True)
    run_number = Column(Integer, nullable=False, default=1)
    retry_parent_id = Column(Integer, nullable=True)
    command_key = Column(String(128), nullable=False)
    state = Column(String(16), nullable=False, default='queued', index=True)
    attempts = Column(Integer, nullable=False, default=0)
    available_at = Column(DateTime(timezone=True), nullable=False, default=utcnow, index=True)
    lease_token = Column(String(32), nullable=True)
    lease_expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    heartbeat_at = Column(DateTime(timezone=True), nullable=True)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    reason = Column(String(64), nullable=True)


class JobStage(Base):
    __tablename__ = 'job_stages'
    __table_args__ = (UniqueConstraint('job_id', 'name', name='uq_stage_job_name'),
                      CheckConstraint(_STATE_SQL, name='ck_stage_state'))
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey('durable_jobs.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    revision_id = Column(Integer, ForeignKey('portfolio_revisions.id', ondelete='CASCADE'), nullable=False)
    name = Column(String(24), nullable=False)
    ordinal = Column(Integer, nullable=False)
    state = Column(String(16), nullable=False, default='queued')
    attempts = Column(Integer, nullable=False, default=0)
    started_at = Column(DateTime(timezone=True), nullable=True)
    finished_at = Column(DateTime(timezone=True), nullable=True)
    reason = Column(String(64), nullable=True)
    result = Column(JSON, nullable=True)


class OutboxEvent(Base):
    __tablename__ = 'job_outbox'
    __table_args__ = (UniqueConstraint('job_id', name='uq_outbox_job'),)
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey('durable_jobs.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    revision_id = Column(Integer, ForeignKey('portfolio_revisions.id', ondelete='CASCADE'), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, default=0)


class JobObservation(Base):
    __tablename__ = 'job_observations'
    __table_args__ = (UniqueConstraint('stage_id', 'subject', name='uq_observation_stage_subject'),)
    id = Column(Integer, primary_key=True)
    job_id = Column(Integer, ForeignKey('durable_jobs.id', ondelete='CASCADE'), nullable=False, index=True)
    stage_id = Column(Integer, ForeignKey('job_stages.id', ondelete='CASCADE'), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id'), nullable=False, index=True)
    revision_id = Column(Integer, ForeignKey('portfolio_revisions.id', ondelete='CASCADE'), nullable=False, index=True)
    subject = Column(String(64), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=utcnow)
