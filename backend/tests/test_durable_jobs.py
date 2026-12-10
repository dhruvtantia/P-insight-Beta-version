"""W5 state-machine, transactional, ownership and fenced-effect contracts."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.core.auth import get_current_user_id
from app.core.config import Settings, settings
from app.db.database import SessionLocal
from app.jobs_executor import execute_stage
from app.main import app
from app.models.jobs import DurableJob, JobStage, JobObservation, OutboxEvent
from app.models.history import PortfolioHistory
from app.models.portfolio import Portfolio, Holding
from app.models.revision import PortfolioRevision, HoldingRevision
from app.models.user import User
from app.schemas.portfolio import HoldingBase
from app.services.durable_jobs import JobQueue, JobConflict, STAGES
from app.services.durable_job_status import status, history_status
from app.services.job_status_service import JobStatusService
from app.services.portfolio_manager import PortfolioManagerService


@pytest.fixture
def owned_job(monkeypatch):
    monkeypatch.setattr(settings, 'UPLOAD_SCHEDULE_ENRICHMENT', True)
    with SessionLocal.begin() as db:
        owner = User(supabase_user_id='w5-owner')
        other = User(supabase_user_id='w5-other')
        db.add_all([owner, other])
        db.flush()
        owner_id, other_id = owner.id, other.id
    with SessionLocal() as db:
        portfolio = PortfolioManagerService(db, user_id=owner_id).save_uploaded_portfolio(
            [HoldingBase(ticker='TCS', name='TCS', quantity=2, average_cost=100)],
            'w5.csv', source_content=b'ticker,qty,cost\nTCS,2,100\n')
        portfolio_id, revision_id = portfolio.id, portfolio.active_revision_id
        job_id = db.scalar(select(DurableJob.id))
    return owner_id, other_id, portfolio_id, revision_id, job_id


@pytest.fixture
def synthetic(monkeypatch):
    monkeypatch.setenv('PINSIGHT_SYNTHETIC_ONLY', 'true')
    monkeypatch.setattr(settings, 'JOB_PROVIDER_MODE', 'synthetic')


class Clock:
    def __init__(self):
        self.value = datetime.now(timezone.utc) + timedelta(seconds=2)
    def __call__(self):
        return self.value
    def advance(self, seconds):
        self.value += timedelta(seconds=seconds)


def claim(clock):
    with SessionLocal.begin() as db:
        queue = JobQueue(db, clock=clock)
        queue.dispatch()
        return queue.claim()


def publish(lease, clock, mode='offline'):
    with SessionLocal.begin() as db:
        queue = JobQueue(db, clock=clock)
        result = execute_stage(lease.stage, queue.inputs(lease), mode)
        return queue.publish(lease, result)


def effects():
    with SessionLocal() as db:
        return {model.__tablename__: [tuple(getattr(row, c.name) for c in model.__table__.columns)
            for row in db.scalars(select(model).order_by(model.id))]
            for model in (Holding, JobObservation, PortfolioHistory, HoldingRevision)}


def test_acceptance_outbox_and_job_share_transaction(owned_job):
    owner, _, portfolio, revision, job = owned_job
    with SessionLocal() as db:
        queue = JobQueue(db)
        assert queue.owned(job, user_id=owner).state == 'queued'
        assert len(queue.stages(job)) == 4
        assert db.scalar(select(OutboxEvent)).dispatched_at is None
        assert db.scalar(select(PortfolioRevision)).id == revision
    with pytest.raises(RuntimeError, match='rollback'):
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=owner).refresh_portfolio(
                portfolio, [HoldingBase(ticker='NEW', name='NEW', quantity=3, average_cost=200)],
                'new.csv', source_content=b'new', commit=False)
            assert db.scalar(select(func.count()).select_from(DurableJob)) == 2
            raise RuntimeError('rollback')
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(DurableJob)) == 1
        assert db.scalar(select(func.count()).select_from(OutboxEvent)) == 1
        assert db.get(Portfolio, portfolio).active_revision_id == revision
        assert db.get(DurableJob, job).state == 'queued'


@pytest.mark.parametrize('mode,terminal', [('offline', 'partial'), ('synthetic', 'succeeded')])
def test_duplicate_dispatch_and_publication_do_not_repeat_effects(owned_job, synthetic, mode, terminal):
    owner, _, portfolio, revision, job = owned_job
    clock = Clock()
    leases = []
    for name in STAGES:
        lease = claim(clock)
        assert lease.stage == name
        leases.append(lease)
        with SessionLocal.begin() as db:
            assert JobQueue(db, clock=clock).dispatch() == 0
            assert JobQueue(db, clock=clock).claim() is None
        assert publish(lease, clock, mode)
        before = effects()
        with SessionLocal.begin() as db:
            assert not JobQueue(db, clock=clock).publish(lease, execute_stage(name, [{'ticker': 'TCS', 'quantity': 2}], mode))
        assert effects() == before
    assert claim(clock) is None
    with SessionLocal() as db:
        row = db.get(DurableJob, job)
        assert row.state == terminal and row.lease_token is None
        payload = status(db, row).model_dump(mode='json')
        assert payload['attempts'] == 4
        assert payload['stage_counts'] == ({'succeeded': 4} if mode == 'synthetic' else {'partial': 3, 'succeeded': 1})
        assert payload['revision_id'] == revision
        assert 'lease_token' not in json.dumps(payload)
        assert history_status(db, portfolio)['status'] == ('done' if mode == 'synthetic' else 'failed')
        assert db.scalar(select(func.count()).select_from(PortfolioHistory)) == (2 if mode == 'synthetic' else 0)
        assert db.scalar(select(Holding)).current_price == (111 if mode == 'synthetic' else None)
        assert JobStatusService(db).get_upload_enrichment_status(portfolio, user_id=owner).enrichment_complete


def test_heartbeat_expiry_and_old_lease_cannot_extend_or_publish(owned_job):
    clock = Clock()
    first = claim(clock)
    clock.advance(settings.JOB_LEASE_SECONDS - 1)
    with SessionLocal.begin() as db:
        assert JobQueue(db, clock=clock).heartbeat(first)
    clock.advance(settings.JOB_LEASE_SECONDS - 1)
    with SessionLocal.begin() as db:
        assert JobQueue(db, clock=clock).recover() == 0
    clock.advance(2)
    before = effects()
    with SessionLocal.begin() as db:
        queue = JobQueue(db, clock=clock)
        assert not queue.heartbeat(first)
        assert not queue.publish(first, execute_stage('enrichment', []))
        assert queue.recover() == 1
        assert queue.claim() is None  # retry backoff is enforced
    assert effects() == before
    clock.advance(settings.JOB_BACKOFF_SECONDS)
    second = claim(clock)
    assert second.token != first.token and second.stage == first.stage
    with SessionLocal.begin() as db:
        assert not JobQueue(db, clock=clock).fail(first)
        assert not JobQueue(db, clock=clock).heartbeat(first)
    assert publish(second, clock)


@pytest.mark.parametrize('action', ['cancel', 'refresh', 'delete', 'disable', 'projection'])
def test_inflight_worker_is_fenced_by_mutation(owned_job, synthetic, action):
    owner, other, portfolio, revision, job = owned_job
    clock = Clock()
    lease = claim(clock)
    with SessionLocal.begin() as db:
        holdings = JobQueue(db, clock=clock).inputs(lease)
    output = execute_stage('enrichment', holdings, 'synthetic')
    with SessionLocal() as db:
        manager = PortfolioManagerService(db, user_id=owner)
        if action == 'cancel':
            JobQueue(db).cancel(job, user_id=owner)
            db.commit()
        elif action == 'refresh':
            manager.refresh_portfolio(portfolio, [HoldingBase(ticker='NEW', name='NEW', quantity=3, average_cost=200)],
                                      'new.csv', source_content=b'new')
        elif action == 'delete':
            manager.delete(portfolio)
        elif action == 'disable':
            db.get(User, owner).is_disabled = True
            db.commit()
        else:
            db.scalar(select(Holding)).quantity = 99
            db.commit()
    before = effects()
    if action == 'projection':
        with pytest.raises(RuntimeError):
            with SessionLocal.begin() as db:
                JobQueue(db, clock=clock).publish(lease, output)
    else:
        with SessionLocal.begin() as db:
            assert not JobQueue(db, clock=clock).publish(lease, output)
            assert not JobQueue(db, clock=clock).heartbeat(lease)
    assert effects() == before
    with SessionLocal() as db:
        row = db.get(DurableJob, job)
        if action == 'delete':
            assert row is None
            for model in (JobObservation, OutboxEvent, JobStage):
                assert db.scalar(select(func.count()).select_from(model)) == 0
        elif action in ('cancel', 'disable'):
            assert row.state == 'cancelled'
        elif action == 'refresh':
            assert row.state == 'superseded'
            assert db.get(Portfolio, portfolio).active_revision_id != revision


@pytest.mark.parametrize('field,value', [('token', 'wrong'), ('revision_id', 999), ('user_id', 999),
    ('portfolio_id', 999), ('stage_id', 999), ('stage', 'prices')])
def test_forged_lease_has_no_effect(owned_job, field, value):
    clock = Clock()
    lease = replace(claim(clock), **{field: value})
    before = effects()
    with SessionLocal.begin() as db:
        assert not JobQueue(db, clock=clock).publish(lease, execute_stage(lease.stage, []))
    assert effects() == before


def test_failures_exhaust_then_manual_retry_is_bounded_and_repeat_safe(owned_job):
    owner, other, portfolio, revision, job = owned_job
    clock = Clock()
    for attempt in range(settings.JOB_MAX_ATTEMPTS):
        lease = claim(clock)
        assert lease
        with SessionLocal.begin() as db:
            assert JobQueue(db, clock=clock).fail(lease, 'secret-url-and-stack')
        clock.advance(settings.JOB_MAX_BACKOFF_SECONDS)
    with SessionLocal.begin() as db:
        queue = JobQueue(db, clock=clock)
        assert queue.claim() is None
        row = db.get(DurableJob, job)
        assert row.state == 'failed' and row.reason == 'provider_failed'
        assert queue.cancel(job, user_id=other) is None
        assert queue.retry(job, user_id=other, command_id='retry-other') is None
        retry = queue.retry(job, user_id=owner, command_id='retry-one')
        retry_id = retry.id
        assert retry.run_number == 2 and retry.retry_parent_id == job
    with SessionLocal.begin() as db:
        queue = JobQueue(db, clock=clock)
        assert queue.retry(job, user_id=owner, command_id='retry-one').id == retry_id
        with pytest.raises(JobConflict):
            queue.retry(job, user_id=owner, command_id='retry-new-key')
        queue.cancel(retry_id, user_id=owner)
        last = queue.retry(retry_id, user_id=owner, command_id='retry-two')
        queue.cancel(last.id, user_id=owner)
        with pytest.raises(JobConflict, match='limit'):
            queue.retry(last.id, user_id=owner, command_id='retry-three')


@pytest.mark.parametrize('result', [None, [], {}, {'state': 'succeeded', 'patches': [{'ticker': 'TCS', 'quantity': 99}]},
    {'state': 'succeeded', 'patches': [{'ticker': 'TCS', 'name': 'x' * 151}]},
    {'state': 'succeeded', 'patches': [{'ticker': 'TCS'}, {'ticker': 'TCS'}]},
    {'state': 'succeeded', 'history': [{'date': '2024-01-01', 'total_value': float('nan'), 'benchmark': 1}]},
    {'state': 'succeeded', 'reason': 'private error'}, {'state': 'succeeded', 'source': 'unknown'}])
def test_invalid_worker_results_rollback_without_effects(owned_job, result):
    clock = Clock()
    lease = claim(clock)
    before = effects()
    with pytest.raises((ValueError, TypeError)):
        with SessionLocal.begin() as db:
            JobQueue(db, clock=clock).publish(lease, result)
    assert effects() == before


def test_owned_http_status_cancel_retry_and_refresh_visibility(client, owned_job):
    owner, other, portfolio, revision, job = owned_job
    app.dependency_overrides[get_current_user_id] = lambda: other
    try:
        for method, path, body in [('get', f'/upload/jobs/{job}', None),
                ('post', f'/upload/jobs/{job}/cancel', None),
                ('post', f'/upload/jobs/{job}/retry', {'command_id': 'one'})]:
            assert getattr(client, method)('/api/v1' + path, **({'json': body} if body else {})).status_code == 404
        app.dependency_overrides[get_current_user_id] = lambda: owner
        payload = client.get(f'/api/v1/upload/jobs/{job}').json()
        assert payload['state'] == 'queued' and payload['can_cancel'] and not payload['can_retry']
        assert client.post(f'/api/v1/upload/jobs/{job}/cancel').json()['state'] == 'cancelled'
        assert client.post(f'/api/v1/upload/jobs/{job}/cancel').status_code == 200
        parent = f'/api/v1/upload/jobs/{job}/retry'
        assert client.post(parent, json={'command_id': ''}).status_code == 422
        first = client.post(parent, json={'command_id': 'one'})
        assert first.status_code == 200
        assert client.post(parent, json={'command_id': 'one'}).json()['job_id'] == first.json()['job_id']
        assert client.post(parent, json={'command_id': 'different'}).status_code == 409
        assert client.get(f'/api/v1/upload/v2/status/{portfolio}').json()['job']['job_id'] == first.json()['job_id']
    finally:
        app.dependency_overrides.clear()


def test_refresh_invalidates_old_history_but_retains_immutable_revision(owned_job):
    owner, _, portfolio, revision, _ = owned_job
    with SessionLocal.begin() as db:
        db.add(PortfolioHistory(portfolio_id=portfolio, date='2024-01-01', total_value=999))
    with SessionLocal() as db:
        PortfolioManagerService(db, user_id=owner).refresh_portfolio(portfolio,
            [HoldingBase(ticker='NEW', name='NEW', quantity=3, average_cost=200)], 'new.csv', source_content=b'new')
    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(PortfolioHistory)) == 0
        assert db.scalar(select(HoldingRevision).where(HoldingRevision.revision_id == revision)).payload['ticker'] == 'TCS'


@pytest.mark.parametrize('values', [dict(JOB_LEASE_SECONDS=0), dict(JOB_HEARTBEAT_SECONDS=20),
    dict(JOB_POLL_SECONDS=float('nan')), dict(JOB_MAX_ATTEMPTS=0), dict(JOB_MAX_RUNS=11),
    dict(JOB_BACKOFF_SECONDS=70), dict(JOB_STAGE_TIMEOUT_SECONDS=float('inf')), dict(JOB_PROVIDER_MODE='live')])
def test_job_configuration_rejects_unbounded_values(values):
    with pytest.raises(ValueError):
        Settings(_env_file=None, AUTH_ENABLED=False, APP_ENV='test', **values)


def test_test_adapter_and_fault_hooks_fail_closed(monkeypatch):
    from app.jobs_worker import DurableWorker
    monkeypatch.delenv('PINSIGHT_SYNTHETIC_ONLY', raising=False)
    with pytest.raises(ValueError):
        Settings(_env_file=None, AUTH_ENABLED=False, JOB_PROVIDER_MODE='synthetic')
    with pytest.raises(RuntimeError):
        execute_stage('prices', [], 'synthetic')
    with pytest.raises(RuntimeError):
        execute_stage('prices', [], 'offline', failure_stage='prices')
    with pytest.raises(ValueError):
        DurableWorker(pause_stage='prices', marker='unsafe')


def test_migration_recovers_only_promised_pending_w4_imports(monkeypatch, tmp_path):
    url = f'sqlite:///{tmp_path / "prior.db"}'
    monkeypatch.setattr(settings, 'DATABASE_URL', url)
    config = Config(str(Path(__file__).parents[1] / 'alembic.ini'))
    command.upgrade(config, 'c8e4f2a19073')
    engine = create_engine(url)
    # Seed prior tables with Core: current ORM includes tables unavailable in W4.
    with engine.begin() as db:
        db.exec_driver_sql("INSERT INTO users (id,supabase_user_id) VALUES (1,'old-owner')")
        for number, promised, pending in ((1, True, True), (2, False, True), (3, True, False)):
            db.exec_driver_sql("INSERT INTO portfolios (id,user_id,name,source,is_active) VALUES (?,1,'old','uploaded',0)", (number,))
            db.exec_driver_sql("INSERT INTO holdings (portfolio_id,ticker,name,quantity,average_cost,enrichment_status) VALUES (?,'TCS','TCS',1,100,?)", (number, 'pending' if pending else 'enriched'))
            digest = sha256(str(number).encode()).hexdigest()
            db.exec_driver_sql("INSERT INTO source_objects (id,user_id,sha256_digest,filename,media_type,byte_size,created_at) VALUES (?,1,?,'old.csv','text/csv',1,CURRENT_TIMESTAMP)", (number, digest))
            db.exec_driver_sql("INSERT INTO portfolio_revisions (id,portfolio_id,user_id,number,source_object_id,idempotency_key,accepted_at) VALUES (?,?,1,1,?,?,CURRENT_TIMESTAMP)", (number, number, number, str(number)))
            db.exec_driver_sql("UPDATE portfolios SET active_revision_id=? WHERE id=?", (number, number))
            result = json.dumps({'response': {'enrichment_started': promised}})
            db.exec_driver_sql("INSERT INTO import_commands (owner_scope,user_id,command_key,fingerprint,portfolio_id,revision_id,result,created_at) VALUES ('user:1',1,?,?,?,?,?,CURRENT_TIMESTAMP)", (str(number), digest, number, number, result))
    command.upgrade(config, 'head')
    command.upgrade(config, 'head')
    with Session(engine) as db:
        jobs = list(db.scalars(select(DurableJob)))
        assert len(jobs) == 1 and jobs[0].portfolio_id == 1
        assert len(list(db.scalars(select(JobStage)))) == 4
        assert db.scalar(select(OutboxEvent)).job_id == jobs[0].id
        assert db.scalar(select(func.count()).select_from(Holding)) == 3
    command.downgrade(config, 'c8e4f2a19073')
    command.upgrade(config, 'head')
    engine.dispose()


@pytest.mark.parametrize('target_stage', STAGES)
def test_publication_transaction_failure_rolls_back_all_effects(owned_job, synthetic, monkeypatch, target_stage):
    from app.services import job_effects
    clock = Clock()
    for name in STAGES:
        lease = claim(clock)
        assert lease.stage == name
        if name != target_stage:
            assert publish(lease, clock, 'synthetic')
            continue
        before = effects()
        original = job_effects.apply_result
        def fail_after_effects(db, *args):
            original(db, *args)
            db.flush()
            raise RuntimeError('synthetic crash before commit')
        with monkeypatch.context() as patcher:
            patcher.setattr(job_effects, 'apply_result', fail_after_effects)
            with pytest.raises(RuntimeError, match='before commit'):
                publish(lease, clock, 'synthetic')
        assert effects() == before
        assert publish(lease, clock, 'synthetic')
    with SessionLocal() as db:
        assert db.get(DurableJob, owned_job[-1]).state == 'succeeded'
        assert db.scalar(select(func.count()).select_from(JobObservation)) == 5


def test_retry_hides_prior_run_history_and_keeps_its_receipts(owned_job, synthetic):
    from app.services.history_service import get_portfolio_history
    from app.services.durable_job_status import benchmark_points
    owner, _, portfolio, _, job = owned_job
    clock = Clock()
    for name in STAGES[:3]:
        lease = claim(clock)
        assert lease.stage == name
        assert publish(lease, clock, 'synthetic')
    with SessionLocal.begin() as db:
        assert len(get_portfolio_history(portfolio, db)) == 2
        queue = JobQueue(db, clock=clock)
        queue.cancel(job, user_id=owner)
        retry = queue.retry(job, user_id=owner, command_id='retry-history')
        assert get_portfolio_history(portfolio, db) == []
        assert benchmark_points(db, portfolio, '^NSEI') == []
        assert db.scalar(select(func.count()).select_from(JobObservation).where(JobObservation.job_id == job)) == 4
        assert history_status(db, portfolio)['status'] == 'building'
        assert retry.id != job


def test_disabled_enqueue_refresh_supersedes_old_work(owned_job, monkeypatch):
    owner, _, portfolio, _, job = owned_job
    monkeypatch.setattr(settings, 'UPLOAD_SCHEDULE_ENRICHMENT', False)
    with SessionLocal() as db:
        PortfolioManagerService(db, user_id=owner).refresh_portfolio(portfolio,
            [HoldingBase(ticker='NEW', name='NEW', quantity=1, average_cost=200)],
            'new.csv', source_content=b'new')
    with SessionLocal() as db:
        assert db.get(DurableJob, job).state == 'superseded'
        assert db.scalar(select(func.count()).select_from(DurableJob)) == 1


def test_restart_with_lower_attempt_budget_does_not_execute_an_extra_attempt(owned_job, monkeypatch):
    clock = Clock()
    lease = claim(clock)
    with SessionLocal.begin() as db:
        assert JobQueue(db, clock=clock).fail(lease)
    clock.advance(settings.JOB_MAX_BACKOFF_SECONDS)
    monkeypatch.setattr(settings, 'JOB_MAX_ATTEMPTS', 1)
    assert claim(clock) is None
    with SessionLocal() as db:
        job = db.get(DurableJob, owned_job[-1])
        assert job.state == 'failed' and job.reason == 'attempts_exhausted'
        stage = db.scalar(select(JobStage).where(JobStage.job_id == job.id, JobStage.name == 'enrichment'))
        assert stage.attempts == 1 and stage.state == 'failed'
        assert db.scalar(select(func.count()).select_from(JobObservation)) == 0
