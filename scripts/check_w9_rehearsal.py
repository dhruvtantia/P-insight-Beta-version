"""Disposable W9 account, restart, queue and quarantine-restore rehearsal.

Owns every resource it creates; accepts no database/backup destination. Raw data
and process logs live only in a private temporary directory, never CI artifacts.
"""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
from uuid import uuid4
import zipfile

from check_w4_import import ROOT, BACKEND, checkout_identity, free_port, postgres_tcp_ready, run


def stop_owned_process(process, *, kill=False):
    def send(sig):
        try:
            os.killpg(process.pid, sig)
        except (ProcessLookupError, PermissionError):
            # Startup during the injected outage can exit between poll/kill.
            # Ignore a signal race only after confirming the owned process ended.
            if process.poll() is None:
                raise

    if process.poll() is None:
        send(signal.SIGKILL if kill else signal.SIGTERM)
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            send(signal.SIGKILL)
            process.wait(timeout=5)


def main():
    report = dict(stage='W9-local-rehearsal', synthetic_only=True, passed=False,
                  started=datetime.now(timezone.utc).isoformat(), checks=[])
    container_name = 'pinsight-w9-accept-' + uuid4().hex[:10]
    created, processes, logs = False, [], []
    temporary = tempfile.TemporaryDirectory(prefix='pinsight-w9-private-')
    folder = Path(temporary.name)
    env = {**os.environ, 'APP_ENV': 'test', 'AUTH_ENABLED': 'true', 'LOCAL_IDENTITY_ENABLED': 'true',
           'ACCOUNT_FULFILLMENT_ENABLED': 'true', 'ACCOUNT_LEASE_SECONDS': '3',
           'PINSIGHT_SYNTHETIC_ONLY': 'true', 'PINSIGHT_DATA_REGION': 'local-synthetic',
           'SUPABASE_URL': 'http://identity.invalid', 'SUPABASE_JWT_SECRET': '',
           'LOCAL_DB_BOOTSTRAP': 'false', 'EXTERNAL_PROVIDER_INTEGRATION_ENABLED': 'false',
           'LIVE_API_ENABLED': 'false', 'UPLOAD_SCHEDULE_ENRICHMENT': 'true',
           'JOB_PROVIDER_MODE': 'synthetic', 'JOB_POLL_SECONDS': '.1',
           'JOB_LEASE_SECONDS': '5', 'JOB_HEARTBEAT_SECONDS': '1',
           'FEATURE_UPLOAD': 'true', 'FEATURE_PORTFOLIO_CORE': 'true',
           'FEATURE_HISTORY': 'false', 'FEATURE_QUANT': 'false', 'FEATURE_FUNDAMENTALS': 'false',
           'FRONTEND_URL': 'http://localhost:3000', 'ALLOWED_ORIGINS': '',
           'LOG_LEVEL': 'WARNING', 'PYTHONPATH': str(BACKEND)}

    def checked(label):
        report['checks'].append({'name': label, 'passed': True})
        print(label + ': PASS', flush=True)

    def until(predicate, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                result = predicate()
                if result:
                    return result
            except (OSError, ValueError):
                pass
            time.sleep(.1)
        raise RuntimeError('Synthetic rehearsal condition timed out')

    def start(command, label, *, custom_env=None):
        log = open(folder / (label + '.log'), 'wb')
        logs.append(log)
        process = subprocess.Popen(command, cwd=BACKEND, env=custom_env or env,
                                   stdout=log, stderr=log, start_new_session=True)
        processes.append(process)
        return process


    try:
        report.update(checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'),
                                        require_clean=os.environ.get('CI') == 'true'))
        run(['docker', 'run', '--rm', '-d', '--name', container_name, '-e', 'POSTGRES_PASSWORD=synthetic-only',
             '-e', 'POSTGRES_DB=pinsight_w9', '-p', '127.0.0.1::5432', 'postgres:16'])
        created = True
        until(lambda: postgres_tcp_ready(container_name))
        port = run(['docker', 'port', container_name, '5432']).stdout.strip().rsplit(':', 1)[1]
        env['DATABASE_URL'] = f'postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_w9?connect_timeout=2'
        run([sys.executable, '-m', 'alembic', 'upgrade', 'e14b508c729a'], env=env)
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        run([sys.executable, '-m', 'alembic', 'downgrade', 'e14b508c729a'], env=env)
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        checked('W8 schema upgrades and pre-erasure schema rollback preserve the migration contract')
        run(['docker', 'exec', container_name, 'createdb', '-U', 'postgres', 'pinsight_w9_fresh'])
        env['DATABASE_URL'] = env['DATABASE_URL'].replace('/pinsight_w9?', '/pinsight_w9_fresh?')
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import httpx
        from openpyxl import Workbook
        from sqlalchemy import select, func, text, create_engine
        from sqlalchemy.orm import sessionmaker
        from app.db.database import SessionLocal, Base, engine
        from app.local_runtime import seed
        from app.models.user import User
        from app.models.portfolio import Portfolio, Watchlist
        from app.models.snapshot import Snapshot, SnapshotHolding
        from app.models.history import PortfolioHistory, BenchmarkHistory
        from app.models.broker_connection import BrokerConnection
        from app.models.source_blob import SourceBlob
        from app.models.account_lifecycle import AccountRequest, AccountExport, AccountErasure, AccountAudit, RevokedAccessToken
        from app.models.jobs import DurableJob
        from app.services.account_service import request_account_action, retry_account_action
        from app.services.account_fulfillment import AccountProcessor, policy_scopes, reconcile_erasures, download_export, DELETE_ORDER
        from app.services.account_barrier import account_barrier
        from app.core.auth import get_current_user, AuthError
        with SessionLocal.begin() as db:
            seed(db)
        with SessionLocal() as db:
            users = list(db.scalars(select(User).order_by(User.id)))
            first, second = [u.id for u in users]
            first_subject = users[0].supabase_user_id
            assert len(users) == 2
        checked('Fresh PostgreSQL migrates and deterministic seed produces two synthetic owners')
        # Lock contention must obey the configured budget before either auth or
        # the account processor can enter a subject barrier. A separate statement
        # timeout bounds a broken implementation without making the test hang.
        from app.core.config import settings
        from sqlalchemy.exc import OperationalError
        prior_budget = settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS
        settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS = .15
        try:
            for authenticated in (True, False):
                held = SessionLocal()
                account_barrier(held, first_subject, exclusive=authenticated)
                def blocked_entry():
                    with SessionLocal() as db:
                        db.execute(text("SET LOCAL statement_timeout = '2s'"))
                        started = time.monotonic()
                        try:
                            if authenticated:
                                get_current_user(db, 'Bearer local-fixture-1')
                            else:
                                account_barrier(db, first_subject, exclusive=True)
                        except OperationalError as error:
                            return error.orig.pgcode, time.monotonic() - started
                        raise AssertionError('Contended subject barrier unexpectedly succeeded')
                try:
                    with ThreadPoolExecutor(max_workers=1) as pool:
                        code, elapsed = pool.submit(blocked_entry).result(timeout=4)
                    assert code == '55P03' and elapsed < 1, 'Subject barriers must apply the lock budget before waiting'
                finally:
                    held.rollback()
                    held.close()
        finally:
            settings.UPLOAD_DB_LOCK_TIMEOUT_SECONDS = prior_budget
        checked('Authentication and account effects apply bounded PostgreSQL subject-lock waits')
        # A retention collector must not delete an expired failed request that
        # an owner is concurrently retrying. Wait on actual database lock state,
        # rather than a scheduling delay, before committing the retry.
        from threading import Event
        collector_started = Event()
        collector_pid = []
        with SessionLocal() as db:
            retry_id = request_account_action(db, user_id=second, kind='export', command_key='retention-original').id
            row = db.get(AccountRequest, retry_id)
            row.status, row.finished_at = 'failed', datetime.now(timezone.utc) - timedelta(days=31)
            db.commit()
        def collect():
            with SessionLocal.begin() as db:
                collector_pid.append(db.scalar(text('SELECT pg_backend_pid()')))
                collector_started.set()
                return AccountProcessor().claim(db)
        held_retry = SessionLocal()
        held_retry.scalar(select(AccountRequest).where(AccountRequest.id == retry_id).with_for_update())
        try:
            with ThreadPoolExecutor(max_workers=1) as pool:
                future = pool.submit(collect)
                assert collector_started.wait(timeout=3)
                def collector_ready():
                    if future.done():
                        return True
                    with SessionLocal() as observer:
                        return observer.scalar(text("SELECT wait_event_type = 'Lock' FROM pg_stat_activity WHERE pid=:pid"),
                                               {'pid': collector_pid[0]})
                until(collector_ready, timeout=5)
                retry_account_action(held_retry, user_id=second, request_id=retry_id, command_key='retention-retry')
                future.result(timeout=5)
        finally:
            held_retry.rollback()
            held_retry.close()
        with SessionLocal() as db:
            row = db.get(AccountRequest, retry_id)
            assert row is not None and row.status == 'pending', 'Retention collection lost an accepted concurrent retry'
            assert retry_account_action(db, user_id=second, request_id=retry_id, command_key='retention-retry').id == retry_id
        AccountProcessor().once()
        checked('Retention collection preserves an accepted concurrent retry and its command receipt')
        api_port = free_port()
        base = f'http://127.0.0.1:{api_port}'
        api_command = [sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(api_port)]
        api = start(api_command, 'api-1')
        def ready():
            try:
                return httpx.get(base + '/readiness', timeout=2).status_code == 200
            except httpx.HTTPError:
                return False
        until(ready)
        headers = {'Authorization': 'Bearer local-fixture-1'}
        other = {'Authorization': 'Bearer local-fixture-2'}
        csv = b'ticker,quantity,average_cost,current_price,sector\nTCS,2,100,120,Technology\n'
        book = Workbook()
        for row in [('ticker', 'quantity', 'average_cost', 'current_price', 'sector'), ('TCS', 2, 100, 120, 'Technology')]:
            book.active.append(row)
        stream = BytesIO()
        book.save(stream)
        xlsx = stream.getvalue()
        def upload(content, who=headers, filename='golden.csv', command=None):
            response = httpx.post(base + '/api/v1/upload/v2/confirm', headers=who,
                files={'file': (filename, content)}, data={
                    'column_mapping': json.dumps({x: x for x in ('ticker', 'quantity', 'average_cost', 'current_price', 'sector')}),
                    'source_digest': sha256(content).hexdigest(), 'import_command_id': command or uuid4().hex}, timeout=30)
            assert response.status_code == 200, 'Synthetic golden import failed'
            return response.json()
        command = uuid4().hex
        accepted = upload(csv, command=command)
        repeat = upload(csv, command=command)
        assert accepted == repeat
        second_receipt = upload(xlsx, other, 'golden.xlsx')
        stop_owned_process(api, kill=True)
        api = start(api_command, 'api-2')
        until(ready)
        assert httpx.get(base + '/api/v1/portfolios/', headers=headers).status_code == 200
        checked('CSV/XLSX acceptance is durable across API kill and duplicate confirmation is repeat-safe')
        worker = start([sys.executable, '-m', 'app.jobs_worker'], 'worker-1')
        def jobs_terminal():
            with SessionLocal() as db:
                return db.scalar(select(func.count()).select_from(DurableJob).where(
                    DurableJob.state.in_(('queued', 'running', 'retrying')))) == 0
        until(jobs_terminal, timeout=90)
        stop_owned_process(worker, kill=True)
        with SessionLocal() as db:
            assert set(db.scalars(select(DurableJob.state))) <= {'succeeded', 'partial'}
        # Queue is PostgreSQL itself. Pause only this owned container, then restart
        # worker/API connection handling and verify the committed job survives.
        queued = upload(csv.replace(b',2,', b',3,'))
        run(['docker', 'pause', container_name])
        worker = start([sys.executable, '-m', 'app.jobs_worker'], 'worker-during-queue-outage')
        assert worker.poll() is None
        time.sleep(2.5)
        run(['docker', 'unpause', container_name])
        # Restart explicitly after recovery: a process admitted during DB
        # outage must not be treated as healthy merely because it is alive.
        stop_owned_process(worker, kill=True)
        until(lambda: postgres_tcp_ready(container_name))
        with SessionLocal() as db:
            assert db.get(DurableJob, queued['job_id']).state == 'queued'
        worker = start([sys.executable, '-m', 'app.jobs_worker'], 'worker-after-queue-outage')
        until(jobs_terminal, timeout=90)
        stop_owned_process(worker, kill=True)
        assert ready()
        checked('Actual PostgreSQL queue outage and independent worker restart preserve accepted work')
        del queued
        with SessionLocal.begin() as db:
            p = db.get(Portfolio, accepted['portfolio_id'])
            snapshot = Snapshot(portfolio_id=p.id, label='synthetic snapshot')
            db.add(snapshot)
            db.flush()
            db.add(SnapshotHolding(snapshot_id=snapshot.id, ticker='TCS', quantity=2))
            db.add(PortfolioHistory(portfolio_id=p.id, date='2026-12-01', total_value=240))
            db.add(BenchmarkHistory(ticker='SYNTHETIC', date='2026-12-01', close_price=100))
            for owner in (first, second):
                p = db.scalar(select(Portfolio).where(Portfolio.user_id == owner).order_by(Portfolio.id))
                db.add(Watchlist(user_id=owner, ticker='TCS'))
                db.add(BrokerConnection(user_id=owner, portfolio_id=p.id, broker_name='synthetic'))
                db.add(RevokedAccessToken(user_id=owner, token_digest=sha256(str(owner).encode()).hexdigest()))
        processor = AccountProcessor()
        with SessionLocal() as db:
            rid = request_account_action(db, user_id=first, kind='export', command_key='native-export').id
        held_export = SessionLocal()
        account_barrier(held_export, first_subject)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(processor.once)
            try:
                time.sleep(.4)
                blocked = not future.done()
                watch = held_export.scalar(select(Watchlist).where(Watchlist.user_id == first))
                watch.notes = 'committed-before-export'
                held_export.commit()
            finally:
                held_export.rollback()
                held_export.close()
            assert future.result(timeout=10)
        assert blocked, 'Export must wait for authenticated writes before taking its snapshot'
        checked('Export waits for in-flight legacy-owned writes and captures one coherent account snapshot')
        with SessionLocal() as db:
            parallel_id = request_account_action(db, user_id=first, kind='export', command_key='parallel-export').id
        with ThreadPoolExecutor(max_workers=4) as pool:
            assert sum(pool.map(lambda _: processor.once(), range(4))) == 1
        with SessionLocal() as db:
            assert db.get(AccountRequest, parallel_id).status == 'complete'
            assert db.query(AccountExport).filter_by(request_id=parallel_id).count() == 1
        with SessionLocal() as db:
            assert db.get(AccountRequest, rid).status == 'complete'
            assert db.query(AccountExport).filter_by(request_id=rid).count() == 1
            artifact = download_export(db, user_id=first, request_id=rid)
            with zipfile.ZipFile(BytesIO(artifact.content)) as archive:
                manifest = json.loads(archive.read('manifest.json'))
                assert set(manifest['tables']) == set(policy_scopes(db, first))
                assert json.loads(archive.read('tables/watchlist.jsonl').splitlines()[0])['notes'] == 'committed-before-export'
                assert any(archive.read(s['path']) == csv for s in manifest['sources'])
                assert all('lease_token' not in archive.read(n).decode() for n in archive.namelist() if n.endswith('.jsonl'))
                assert str(second_receipt['portfolio_id']) not in [str(row['id']) for row in map(json.loads, archive.read('tables/portfolios.jsonl').splitlines())]
            assert request_account_action(db, user_id=first, kind='export', command_key='native-export').id == rid
        checked('Concurrent skip-locked account workers produce one private complete export with original bytes and full table policy')
        # Kill a process after effects are flushed but before commit. PostgreSQL
        # rollback + expired lease must recover without duplicate artifacts.
        with SessionLocal() as db:
            crash_id = request_account_action(db, user_id=first, kind='export', command_key='crash-export').id
        marker = folder / 'account-before-commit'
        code = ('import time\nfrom pathlib import Path\nfrom app.services.account_fulfillment import AccountProcessor\n'
                'def pause(db,row):\n Path(' + repr(str(marker)) + ').write_text("ready")\n while True: time.sleep(.1)\n'
                'AccountProcessor(before_commit=pause).once()\n')
        crashing = start([sys.executable, '-c', code], 'account-crash')
        until(marker.exists)
        stop_owned_process(crashing, kill=True)
        with SessionLocal() as db:
            row = db.get(AccountRequest, crash_id)
            assert row.status == 'processing'
            assert db.query(AccountExport).filter_by(request_id=crash_id).count() == 0
            row.lease_expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
            db.commit()
        processor.once()
        with SessionLocal() as db:
            assert db.get(AccountRequest, crash_id).status == 'complete'
            assert db.get(AccountRequest, crash_id).attempts == 2
            assert db.query(AccountExport).filter_by(request_id=crash_id).count() == 1
        checked('SIGKILL before account commit rolls back effects and recovers expired lease exactly once')
        with SessionLocal() as db:
            request_account_action(db, user_id=second, kind='export', command_key='other-export')
        processor.once()
        with SessionLocal.begin() as db:
            artifact = db.scalar(select(AccountExport).where(AccountExport.request_id == rid))
            artifact.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert httpx.get(base + f'/api/v1/account/requests/{rid}/download', headers=other).status_code == 404
        assert httpx.get(base + f'/api/v1/account/requests/{rid}/download', headers=headers).status_code == 410
        processor.once()
        with SessionLocal() as db:
            assert db.query(AccountExport).filter_by(request_id=rid).count() == 0
            recovery = request_account_action(db, user_id=first, kind='recovery').id
        processor.once()
        with SessionLocal() as db:
            assert db.get(AccountRequest, recovery).reason == 'provider_required'
        checked('Foreign and expired downloads fail, expired content is collected and local recovery never falsely completes')
        # Backup predates erasure. Retain privately, restore to a new quarantine
        # DB and apply the newer ledger before any authenticated attachment.
        backup = subprocess.run(['docker', 'exec', container_name, 'pg_dump', '-U', 'postgres', '-Fc', 'pinsight_w9_fresh'],
                                check=True, capture_output=True, timeout=60).stdout
        assert backup.startswith(b'PGDMP')
        pending = upload(csv.replace(b',2,', b',4,'))  # erasure during queued job
        with SessionLocal() as db:
            scopes = policy_scopes(db, first)
            report['covered_tables'] = sorted(set(scopes) | {'benchmark_history'})
            before = {name: (db.scalar(select(func.count()).select_from(Base.metadata.tables[name])),
                             db.scalar(select(func.count()).select_from(Base.metadata.tables[name]).where(scopes[name])))
                      for name in DELETE_ORDER}
            assert all(owned > 0 for _, owned in before.values()), 'Every erased table needs a seeded private row'
            deletion_id = request_account_action(db, user_id=first, kind='delete', command_key='native-delete').id
        # A request authenticated before deletion holds a shared subject barrier.
        # Erasure must wait; once it commits new/stale writes cannot resurrect it.
        held = SessionLocal()
        account_barrier(held, first_subject)
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(processor.once)
            time.sleep(.2)
            assert not future.done()
            held.rollback()
            held.close()
            assert future.result(timeout=10)
        with SessionLocal() as db:
            assert db.get(AccountRequest, deletion_id).status == 'complete'
            for name, (total, owned) in before.items():
                assert db.scalar(select(func.count()).select_from(Base.metadata.tables[name])) == total - owned, name
            checked('Every private data table loses exactly the erased owner rows without removing foreign rows')
            assert db.get(User, first).is_disabled and db.get(User, first).email is None
            assert db.get(DurableJob, pending['job_id']) is None
            assert db.query(Portfolio).filter_by(user_id=first).count() == 0
            assert db.query(SourceBlob).filter_by(user_id=first).count() == 0
            assert db.query(AccountExport).filter_by(user_id=first).count() == 0
            assert db.query(AccountAudit).filter_by(user_id=first).count() == 1
            assert db.query(Portfolio).filter_by(user_id=second).count() >= 1
            assert db.query(BenchmarkHistory).count() == 1
            ledger = {r.subject_digest: r.erased_at.isoformat() for r in db.scalars(select(AccountErasure))}
            surviving_sources = sorted(sha256(bytes(b)).hexdigest() for b in db.scalars(select(SourceBlob.content).where(SourceBlob.user_id == second)))
        assert httpx.get(base + '/api/v1/account/session', headers=headers).status_code == 401
        assert httpx.get(base + '/api/v1/account/session', headers=other).status_code == 200
        checked('Erasure waits for in-flight authentication, removes queued jobs and all private effects while preserving the other owner')
        blocked = run([sys.executable, '-m', 'alembic', 'downgrade', 'e14b508c729a'], env=env, check=False)
        assert blocked.returncode != 0
        checked('Schema rollback refuses to discard an existing erasure restore barrier')
        run(['docker', 'exec', container_name, 'createdb', '-U', 'postgres', 'pinsight_w9_quarantine'])
        subprocess.run(['docker', 'exec', '-i', container_name, 'pg_restore', '-U', 'postgres', '-d', 'pinsight_w9_quarantine', '--exit-on-error'],
                       input=backup, capture_output=True, check=True, timeout=60)
        quarantine_url = env['DATABASE_URL'].replace('/pinsight_w9_fresh?', '/pinsight_w9_quarantine?')
        quarantine = create_engine(quarantine_url)
        factory = sessionmaker(bind=quarantine, autoflush=False)
        try:
            with factory.begin() as db:
                assert not db.get(User, first).is_disabled
                reconcile_erasures(db, ledger)
            with factory() as db:
                assert db.get(User, first).is_disabled
                assert db.query(Portfolio).filter_by(user_id=first).count() == 0
                assert db.query(SourceBlob).filter_by(user_id=first).count() == 0
                assert sorted(sha256(bytes(b)).hexdigest() for b in db.scalars(select(SourceBlob.content).where(SourceBlob.user_id == second))) == surviving_sources
                try:
                    get_current_user(db, 'Bearer local-fixture-1')
                except AuthError:
                    pass
                else:
                    raise AssertionError('Restored erased user was reprovisioned')
                assert db.scalar(select(func.count()).select_from(Base.metadata.tables['benchmark_history'])) == 1
                assert db.execute(text('SELECT version_num FROM alembic_version')).scalar() == 'f23c619d830b'
        finally:
            quarantine.dispose()
        checked('Private backup restores into quarantine and newer erasures prevent account resurrection before attachment')
        # Explicitly exercise local 30-day request/audit collection without
        # deleting erasure ledger or unrelated owner data.
        with SessionLocal.begin() as db:
            rows = db.scalars(select(AccountRequest).where(AccountRequest.user_id == first)).all()
            for row in rows:
                row.finished_at = datetime.now(timezone.utc) - timedelta(days=31)
        processor.once()
        with SessionLocal() as db:
            assert db.query(AccountRequest).filter_by(user_id=first).count() == 0
            assert db.query(AccountErasure).filter_by(user_id=first).count() == 1
            assert db.query(AccountAudit).filter_by(user_id=first).count() == 0
        checked('Thirty-day request/audit retention runs without dropping the minimal erasure ledger')
        report['tracked_source_dirty_after'] = bool(run(['git', 'diff', '--name-only', 'HEAD']).stdout.strip())
        if os.environ.get('CI') == 'true' and report['tracked_source_dirty_after']:
            raise RuntimeError('Rehearsal changed tracked source')
        report['passed'] = True
        engine.dispose()
    except Exception as error:
        for log in logs:
            log.flush()
        private = ROOT / '.local-reports/w9-rehearsal-private.log'
        private.parent.mkdir(exist_ok=True)
        private.write_text('\n'.join(p.name + '\n' + p.read_text(errors='replace')[-100_000:]
                                     for p in folder.glob('*.log'))[-1_000_000:])
        report['failure_type'] = type(error).__name__
        raise
    finally:
        if created:
            run(['docker', 'unpause', container_name], check=False)
        for process in reversed(processes):
            stop_owned_process(process)
        for log in logs:
            log.close()
        report['owned_processes_stopped'] = all(p.poll() is not None for p in processes)
        report['disposable_database_removed'] = not created or run(['docker', 'stop', container_name], check=False).returncode == 0
        temporary.cleanup()
        report['private_backups_removed'] = not folder.exists()
        report['passed'] = report['passed'] and all(report[k] for k in (
            'owned_processes_stopped', 'disposable_database_removed', 'private_backups_removed'))
        report['ended'] = datetime.now(timezone.utc).isoformat()
        path = ROOT / '.local-reports/w9.json'
        path.parent.mkdir(exist_ok=True)
        path.write_text(json.dumps(report, indent=2) + '\n')
        print('W9 local rehearsal: ' + ('PASS' if report['passed'] else 'FAIL'), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
