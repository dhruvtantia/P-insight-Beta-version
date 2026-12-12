"""Real synthetic W8 browser acceptance with disposable PostgreSQL/API/worker."""

from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from urllib.request import urlopen
from uuid import uuid4

from check_w4_import import ROOT, BACKEND, run, free_port, checkout_identity, postgres_tcp_ready


def main(*, stage='w8'):
    if stage not in {'w8', 'w9'}:
        raise ValueError('Unknown browser stage')
    report = dict(stage=stage.upper() + '-core-browser', synthetic_only=True, passed=False,
                  started=datetime.now(timezone.utc).isoformat(), checks=[])
    name = 'pinsight-' + stage + '-browser-' + uuid4().hex[:10]
    created = False
    processes = []
    temporary = tempfile.TemporaryDirectory(prefix='pinsight-' + stage + '-browser-')
    logs = []
    node = shutil.which('node')
    frontend = ROOT / 'frontend'
    screenshots = ROOT / '.local-reports' / (stage + '-screenshots')
    screenshots.mkdir(parents=True, exist_ok=True)
    run_screenshots = Path(temporary.name) / 'screenshots'
    run_screenshots.mkdir()

    def checked(label):
        report['checks'].append(dict(name=label, passed=True))
        print(label + ': PASS', flush=True)

    def until(predicate, timeout=60):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                if predicate():
                    return
            except (OSError, ValueError):
                pass
            time.sleep(.2)
        raise RuntimeError('Synthetic browser service did not become ready')

    def start(command, env, cwd, label):
        log = open(Path(temporary.name) / (label + '.log'), 'wb')
        logs.append(log)
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=log, stderr=log, start_new_session=True)
        processes.append(process)
        return process

    try:
        report.update(checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'),
                                        require_clean=os.environ.get('CI') == 'true'))
        if not node or subprocess.check_output([node, '--version'], text=True).strip() != 'v24.19.0':
            raise RuntimeError('Pinned Node 24.19.0 is required')
        if not (frontend / 'node_modules/@playwright/test/cli.js').is_file():
            raise RuntimeError('Install locked frontend development dependencies first')
        run(['docker', 'run', '--rm', '-d', '--name', name, '-e', 'POSTGRES_PASSWORD=synthetic-only',
             '-e', 'POSTGRES_DB=pinsight_w8', '-p', '127.0.0.1::5432', 'postgres:16'])
        created = True
        until(lambda: postgres_tcp_ready(name))
        db_port = run(['docker', 'port', name, '5432']).stdout.strip().rsplit(':', 1)[1]
        api_port, frontend_port = free_port(), free_port()
        while frontend_port == api_port:
            frontend_port = free_port()
        api_url, frontend_url = f'http://127.0.0.1:{api_port}', f'http://127.0.0.1:{frontend_port}'
        env = {**os.environ, 'APP_ENV': 'test', 'AUTH_ENABLED': 'true', 'LOCAL_IDENTITY_ENABLED': 'true',
               'ACCOUNT_FULFILLMENT_ENABLED': 'true' if stage == 'w9' else 'false',
               'PINSIGHT_SYNTHETIC_ONLY': 'true', 'PINSIGHT_DATA_REGION': 'local-synthetic',
               'SUPABASE_URL': 'http://identity.invalid', 'SUPABASE_JWT_SECRET': '',
               'DATABASE_URL': f'postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{db_port}/pinsight_w8',
               'LOCAL_DB_BOOTSTRAP': 'false', 'FRONTEND_URL': frontend_url, 'ALLOWED_ORIGINS': '',
               'EXTERNAL_PROVIDER_INTEGRATION_ENABLED': 'false', 'LIVE_API_ENABLED': 'false',
               'JOB_PROVIDER_MODE': 'offline', 'JOB_POLL_SECONDS': '.1', 'UPLOAD_SCHEDULE_ENRICHMENT': 'true',
               'FEATURE_HISTORY': 'false', 'FEATURE_QUANT': 'false', 'FEATURE_NEWS': 'false',
               'FEATURE_ADVISOR': 'false', 'FEATURE_FUNDAMENTALS': 'false', 'FEATURE_MARKET_DATA': 'false',
               'FEATURE_WATCHLIST': 'false', 'FEATURE_PORTFOLIO_CORE': 'true', 'FEATURE_UPLOAD': 'true',
               'PYTHONPATH': str(BACKEND)}
        run([sys.executable, '-m', 'alembic', 'upgrade', 'head'], env=env)
        if stage == 'w9':
            run([sys.executable, '-c', 'from app.local_runtime import seed\nfrom app.db.database import SessionLocal\nwith SessionLocal.begin() as db: seed(db)'], env=env)
        checked('Fresh PostgreSQL migration and explicit local-only session/feature configuration')
        start([sys.executable, '-m', 'uvicorn', 'app.main:app', '--host', '127.0.0.1', '--port', str(api_port)], env, BACKEND, 'api')
        until(lambda: urlopen(api_url + '/readiness', timeout=2).status == 200)
        browser_env = {**env, 'PINSIGHT_W8_API_URL': api_url, 'PINSIGHT_W8_FRONTEND_URL': frontend_url,
                       'PINSIGHT_W8_BACKEND': str(BACKEND), 'PINSIGHT_W8_PYTHON': sys.executable,
                       'PINSIGHT_W8_SCREENSHOTS': str(run_screenshots), 'NODE_ENV': 'development',
                       'NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED': 'true', 'NEXT_PUBLIC_AUTH_PROVIDER_APPROVED': 'false',
                       'NEXT_PUBLIC_API_URL': api_url, 'NEXT_PUBLIC_SUPABASE_URL': '', 'NEXT_PUBLIC_SUPABASE_ANON_KEY': ''}
        frontend_env = {key: value for key, value in browser_env.items() if key not in {'DATABASE_URL', 'SUPABASE_JWT_SECRET'}}
        # Next writes next-env.d.ts and tsconfig as well as build output. Serve an
        # isolated source copy, excluding local environment files and old output,
        # so acceptance cannot mutate the reviewed checkout or developer server.
        isolated_frontend = Path(temporary.name) / 'frontend'
        shutil.copytree(frontend, isolated_frontend, ignore=shutil.ignore_patterns(
            'node_modules', '.next*', '.env*', '*.tsbuildinfo', 'test-results', 'playwright-report'))
        (isolated_frontend / 'node_modules').symlink_to(frontend / 'node_modules', target_is_directory=True)
        frontend_env.pop('PINSIGHT_NEXT_DIST_DIR', None)
        start([node, str(frontend / 'node_modules/next/dist/bin/next'), 'dev', '--hostname', '127.0.0.1', '--port', str(frontend_port)],
              frontend_env, isolated_frontend, 'frontend')
        report['browser_source_isolated'] = True
        until(lambda: urlopen(frontend_url + '/login', timeout=5).status == 200, timeout=120)
        checked('Real API and isolated Next browser runtime start with external feeds disabled')
        runner = start([node, 'node_modules/@playwright/test/cli.js', 'test', '--config=' + ('playwright-w9.config.mjs' if stage == 'w9' else 'playwright.config.mjs')],
                       browser_env, frontend, 'playwright')
        runner.wait(timeout=900)
        output = (Path(temporary.name) / 'playwright.log').read_text(errors='replace')
        private_log = ROOT / '.local-reports' / (stage + '-browser-private.log')
        private_log.write_text(output[-1_000_000:])
        if runner.returncode:
            raise RuntimeError('W8 browser checks failed; inspect the local synthetic-only diagnostic log')
        import re
        matches = re.findall(r'(\d+) passed', output)
        if not matches:
            raise RuntimeError('Browser runner did not report executed tests')
        report['browser_tests'] = int(matches[-1])
        if report['browser_tests'] != (1 if stage == 'w9' else 18):
            raise RuntimeError('All configured desktop/mobile browser checks must execute')
        report['screenshots'] = []
        for project in ('desktop', 'mobile'):
            for screen in (('account',) if stage == 'w9' else ('upload', 'holdings')):
                filename = project + '-' + screen + '.png'
                source = run_screenshots / filename
                if not source.is_file():
                    raise RuntimeError('Required browser screenshot is missing')
                data = source.read_bytes()
                (screenshots / filename).write_bytes(data)
                report['screenshots'].append({'name': filename, 'sha256': sha256(data).hexdigest()})
        if stage == 'w9':
            checked('Desktop/mobile private export, lost receipt recovery, deletion and surviving owner journey')
            checked('Account controls survive portfolio/feature outage; local recovery is honest and accessibility passes')
        else:
            checked('Desktop and mobile real CSV/XLSX, reload, switch, refresh and logout journeys')
            checked('Private session/selection fences, fault/retry, terminal polling and cross-user direct URLs')
            checked('Keyboard navigation, contained tables, screenshots and WCAG upload/holdings checks')
        report['tracked_source_dirty_after'] = bool(run(['git', 'diff', '--name-only', 'HEAD']).stdout.strip())
        if os.environ.get('CI') == 'true' and report['tracked_source_dirty_after']:
            raise RuntimeError('Browser acceptance changed tracked source')
        report['passed'] = True
    except Exception as error:
        report['failure_type'] = type(error).__name__
        raise
    finally:
        report['process_exits_before_cleanup'] = [p.poll() for p in processes]
        if not report['passed']:
            diagnostic = ROOT / '.local-reports' / (stage + '-runtime-private.log')
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0)
            try:
                with os.fdopen(os.open(diagnostic, flags, 0o600), 'wb') as output:
                    os.fchmod(output.fileno(), 0o600)
                    for handle in logs:
                        output.write((Path(handle.name).name + '\n').encode())
                        output.write(Path(handle.name).read_bytes()[-250000:])
                report['runtime_diagnostics_saved'] = True
            except OSError:
                # A full disk or unwritable log must never prevent owned-process cleanup.
                report['runtime_diagnostics_saved'] = False
        for process in reversed(processes):
            if process.poll() is None:
                os.killpg(process.pid, signal.SIGTERM)
                try:
                    process.wait(timeout=15)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait(timeout=5)
        for log in logs:
            log.close()
        report['owned_processes_stopped'] = all(process.poll() is not None for process in processes)
        report['disposable_database_removed'] = not created or run(['docker', 'stop', name], check=False).returncode == 0
        report['passed'] = report['passed'] and report['owned_processes_stopped'] and report['disposable_database_removed']
        temporary.cleanup()
        report['ended'] = datetime.now(timezone.utc).isoformat()
        path = ROOT / '.local-reports' / (stage + '-browser.json' if stage == 'w9' else 'w8.json')
        path.write_text(json.dumps(report, indent=2) + '\n')
        print(stage.upper() + ' browser acceptance: ' + ('PASS' if report['passed'] else 'FAIL'), flush=True)
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
