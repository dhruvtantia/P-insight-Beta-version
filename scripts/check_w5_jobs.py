"""Disposable synthetic PostgreSQL W5 process/crash acceptance.

Owns every database and process it starts; never accepts a customer destination.
Only sanitized check names and checkout identity are retained in the report.
"""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
from unittest.mock import patch

from check_w4_import import run, free_port, checkout_identity, ROOT, BACKEND


def main():
    report = {'stage': 'W5-durable-jobs', 'synthetic_only': True, 'passed': False,
              'started': datetime.now(timezone.utc).isoformat(), 'checks': []}
    name = 'pinsight-w5-accept-' + uuid4().hex[:10]
    created = False
    processes = []
    temporary = tempfile.TemporaryDirectory(prefix='pinsight-w5-accept-')
    env = {**os.environ, 'APP_ENV': 'test', 'AUTH_ENABLED': 'true', 'LOCAL_IDENTITY_ENABLED': 'true',
           'PINSIGHT_SYNTHETIC_ONLY': 'true', 'PINSIGHT_DATA_REGION': 'local-synthetic',
           'SUPABASE_URL': 'http://identity.invalid', 'SUPABASE_JWT_SECRET': '',
           'LOCAL_DB_BOOTSTRAP': 'false', 'LIVE_API_ENABLED': 'false', 'LOG_LEVEL': 'WARNING',
           'UPLOAD_ISOLATE_PARSER': 'true', 'UPLOAD_SCHEDULE_ENRICHMENT': 'true',
           'FEATURE_UPLOAD': 'true', 'FEATURE_PORTFOLIO_CORE': 'true', 'FEATURE_HISTORY': 'true',
           'FRONTEND_URL': 'http://localhost:3000', 'ALLOWED_ORIGINS': '', 'PYTHONPATH': str(BACKEND),
           'JOB_PROVIDER_MODE': 'synthetic', 'JOB_LEASE_SECONDS': '3', 'JOB_HEARTBEAT_SECONDS': '.3',
           'JOB_STAGE_TIMEOUT_SECONDS': '6', 'JOB_POLL_SECONDS': '.05',
           'JOB_BACKOFF_SECONDS': '.1', 'JOB_MAX_BACKOFF_SECONDS': '.2'}

    def checked(label):
        report['checks'].append({'name': label, 'passed': True})
        print(label + ': PASS', flush=True)

    def until(check, *, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(.05)
        raise RuntimeError('Synthetic acceptance condition timed out')

    def start(module, *args, extra=None):
        log = open(Path(temporary.name) / (uuid4().hex + '.log'), 'wb')
        process = subprocess.Popen([sys.executable, '-m', module, *args], cwd=BACKEND,
            env={**env, **(extra or {})}, stdout=log, stderr=subprocess.STDOUT)
        processes.append((process, log))
        return process

    def kill(process):
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)

    try:
        report.update(checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'),
                                       require_clean=os.environ.get('CI') == 'true'))
        run(['docker', 'run', '--rm', '-d', '--name', name, '-e', 'POSTGRES_PASSWORD=synthetic-only',
             '-e', 'POSTGRES_DB=pinsight_w5', '-p', '127.0.0.1::5432', 'postgres:16'])
        created = True
        until(lambda: run(['docker', 'exec', name, 'pg_isready', '-U', 'postgres'], check=False).returncode == 0)
        port = run(['docker', 'port', name, '5432']).stdout.strip().rsplit(':', 1)[1]
        env['DATABASE_URL'] = f'postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_w5'
        run([sys.executable, '-m', 'alembic', 'upgrade', 'c8e4f2a19073'], env=env)
        # Seed promised W4 work without calling new acceptance code on old DDL.
        run([sys.executable, '-c', '''
from app.db.database import SessionLocal
from app.models.user import User
from app.models.portfolio import Portfolio,Holding
from app.models.revision import SourceObject,PortfolioRevision,HoldingRevision
from app.models.import_command import ImportCommand
with SessionLocal.begin() as db:
 u=User(supabase_user_id='w4-upgrade'); db.add(u); db.flush()
 p=Portfolio(user_id=u.id,name='prior',source='uploaded'); db.add(p); db.flush()
 s=SourceObject(user_id=u.id,sha256_digest='a'*64,filename='prior.csv',media_type='text/csv',byte_size=1); db.add(s); db.flush()
 r=PortfolioRevision(user_id=u.id,portfolio_id=p.id,number=1,source_object_id=s.id,idempotency_key='prior'); db.add(r); db.flush()
 p.active_revision_id=r.id
 db.add(Holding(portfolio_id=p.id,ticker='PRIOR',name='PRIOR',quantity=1,average_cost=100,enrichment_status='pending'))
 db.add(HoldingRevision(revision_id=r.id,ordinal=0,payload={'ticker':'PRIOR','quantity':1,'average_cost':100}))
 db.add(ImportCommand(owner_scope='user:'+str(u.id),user_id=u.id,command_key='prior',fingerprint='b'*64,portfolio_id=p.id,revision_id=r.id,result={'response':{'enrichment_started':True}}))
'''], env=env)
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        run([sys.executable, '-m', 'app.jobs_worker', '--once'], env=env)
        run([sys.executable, '-c', '''
from app.db.database import SessionLocal
from app.models.jobs import DurableJob,JobStage,OutboxEvent
with SessionLocal() as db:
 assert db.query(DurableJob).one().state=='queued'
 assert db.query(JobStage).filter_by(state='succeeded').count()==1
 assert db.query(OutboxEvent).one().dispatched_at is not None
'''], env=env)
        checked('W4 pending promised work migrates to durable outbox and executes')
        # Fresh target for the crash matrix; upgrade proof's rows stay isolated.
        run(['docker', 'exec', name, 'createdb', '-U', 'postgres', 'pinsight_w5_fresh'])
        env['DATABASE_URL'] = env['DATABASE_URL'].replace('/pinsight_w5', '/pinsight_w5_fresh')
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        checked('empty PostgreSQL schema migrates to W5')
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import httpx
        from sqlalchemy import select, func
        from app.db.database import SessionLocal
        from app.models.jobs import DurableJob, JobStage, OutboxEvent, JobObservation
        from app.models.portfolio import Portfolio, Holding
        from app.models.revision import PortfolioRevision, HoldingRevision, SourceObject
        from app.models.source_blob import SourceBlob
        from app.services.durable_jobs import JobQueue, STAGES, TERMINAL
        from app.services.portfolio_manager import PortfolioManagerService
        from app.schemas.portfolio import HoldingBase
        from app.models.history import PortfolioHistory
        from app.services.durable_job_status import latest_job
        from app.core.config import settings
        from app.local_runtime import seed
        with SessionLocal.begin() as db:
            seed(db)
        from app.models.user import User
        with SessionLocal() as db:
            owner = db.scalar(select(User.id).where(User.supabase_user_id.endswith('000000000001')))
            other = db.scalar(select(User.id).where(User.supabase_user_id.endswith('000000000002')))

        def api():
            port = free_port()
            process = start('uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(port), '--log-level', 'warning')
            base = f'http://127.0.0.1:{port}/api/v1'
            def ready():
                if process.poll() is not None:
                    raise RuntimeError('Synthetic API exited')
                try:
                    return httpx.get(base.replace('/api/v1', '/readiness'), timeout=1).status_code == 200
                except httpx.HTTPError:
                    return False
            until(ready)
            return base, process

        headers = {'Authorization': 'Bearer local-fixture-1'}
        other_headers = {'Authorization': 'Bearer local-fixture-2'}
        base, api_process = api()
        content = b'ticker,quantity,average_cost\nTCS,2,100\n'
        mapping = json.dumps({'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'})

        def upload(*, portfolio=None, source=content):
            data = dict(column_mapping=mapping, source_digest=sha256(source).hexdigest(), import_command_id=uuid4().hex)
            route = '/upload/v2/confirm' if portfolio is None else f'/portfolios/{portfolio}/refresh'
            if portfolio:
                with SessionLocal() as db:
                    data['expected_revision_id'] = db.get(Portfolio, portfolio).active_revision_id
            response = httpx.post(base + route, headers=headers,
                files={'file': ('synthetic.csv', source, 'text/csv')}, data=data, timeout=30)
            assert response.status_code == 200
            with SessionLocal() as db:
                target = db.get(Portfolio, response.json()['portfolio_id'])
                job = latest_job(db, target)
                return target.id, job.id, job.revision_id

        def row(job_id):
            with SessionLocal() as db:
                job = db.get(DurableJob, job_id)
                return {c.name: getattr(job, c.name) for c in DurableJob.__table__.columns} if job else None

        def complete(job_id, *, expected='succeeded', timeout=45):
            until(lambda: row(job_id)['state'] in TERMINAL, timeout=timeout)
            assert row(job_id)['state'] == expected

        def state(portfolio):
            with SessionLocal() as db:
                return {m.__tablename__: [tuple(getattr(r, c.name) for c in m.__table__.columns)
                    for r in db.scalars(select(m).where(m.portfolio_id == portfolio).order_by(m.id))]
                    for m in (Holding, PortfolioHistory)} | {'observations': [
                        (r.stage_id, r.subject, r.payload) for r in db.scalars(select(JobObservation).join(
                            DurableJob, JobObservation.job_id == DurableJob.id).where(DurableJob.portfolio_id == portfolio)
                            .order_by(JobObservation.id))]}

        def expire(job_id):
            with SessionLocal.begin() as db:
                job = db.get(DurableJob, job_id)
                if job.state == 'running':
                    job.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        def paused(stage, *, after=False):
            marker = Path(temporary.name) / (uuid4().hex + '.marker')
            args = ['--test-pause-stage', stage, '--test-marker', str(marker)]
            if after:
                args += ['--test-after-publish']
            process = start('app.jobs_worker', *args)
            def marked():
                if process.poll() is not None:
                    raise RuntimeError('Fault worker exited before its stage boundary')
                return marker.exists()
            until(marked)
            return process

        # API is dead before any dispatcher exists. Restart cannot erase intent.
        portfolio, job, revision = upload()
        assert row(job)['dispatched_at'] is None and row(job)['state'] == 'queued'
        kill(api_process)
        base, api_process = api()
        assert httpx.get(base + f'/upload/jobs/{job}', headers=headers).json()['state'] == 'queued'
        runner = start('app.jobs_worker')
        complete(job)
        kill(runner)
        checked('API death after acceptance and before dispatch replays persisted outbox')
        kill(api_process)
        base, api_process = api()
        status_payload = httpx.get(base + f'/upload/jobs/{job}', headers=headers).json()
        history_payload = httpx.get(base + f'/history/{portfolio}/daily', headers=headers).json()
        benchmark_payload = httpx.get(base + f'/portfolios/{portfolio}/history/benchmark', headers=headers).json()
        assert status_payload['state'] == 'succeeded' and len(status_payload['stages']) == 4
        assert history_payload['has_data'] and len(history_payload['points']) == len(benchmark_payload) == 2
        assert 'Synthetic' in history_payload['note']
        assert httpx.get(base + f'/upload/jobs/{job}').status_code == 401
        checked('job progress and labelled revision-owned history survive API restart')

        # Force an at-least-once outbox delivery after completion.
        before = state(portfolio)
        with SessionLocal.begin() as db:
            db.scalar(select(OutboxEvent).where(OutboxEvent.job_id == job)).dispatched_at = None
        def redispatched():
            with SessionLocal() as db:
                return db.scalar(select(OutboxEvent).where(OutboxEvent.job_id == job)).dispatched_at is not None
        runner = start('app.jobs_worker')
        until(redispatched)
        kill(runner)
        assert state(portfolio) == before
        checked('duplicate outbox delivery leaves observations and history unchanged')

        # Atomic acceptance failure rolls back jobs/outbox/source/snapshot as well.
        models = (Portfolio, Holding, PortfolioRevision, HoldingRevision, SourceObject, SourceBlob, DurableJob, JobStage, OutboxEvent)
        def counts():
            with SessionLocal() as db:
                return [db.scalar(select(func.count()).select_from(m)) for m in models]
        before_counts = counts()
        enqueue = JobQueue.enqueue
        def fail_after_enqueue(self, **kwargs):
            enqueue(self, **kwargs)
            raise RuntimeError('synthetic rollback')
        try:
            with patch.object(JobQueue, 'enqueue', fail_after_enqueue):
                with SessionLocal() as db:
                    PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                        [HoldingBase(ticker='ROLLBACK', name='ROLLBACK', quantity=1, average_cost=100)],
                        'rollback.csv', source_content=b'rollback')
        except RuntimeError:
            pass
        else:
            raise AssertionError('Acceptance did not roll back')
        assert counts() == before_counts
        checked('job and outbox rollback with failed revision acceptance')

        for after in (False, True):
            for stage in STAGES:
                portfolio, job, revision = upload()
                runner = paused(stage, after=after)
                kill(runner)
                expire(job)
                runner = start('app.jobs_worker')
                complete(job)
                kill(runner)
                with SessionLocal() as db:
                    stages = list(db.scalars(select(JobStage).where(JobStage.job_id == job)))
                    assert all(s.state == 'succeeded' for s in stages)
                    assert next(s for s in stages if s.name == stage).attempts == (1 if after else 2)
                    assert db.scalar(select(func.count()).select_from(PortfolioHistory).where(PortfolioHistory.portfolio_id == portfolio)) == 2
                    assert db.scalar(select(func.count()).select_from(JobObservation).where(JobObservation.job_id == job)) == 5
                checked(f'worker killed {"after" if after else "before"} {stage} publication recovers without duplicate effects')

        for stage in STAGES:
            portfolio, job, revision = upload()
            marker = Path(temporary.name) / (uuid4().hex + '.compute')
            runner = start('app.jobs_worker', '--test-compute-stage', stage, '--test-compute-marker', str(marker))
            until(marker.exists)
            child_pid = int(marker.read_text())
            kill(runner)
            def child_stopped():
                result = subprocess.run(['ps', '-o', 'stat=', '-p', str(child_pid)], capture_output=True, text=True)
                return not result.stdout.strip() or result.stdout.strip().startswith('Z')
            until(child_stopped, timeout=10)
            expire(job)
            runner = start('app.jobs_worker')
            complete(job)
            kill(runner)
            with SessionLocal() as db:
                assert db.scalar(select(func.count()).select_from(JobObservation).where(JobObservation.job_id == job)) == 5
            checked(f'worker killed during {stage} computation bounds orphan lifetime and recovers its lease')

        portfolio, job, revision = upload()
        runner = paused('enrichment')
        original_deadline = row(job)['lease_expires_at']
        contender = start('app.jobs_worker')
        until(lambda: row(job)['heartbeat_at'] > original_deadline)
        assert row(job)['attempts'] == 1 and row(job)['state'] == 'running'
        kill(contender)
        kill(runner)
        expire(job)
        runner = start('app.jobs_worker')
        complete(job)
        kill(runner)
        checked('persisted heartbeats prevent a competing worker stealing live work')

        portfolio, job, revision = upload()
        runner = paused('prices')
        before = state(portfolio)
        cancelled = httpx.post(base + f'/upload/jobs/{job}/cancel', headers=headers)
        assert cancelled.status_code == 200 and cancelled.json()['state'] == 'cancelled'
        kill(runner)
        expire(job)
        with SessionLocal.begin() as db:
            assert JobQueue(db).recover() == 0
            assert JobQueue(db).claim() is None
        assert state(portfolio) == before
        checked('cancellation fences in-flight work and never resumes a terminal run')

        portfolio, old_job, old_revision = upload()
        runner = paused('prices')
        with SessionLocal() as db:
            old_row = db.get(DurableJob, old_job)
            stage_row = db.scalar(select(JobStage).where(JobStage.job_id == old_job, JobStage.name == 'prices'))
            from app.services.durable_jobs import Lease
            old_lease = Lease(old_job, owner, portfolio, old_revision, stage_row.id, 'prices', old_row.lease_token)
        _, new_job, new_revision = upload(portfolio=portfolio, source=b'ticker,quantity,average_cost\nINFY,3,200\n')
        kill(runner)
        assert new_revision != old_revision and row(old_job)['state'] == 'superseded'
        before = state(portfolio)
        with SessionLocal.begin() as db:
            assert not JobQueue(db).publish(old_lease, {'state': 'succeeded', 'source': 'synthetic', 'patches': [{'ticker': 'TCS', 'current_price': 999}]})
        assert state(portfolio) == before
        runner = start('app.jobs_worker')
        complete(new_job)
        kill(runner)
        with SessionLocal() as db:
            assert db.scalar(select(Holding).where(Holding.portfolio_id == portfolio)).ticker == 'INFY'
        checked('second refresh supersedes and fences older publication')

        portfolio, job, revision = upload()
        runner = start('app.jobs_worker', '--test-failure-stage', 'enrichment')
        complete(job, expected='failed', timeout=45)
        kill(runner)
        with SessionLocal() as db:
            assert db.scalar(select(JobStage).where(JobStage.job_id == job, JobStage.name == 'enrichment')).attempts == settings.JOB_MAX_ATTEMPTS
            assert db.scalar(select(func.count()).select_from(JobObservation).where(JobObservation.job_id == job)) == 0
            assert db.get(Portfolio, portfolio).active_revision_id == revision
        for method, suffix, body in [('GET', '', None), ('POST', '/cancel', None), ('POST', '/retry', {'command_id': 'forbidden'})]:
            assert httpx.request(method, base + f'/upload/jobs/{job}' + suffix, headers=other_headers, json=body).status_code == 404
        key = uuid4().hex
        retry_url = base + f'/upload/jobs/{job}/retry'
        first = httpx.post(retry_url, headers=headers, json={'command_id': key})
        second = httpx.post(retry_url, headers=headers, json={'command_id': key})
        assert first.status_code == second.status_code == 200
        assert first.json()['job_id'] == second.json()['job_id']
        current = first.json()['job_id']
        for number in (2, 3):
            assert httpx.post(base + f'/upload/jobs/{current}/cancel', headers=headers).status_code == 200
            response = httpx.post(base + f'/upload/jobs/{current}/retry', headers=headers, json={'command_id': uuid4().hex})
            if number == 2:
                assert response.status_code == 200
                current = response.json()['job_id']
            else:
                assert response.status_code == 409
        checked('provider deadline terminates child, bounded attempts fail honestly and owned retry is repeat-safe and bounded')

        portfolio, job, revision = upload()
        runner = paused('history')
        with SessionLocal() as db:
            other_before = [(p.id, p.name) for p in db.scalars(select(Portfolio).where(Portfolio.user_id == other))]
        response = httpx.delete(base + f'/portfolios/{portfolio}', headers=headers)
        assert response.status_code == 200
        kill(runner)
        with SessionLocal() as db:
            assert db.get(DurableJob, job) is None and db.get(PortfolioRevision, revision) is None
            assert not list(db.scalars(select(JobObservation).where(JobObservation.job_id == job)))
            assert not list(db.scalars(select(OutboxEvent).where(OutboxEvent.job_id == job)))
            assert other_before == [(p.id, p.name) for p in db.scalars(select(Portfolio).where(Portfolio.user_id == other))]
        checked('owned deletion removes job effects/source references while another owner is unchanged')

        # The production-default offline path must not claim synthetic/live data.
        portfolio, job, revision = upload()
        runner = start('app.jobs_worker', extra={'JOB_PROVIDER_MODE': 'offline'})
        complete(job, expected='partial')
        kill(runner)
        payload = httpx.get(base + f'/upload/v2/status/{portfolio}', headers=headers).json()
        history = httpx.get(base + f'/portfolios/{portfolio}/history/build-status', headers=headers).json()
        benchmark = httpx.get(base + f'/portfolios/{portfolio}/history/benchmark', headers=headers).json()
        assert payload['job']['state'] == 'partial' and payload['enrichment_complete']
        assert payload['holdings'][0]['price_status'] == 'missing'
        assert history['status'] == 'failed' and benchmark == []
        assert 'lease_token' not in json.dumps(payload)
        checked('offline runtime and persisted status are honest across API restart without false market labels')
        final = checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'),
                                  require_clean=os.environ.get('CI') == 'true')
        assert final['tested_tree'] == report['tested_tree']
        report['tracked_source_dirty_after'] = final['tracked_source_dirty']
        report['passed'] = True
    except Exception as error:
        # Exception text/process logs may contain paths or private input; never upload them.
        report['failure_type'] = type(error).__name__
        if os.environ.get('CI') != 'true':
            import traceback
            traceback.print_exc()
    finally:
        for process, log in processes:
            kill(process)
            log.close()
        if created:
            cleanup = run(['docker', 'rm', '-f', name], check=False)
            report['disposable_database_removed'] = cleanup.returncode == 0
            report['passed'] = report['passed'] and cleanup.returncode == 0
        report['owned_processes_stopped'] = all(process.poll() is not None for process, _ in processes)
        report['passed'] = report['passed'] and report['owned_processes_stopped']
        temporary.cleanup()
        report['ended'] = datetime.now(timezone.utc).isoformat()
        folder = ROOT / '.local-reports'
        folder.mkdir(exist_ok=True)
        (folder / 'w5.json').write_text(json.dumps(report, indent=2) + '\n')
        print('W5 durable jobs: ' + ('PASS' if report['passed'] else 'FAIL'), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
