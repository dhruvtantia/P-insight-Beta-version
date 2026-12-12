"""Disposable synthetic W0-W4 acceptance; never accepts a database destination.

Run with the backend's locked Python environment. Creates its own PostgreSQL
container and two API processes, exercises restart/concurrency/failure, then
removes only those resources. W5 enrichment and external providers are disabled.
"""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
import re
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'backend'
FIXTURES = BACKEND / 'tests/fixtures/w4'


def run(command, *, env=None, check=True):
    return subprocess.run(command, cwd=BACKEND, env=env, check=check,
                          capture_output=True, text=True, timeout=90)


def free_port():
    with socket.socket() as bound:
        bound.bind(('127.0.0.1', 0))
        return bound.getsockname()[1]


def postgres_tcp_ready(container):
    # The image's bootstrap server accepts Unix sockets before TCP is available.
    return run(['docker', 'exec', container, 'pg_isready', '-h', '127.0.0.1',
                '-U', 'postgres'], check=False).returncode == 0


def checkout_identity(*, expected_commit=None, require_clean=False):
    """Separate CI's untracked tool environments from changes to tested source."""
    identity = {
        'commit': run(['git', 'rev-parse', 'HEAD']).stdout.strip(),
        'dirty': bool(run(['git', 'status', '--porcelain']).stdout.strip()),
        'tracked_source_dirty': bool(run(['git', 'diff', '--name-only', 'HEAD']).stdout.strip()),
        'tested_tree': run(['git', 'rev-parse', 'HEAD^{tree}']).stdout.strip(),
    }
    if require_clean and identity['tracked_source_dirty']:
        raise RuntimeError('Acceptance requires unchanged tracked sources')
    if expected_commit:
        if not re.fullmatch(r'[0-9a-fA-F]{40}', expected_commit):
            raise RuntimeError('Expected acceptance commit must be a full SHA')
        expected_tree = run(['git', 'rev-parse', expected_commit + '^{tree}']).stdout.strip()
        if expected_tree != identity['tested_tree']:
            raise RuntimeError('Acceptance checkout differs from the expected source tree')
        identity['expected_commit'] = expected_commit
    return identity


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, default=ROOT / '.local-reports/w4.json')
    args = parser.parse_args()
    report = {'stage': 'W0-W4-local-import', 'synthetic_only': True, 'passed': False,
              'started': datetime.now(timezone.utc).isoformat(), 'checks': [],
              'linux_parser_memory_limit': sys.platform.startswith('linux')}
    name = 'pinsight-w4-accept-' + uuid4().hex[:10]
    created = False
    processes = []
    temporary = tempfile.TemporaryDirectory(prefix='pinsight-w4-accept-')
    bootstrap = Path(temporary.name) / 'bootstrap-delay.sql'
    bootstrap.write_text('SELECT pg_sleep(8);\n')
    env = os.environ.copy()
    env.update(APP_ENV='test', AUTH_ENABLED='true', LOCAL_IDENTITY_ENABLED='true',
               PINSIGHT_SYNTHETIC_ONLY='true', PINSIGHT_DATA_REGION='local-synthetic',
               SUPABASE_URL='http://identity.invalid', SUPABASE_JWT_SECRET='',
               LOCAL_DB_BOOTSTRAP='false', LIVE_API_ENABLED='false', LOG_LEVEL='WARNING',
               UPLOAD_ISOLATE_PARSER='true', UPLOAD_SCHEDULE_ENRICHMENT='false',
               FEATURE_UPLOAD='true', FEATURE_PORTFOLIO_CORE='true',
               FRONTEND_URL='http://localhost:3000', ALLOWED_ORIGINS='',
               PYTHONPATH=str(BACKEND))

    def checked(label):
        report['checks'].append({'name': label, 'passed': True})

    try:
        report.update(checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'),
                                        require_clean=os.environ.get('CI') == 'true'))
        run(['docker', 'run', '--rm', '-d', '--name', name,
             '-e', 'POSTGRES_PASSWORD=synthetic-only', '-e', 'POSTGRES_DB=pinsight_w4_upgrade',
             '-v', str(bootstrap) + ':/docker-entrypoint-initdb.d/10-delay.sql:ro',
             '-p', '127.0.0.1::5432', 'postgres:16'])
        created = True
        deadline = time.monotonic() + 30
        while run(['docker', 'exec', name, 'pg_isready', '-U', 'postgres'], check=False).returncode:
            if time.monotonic() > deadline:
                raise RuntimeError('Synthetic database startup timed out')
            time.sleep(.2)
        assert not postgres_tcp_ready(name), 'Bootstrap must not count as TCP readiness'
        while not postgres_tcp_ready(name):
            if time.monotonic() > deadline:
                raise RuntimeError('Synthetic database TCP startup timed out')
            time.sleep(.2)
        checked('database readiness rejects socket-only bootstrap until TCP connections are available')
        port = run(['docker', 'port', name, '5432']).stdout.strip().rsplit(':', 1)[1]
        env['DATABASE_URL'] = f'postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_w4_upgrade'
        run([sys.executable, '-m', 'alembic', 'upgrade', '9c6e8f4a2b11'], env=env)
        run([sys.executable, '-c', 'from app.local_runtime import seed\nfrom app.db.database import SessionLocal\nwith SessionLocal.begin() as db: seed(db)'], env=env)
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        run([sys.executable, '-c', 'from app.db.database import SessionLocal\nfrom app.models.portfolio import Portfolio,Holding\nwith SessionLocal() as db:\n assert db.query(Portfolio).count()==2 and db.query(Holding).count()==2'], env=env)
        checked('W3-to-W4 migration preserves prior portfolios')
        run(['docker', 'exec', name, 'createdb', '-U', 'postgres', 'pinsight_w4_fresh'])
        env['DATABASE_URL'] = env['DATABASE_URL'].replace('pinsight_w4_upgrade', 'pinsight_w4_fresh')
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        checked('empty PostgreSQL database migrates to W4 head')
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))

        import httpx
        from app.db.database import SessionLocal
        from app.models.portfolio import Portfolio, Holding
        from app.models.revision import PortfolioRevision, HoldingRevision, SourceObject
        from app.models.snapshot import Snapshot, SnapshotHolding
        from app.models.source_blob import SourceBlob
        from app.models.import_command import ImportCommand
        from app.models.user import User
        from app.services.revision_service import RevisionService
        from app.services.import_command_service import execute_import
        from app.services.upload_file_utils import UploadServiceError
        from tests.test_upload_archives import archive_file, BAD_ARCHIVES
        from tests.test_w4_workbook_contract import worksheet_case, relocated_worksheet

        models = [Portfolio, Holding, PortfolioRevision, HoldingRevision, SourceObject,
                  SourceBlob, Snapshot, SnapshotHolding, ImportCommand]

        def state():
            with SessionLocal() as db:
                return {model.__tablename__: {
                    getattr(row, model.__mapper__.primary_key[0].name): {
                        column.name: getattr(row, column.name) for column in model.__table__.columns
                    } for row in db.query(model).all()
                } for model in models}

        def start_api(*, upload=True):
            api_port = free_port()
            log = open(Path(temporary.name) / f'api-{api_port}.log', 'wb')
            api_env = {**env, 'FEATURE_UPLOAD': 'true' if upload else 'false'}
            process = subprocess.Popen([sys.executable, '-m', 'uvicorn', 'app.main:app',
                '--host', '127.0.0.1', '--port', str(api_port), '--log-level', 'warning'],
                cwd=BACKEND, env=api_env, stdout=log, stderr=subprocess.STDOUT)
            processes.append((process, log))
            base = f'http://127.0.0.1:{api_port}'
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError('Synthetic API startup failed')
                try:
                    if httpx.get(base + '/readiness', timeout=1).status_code == 200:
                        return base, process
                except httpx.HTTPError:
                    pass
                time.sleep(.1)
            raise RuntimeError('Synthetic API readiness timed out')

        first, api_process = start_api()
        second, _ = start_api()
        headers = {'Authorization': 'Bearer local-fixture-1'}
        other_headers = {'Authorization': 'Bearer local-fixture-2'}
        assert httpx.get(first + '/api/v1/portfolios/', timeout=5).status_code == 401
        assert httpx.get(first + '/api/v1/portfolios/', headers=headers, timeout=5).status_code == 200
        assert httpx.get(first + '/api/v1/portfolios/', headers=other_headers, timeout=5).status_code == 200
        with SessionLocal() as db:
            owner = db.query(User).filter_by(supabase_user_id='00000000-0000-4000-8000-000000000001').one().id
        checked('W1 readiness and W2 synthetic owner isolation')

        expected = json.loads((FIXTURES / 'golden.expected.json').read_text())
        previews = {}
        def request(path, *, content, filename, fields=None, base=None, who=None):
            return httpx.post((base or first) + path, headers=who or headers,
                              files={'file': (filename, content)}, data=fields or {}, timeout=45)

        def fields(content, key, mapping):
            return {'source_digest': sha256(content).hexdigest(), 'import_command_id': key,
                    'column_mapping': json.dumps(mapping)}

        for extension in ('csv', 'xlsx'):
            filename = f'golden.{extension}'
            content = (FIXTURES / filename).read_bytes()
            preview = request('/api/v1/upload/parse', content=content, filename=filename)
            assert preview.status_code == 200
            p = preview.json()
            assert p['source_digest'] == sha256(content).hexdigest()
            assert (p['rows_valid'], p['rows_invalid']) == (2, 0)
            for row, wanted in zip(p['preview_rows'], expected, strict=True):
                assert all(row[key] == value for key, value in wanted.items())
            previews[extension] = p
        assert previews['csv']['preview_rows'] == previews['xlsx']['preview_rows']
        checked('CSV/XLSX golden mapping, decimals, dates, identifiers and classes agree')
        xlsx_content = (FIXTURES / 'golden.xlsx').read_bytes()
        xlsx_result = request('/api/v1/upload/v2/confirm', content=xlsx_content, filename='golden.xlsx',
            fields=fields(xlsx_content, 'synthetic-native-xlsx', previews['xlsx']['detected_mapping']))
        assert xlsx_result.status_code == 200
        with SessionLocal() as db:
            reader = RevisionService(db, user_id=owner)
            xlsx_portfolio = xlsx_result.json()['portfolio_id']
            xlsx_revision = reader.get_active(portfolio_id=xlsx_portfolio)
            assert reader.source_content(portfolio_id=xlsx_portfolio, revision_id=xlsx_revision.id) == xlsx_content
            for row, wanted in zip(reader.holdings(portfolio_id=xlsx_portfolio, revision_id=xlsx_revision.id), expected, strict=True):
                assert all(row.payload[key] == value for key, value in wanted.items())
        checked('native XLSX acceptance preserves decimal/date fields and exact original bytes')
        content = (FIXTURES / 'golden.csv').read_bytes()
        mapping = previews['csv']['detected_mapping']
        key = 'synthetic-canonical-create'
        command = fields(content, key, mapping)
        created_result = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv', fields=command)
        assert created_result.status_code == 200
        saved_response = created_result.json()
        portfolio = saved_response['portfolio_id']
        assert saved_response['enrichment_started'] is False
        baseline = state()
        paths = ['/api/v1/upload/confirm', '/api/v1/upload/v2/confirm', '/api/v1/portfolio/upload']
        for path in paths:
            result = request(path, content=content, filename='golden.csv', fields=command)
            assert result.status_code == 200 and state() == baseline
        revision = httpx.get(first + f'/api/v1/portfolios/{portfolio}/revisions/active', headers=headers).json()
        for row, wanted in zip(revision['holdings'], expected, strict=True):
            assert all(row[key] == value for key, value in wanted.items())
        with SessionLocal() as db:
            assert RevisionService(db, user_id=owner).source_content(portfolio_id=portfolio, revision_id=revision['revision_id']) == content
        assert httpx.get(first + f'/api/v1/portfolios/{portfolio}/revisions/active', headers=other_headers).status_code == 404
        checked('W3 revision/source durability and canonical wrapper replay')
        read = httpx.get(first + '/api/v1/portfolio/?mode=uploaded', headers=headers)
        assert read.status_code == 200
        for row, wanted in zip(read.json(), expected, strict=True):
            assert all(row[key] == value for key, value in wanted.items())
        full = httpx.get(first + '/api/v1/portfolio/full?mode=uploaded', headers=headers)
        assert full.status_code == 200 and full.json()['summary']['total_value'] == 492.5
        checked('adjacent portfolio read returns accepted positions and expected synthetic total')

        def simultaneous(path, command_fields, filename='golden.csv', data=content):
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(request, path, content=data, filename=filename,
                                       fields=command_fields, base=base) for base in (first, second)]
                return [future.result() for future in futures]

        concurrent = simultaneous('/api/v1/upload/v2/confirm', fields(content, 'synthetic-concurrent', mapping))
        assert all(result.status_code == 200 for result in concurrent)
        assert concurrent[0].json() == concurrent[1].json()
        portfolio = concurrent[0].json()['portfolio_id']
        with SessionLocal() as db:
            assert db.query(PortfolioRevision).filter_by(portfolio_id=portfolio).count() == 1
            assert db.query(Snapshot).filter_by(portfolio_id=portfolio).count() == 1
        target = f'/api/v1/portfolios/{portfolio}/refresh'
        refreshed = simultaneous(target, fields(content, 'synthetic-refresh-repeat', mapping))
        assert all(result.status_code == 200 for result in refreshed)
        assert refreshed[0].json() == refreshed[1].json()
        with SessionLocal() as db:
            assert db.query(PortfolioRevision).filter_by(portfolio_id=portfolio).count() == 2
            assert db.query(Snapshot).filter_by(portfolio_id=portfolio).count() == 3
        checked('two API processes: duplicate create/refresh commit exactly once')

        with SessionLocal() as db:
            expected_revision = db.get(Portfolio, portfolio).active_revision_id
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(request, target, content=content, filename='golden.csv',
                fields={**fields(content, f'synthetic-competing-{number}', mapping),
                        'expected_revision_id': str(expected_revision)}, base=base)
                for number, base in enumerate((first, second))]
            outcomes = [future.result().status_code for future in futures]
        assert sorted(outcomes) == [200, 409]
        checked('competing refreshes with the same expected revision conflict safely')

        race_content = content.replace(b'Synthetic only', b'Synthetic delete race')
        old_race = request('/api/v1/upload/v2/confirm', content=race_content, filename='golden.csv',
                           fields=fields(race_content, 'synthetic-delete-old', mapping))
        assert old_race.status_code == 200
        old_race_id = old_race.json()['portfolio_id']
        with ThreadPoolExecutor(max_workers=2) as pool:
            deleting = pool.submit(httpx.delete, first + f'/api/v1/portfolios/{old_race_id}', headers=headers, timeout=30)
            importing = pool.submit(request, '/api/v1/upload/v2/confirm', content=race_content, filename='golden.csv',
                                    fields=fields(race_content, 'synthetic-delete-new', mapping), base=second)
            deleted, new_race = deleting.result(), importing.result()
        assert deleted.status_code == new_race.status_code == 200
        with SessionLocal() as db:
            reader = RevisionService(db, user_id=owner)
            new_race_id = new_race.json()['portfolio_id']
            active = reader.get_active(portfolio_id=new_race_id)
            assert reader.source_content(portfolio_id=new_race_id, revision_id=active.id) == race_content
            assert db.query(Portfolio).filter_by(user_id=owner, is_active=True).count() == 1
        checked('concurrent final-source deletion and re-import preserve exactly one active accepted result')

        before = state()
        changed = request('/api/v1/upload/v2/confirm', content=content.replace(b'0.125', b'0.25'), filename='golden.csv', fields=command)
        assert changed.status_code == 409 and state() == before
        denied = request(target, content=content, filename='golden.csv', fields=fields(content, 'foreign-refresh', mapping), who=other_headers)
        assert denied.status_code == 404 and state() == before
        same_key_other_owner = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv', fields=command, who=other_headers)
        assert same_key_other_owner.status_code == 200
        checked('changed-byte conflicts and owner-separated command keys')

        reject_paths = ['/api/v1/upload/parse', *paths, target]
        before = state()
        variants = [(archive_file(kind), 422) for kind in BAD_ARCHIVES]
        variants += [(worksheet_case(kind), 413 if kind in ('wide', 'far-row') else 422)
                     for kind in ('wide', 'far-row', 'precision', 'large-integer', 'entity',
                                  'duplicate-row', 'conditional', 'column-style', 'row-style')]
        for number, (bad, expected_status) in enumerate(variants):
            for path in reject_paths:
                result = request(path, content=bad, filename='synthetic-bad.xlsx',
                                 fields=fields(bad, f'synthetic-reject-{number}', mapping))
                unchanged = state() == before
                assert result.status_code == expected_status and unchanged, (
                    f'fixture={number}; route={path}; expected={expected_status}; '
                    f'actual={result.status_code}; saved_data_unchanged={unchanged}'
                )
        for bad in (b'\xff\xfe', b'ticker,quantity,average_cost,quantity\nSYNTH,1,100,2\n'):
            for path in reject_paths:
                result = request(path, content=bad, filename='synthetic-bad.csv', fields=fields(bad, 'synthetic-reject-csv', mapping))
                assert result.status_code == 422 and state() == before
        checked(f'{len(variants) * 5 + 10} malformed/archive/XML requests preserve all nine saved-data tables')

        before = state()
        relocated_mapping = {'ticker': 'ticker', 'quantity': 'quantity', 'average_cost': 'average_cost'}
        for part in ('xl/custom/positions.xml', 'xl/custom/positions.bin'):
            valid = relocated_worksheet(part)
            preview = request('/api/v1/upload/parse', content=valid, filename='relocated.xlsx')
            assert preview.status_code == 200 and preview.json()['preview_rows'][0]['average_cost'] == 100
            for bad in (relocated_worksheet(part, value='100.000000000000001'),
                        relocated_worksheet(part, invalid_root=True),
                        relocated_worksheet(part, value='100.000000000000001',
                            relationship_type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles')):
                for path in reject_paths:
                    result = request(path, content=bad, filename='relocated.xlsx',
                                     fields=fields(bad, 'synthetic-relocated-worksheet', relocated_mapping))
                    assert result.status_code == 422 and state() == before
        reserved = relocated_worksheet('xl/custom/positions.RELS')
        for path in reject_paths:
            result = request(path, content=reserved, filename='relocated.xlsx',
                             fields=fields(reserved, 'synthetic-reserved-worksheet', relocated_mapping))
            assert result.status_code == 422 and state() == before
        non_xml_book = relocated_worksheet('xl/custom/positions.bin', workbook_part='xl/custombook.bin')
        preview = request('/api/v1/upload/parse', content=non_xml_book, filename='relocated.xlsx')
        assert preview.status_code == 200 and preview.json()['preview_rows'][0]['average_cost'] == 100
        wrong_type = relocated_worksheet('xl/custom/positions.bin', workbook_part='xl/custombook.bin',
            value='100.000000000000001',
            relationship_type='http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles')
        for path in reject_paths:
            result = request(path, content=wrong_type, filename='relocated.xlsx',
                             fields=fields(wrong_type, 'synthetic-workbook-graph', relocated_mapping))
            assert result.status_code == 422 and state() == before
        checked('relationship-located worksheets retain exact values and reject lossy or malformed data across all wrappers')

        original_accept = RevisionService.accept
        def fail_after_staging(self, **values):
            original_accept(self, **values)
            raise RuntimeError('synthetic acceptance failure after staging')
        for target_id in (None, portfolio):
            before = state()
            with patch.object(RevisionService, 'accept', fail_after_staging):
                try:
                    asyncio.run(execute_import(filename='golden.csv', content=content, column_mapping=json.dumps(mapping),
                        user_id=owner, source_digest=sha256(content).hexdigest(),
                        import_command_id=f'synthetic-failure-{target_id}', portfolio_id=target_id))
                except UploadServiceError as error:
                    assert error.status_code == 500
                else:
                    raise AssertionError('Injected failure did not reject acceptance')
            assert state() == before
        checked('PostgreSQL create/refresh faults roll back source, revision, snapshots and receipt')

        from app.services import import_command_service
        real_commit = import_command_service.commit_acceptance
        def commit_then_disconnect(db):
            real_commit(db)
            raise RuntimeError('synthetic lost commit acknowledgement')
        retry_key = 'synthetic-commit-ack-loss'
        with patch.object(import_command_service, 'commit_acceptance', commit_then_disconnect):
            try:
                asyncio.run(execute_import(filename='golden.csv', content=content, column_mapping=json.dumps(mapping),
                    user_id=owner, source_digest=sha256(content).hexdigest(), import_command_id=retry_key))
            except UploadServiceError as error:
                assert error.status_code == 500
            else:
                raise AssertionError('Expected lost acknowledgement')
        durable = state()
        replay = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv', fields=fields(content, retry_key, mapping))
        assert replay.status_code == 200 and state() == durable
        portfolio = replay.json()['portfolio_id']
        target = f'/api/v1/portfolios/{portfolio}/refresh'
        reject_paths = ['/api/v1/upload/parse', *paths, target]
        checked('lost commit acknowledgement retries the original durable result without duplicate writes')

        from sqlalchemy import select
        with SessionLocal() as lock_holder:
            lock_holder.scalar(select(User).where(User.id == owner).with_for_update())
            before = state()
            started_waiting = time.monotonic()
            busy = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv',
                           fields=fields(content, 'synthetic-lock-budget', mapping), base=second)
            assert busy.status_code == 503 and time.monotonic() - started_waiting < 12
            assert state() == before
        recovered = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv',
                            fields=fields(content, 'synthetic-lock-budget', mapping))
        assert recovered.status_code == 200
        portfolio = recovered.json()['portfolio_id']
        target = f'/api/v1/portfolios/{portfolio}/refresh'
        reject_paths = ['/api/v1/upload/parse', *paths, target]
        checked('PostgreSQL lock contention times out without writes and the same command recovers')

        before = state()
        api_process.terminate()
        api_process.wait(timeout=10)
        first, api_process = start_api()
        reread = httpx.get(first + f'/api/v1/portfolios/{portfolio}/revisions/active', headers=headers)
        assert reread.status_code == 200
        with SessionLocal() as db:
            assert RevisionService(db, user_id=owner).source_content(portfolio_id=portfolio, revision_id=reread.json()['revision_id']) == content
        assert state() == before
        checked('accepted revisions and original bytes survive API restart')

        disabled, _ = start_api(upload=False)
        for path in reject_paths:
            result = request(path, content=content, filename='golden.csv', fields=command, base=disabled)
            assert result.status_code == 503 and result.json()['detail']['status'] == 'disabled' and state() == before
        checked('disabled upload feature rejects all five routes without writes')

        with SessionLocal() as db:
            owner_portfolios = [row.id for row in db.query(Portfolio).filter_by(user_id=owner)]
        for portfolio_id in owner_portfolios:
            assert httpx.delete(first + f'/api/v1/portfolios/{portfolio_id}', headers=headers).status_code == 200
        with SessionLocal() as db:
            assert db.query(SourceObject).filter_by(user_id=owner).count() == 0
            assert db.query(SourceBlob).filter_by(user_id=owner).count() == 0
            assert all(row.portfolio_id is None and row.result == {} for row in db.query(ImportCommand).filter_by(user_id=owner))
        retry = request('/api/v1/upload/v2/confirm', content=content, filename='golden.csv', fields=command)
        assert retry.status_code == 409
        assert httpx.get(first + '/api/v1/portfolio/?mode=uploaded', headers=other_headers).status_code == 200
        checked('last-reference deletion removes private bytes and retains only retry tombstones')
        report['tracked_source_dirty_after'] = bool(run(['git', 'diff', '--name-only', 'HEAD']).stdout.strip())
        if os.environ.get('CI') == 'true' and report['tracked_source_dirty_after']:
            raise RuntimeError('Acceptance changed tracked source files')
        report['passed'] = True
    except Exception as error:
        report['failure_type'] = type(error).__name__
        raise
    finally:
        for process, log in reversed(processes):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
            log.close()
        if created:
            cleanup = run(['docker', 'stop', name], check=False)
            report['disposable_database_removed'] = cleanup.returncode == 0
            report['passed'] = report['passed'] and cleanup.returncode == 0
        temporary.cleanup()
        report['ended'] = datetime.now(timezone.utc).isoformat()
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + '\n')
        print(json.dumps(report, indent=2), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
