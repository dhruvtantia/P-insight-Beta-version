"""Disposable local lifecycle acceptance; never touches the personal volume."""
from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

import yaml

from local_release import LocalApp, ROOT, LocalError


def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


def main():
    report = {'stage': 'local-app', 'passed': False, 'synthetic_only': True, 'checks': [],
              'started': datetime.now(timezone.utc).isoformat()}
    def checked(name):
        report['checks'].append(name)
        print(name + ': PASS', flush=True)
    with tempfile.TemporaryDirectory(prefix='pinsight-local-accept-') as directory:
        folder = Path(directory)
        config = yaml.safe_load((ROOT / 'compose.w9.yml').read_text())
        api_port, ui_port = free_port(), free_port()
        while ui_port == api_port:
            ui_port = free_port()
        for service in ('api', 'worker', 'seed', 'migrate', 'maintenance'):
            config['services'][service]['environment'] = dict(config['services'][service]['environment'])
            config['services'][service]['environment']['FRONTEND_URL'] = f'http://127.0.0.1:{ui_port}'
            config['services'][service]['environment']['ALLOWED_ORIGINS'] = f'http://127.0.0.1:{ui_port}'
        config['services']['gateway']['ports'] = [f'127.0.0.1:{api_port}:8000', f'127.0.0.1:{ui_port}:3000']
        config['services']['frontend']['environment']['NEXT_PUBLIC_API_URL'] = f'http://127.0.0.1:{api_port}'
        config_path = folder / 'compose.json'
        config_path.write_text(json.dumps(config))
        options = dict(project='pinsight-local-accept-' + os.urandom(6).hex(), compose=str(config_path),
                       state=str(folder / 'state'), backups=str(folder / 'backups'),
                       api_port=api_port, frontend_port=ui_port)
        app = LocalApp(**options)
        try:
            with app.locked():
                app.up(build=False)
                checked('Full frontend/API/worker/database startup and readiness')
                app.run('exec', '-T', 'api', 'python', '-c',
                        "from pathlib import Path; assert not any(row.split()[1] == '00000000' for row in Path('/proc/net/route').read_text().splitlines()[1:])")
                app.run('exec', '-T', 'frontend', 'node', '-e',
                        "if(require('fs').readFileSync('/proc/net/route','utf8').trim().split('\\n').slice(1).some(r=>r.trim().split(/\\s+/)[1]==='00000000'))process.exit(1)")
                checked('Published loopback ports work with no container internet default route')
                # Atomic database rename must truly be transactional on native PostgreSQL.
                app.stop_writers()
                app.sql('CREATE DATABASE pinsight_restore_0000000000000000;')
                app.swap('pinsight_restore_0000000000000000', 'pinsight_previous_0000000000000000')
                app.swap('pinsight_previous_0000000000000000', 'pinsight_restore_0000000000000001')
                app.drop('pinsight_restore_0000000000000001')
                app.start_services()
                checked('Atomic PostgreSQL database promotion/rollback')
                import httpx
                client = httpx.Client(base_url=f'http://127.0.0.1:{api_port}', timeout=30)
                def login(account='first'):
                    response = client.post('/local/session', json={'account': account})
                    response.raise_for_status()
                    return {'Authorization': 'Bearer ' + response.json()['access_token']}
                first, second = login(), login('second')
                response = client.get('/api/v1/portfolios/', headers=first)
                response.raise_for_status()
                def dbsql(sql):
                    return app.run('exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1',
                                   '-U', 'p_insight', '-d', 'p_insight', input=sql.encode()).decode().strip()
                from openpyxl import Workbook
                csv = b'ticker,quantity,average_cost,current_price,sector\nTCS,2,100,120,Technology\n'
                workbook = Workbook()
                for row in [('ticker', 'quantity', 'average_cost', 'current_price', 'sector'),
                            ('INFY', 5, 80, 75, 'Technology')]:
                    workbook.active.append(row)
                stream = BytesIO()
                workbook.save(stream)
                for content, filename, owner in ((csv, 'golden.csv', first), (stream.getvalue(), 'golden.xlsx', second)):
                    response = client.post('/api/v1/upload/v2/confirm', headers=owner,
                        files={'file': (filename, content)}, data={
                            'column_mapping': json.dumps({x: x for x in ('ticker', 'quantity', 'average_cost', 'current_price', 'sector')}),
                            'source_digest': sha256(content).hexdigest(), 'import_command_id': os.urandom(16).hex()})
                    response.raise_for_status()
                deadline = time.monotonic() + 60
                while dbsql("SELECT count(*) FROM durable_jobs WHERE state IN ('queued','running','retrying');") != '0':
                    if time.monotonic() > deadline:
                        raise AssertionError('Offline upload jobs did not finish')
                    time.sleep(.5)
                assert dbsql('SELECT count(*) FROM source_blobs;') == '2'
                source_hashes = dbsql("SELECT string_agg(md5(content), ',' ORDER BY storage_key) FROM source_blobs;")
                checked('CSV and XLSX originals persist for two owners; offline jobs finish')
                # Native DB mutations provide an independent persistence oracle, not an API cache.
                backup = app.backup()
                assert backup.stat().st_mode & 0o777 == 0o600
                assert app.running() >= {'api', 'frontend', 'worker', 'postgres'}
                checked('Protected full database backup quiesces and resumes the app')
                # psql uses the active app DB for fixture changes only in this owned project.
                baseline = dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;")
                dbsql("UPDATE portfolios SET name = 'Synthetic changed after backup' WHERE user_id = 1;")
                changed = dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;")
                assert changed != baseline
                app.run('stop')
                app.up(build=False)
                assert dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;") == changed
                checked('Stop/up preserves changed portfolio data without reseeding over it')
                damaged = folder / 'damaged.zip'
                damaged.write_bytes(b'not a backup')
                try:
                    app.restore(damaged)
                except LocalError:
                    pass
                else:
                    raise AssertionError('Corrupt backup accepted')
                assert dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;") == changed
                assert app.running() >= {'api', 'frontend', 'worker'}
                checked('Corrupt backup rejected before touching active data or services')
                invalid_dump = folder / 'invalid-dump.zip'
                with zipfile.ZipFile(backup) as archive:
                    members = {name: archive.read(name) for name in archive.namelist()}
                members['database.dump'] = b'PGDMP-invalid-synthetic-dump'
                manifest = json.loads(members['manifest.json'])
                manifest['members']['database.dump'] = {'sha256': sha256(members['database.dump']).hexdigest(),
                                                        'size': len(members['database.dump'])}
                members['manifest.json'] = json.dumps(manifest).encode()
                with zipfile.ZipFile(invalid_dump, 'x') as archive:
                    for name, content in members.items():
                        archive.writestr(name, content)
                try:
                    app.restore(invalid_dump)
                except LocalError:
                    pass
                else:
                    raise AssertionError('Invalid PostgreSQL dump accepted')
                assert not app.journal.exists()
                assert dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;") == changed
                app.check()
                checked('Invalid database dump fails in quarantine and original app recovers')
                app.restore(backup)
                assert dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;") == baseline
                assert dbsql("SELECT string_agg(md5(content), ',' ORDER BY storage_key) FROM source_blobs;") == source_hashes
                assert client.get('/api/v1/portfolios/', headers=first).status_code == 401
                first, second = login(), login('second')
                assert client.get('/api/v1/portfolios/', headers=second).status_code == 200
                checked('Restore replaces data only after verification and invalidates stale browser sessions')
                # Isolated owned child: inject SIGKILL immediately after promotion, before service start.
                child_code = '''import sys,time,json\nfrom pathlib import Path\nsys.path.insert(0,sys.argv[1])\nfrom local_release import LocalApp\napp=LocalApp(**json.loads(sys.argv[2]))\noriginal=app.start_services\ndef start(services=("api","worker","frontend","gateway")):\n if app.journal.exists() and any(n.startswith("pinsight_previous_") for n in app.databases()):\n  Path(sys.argv[4]).write_text("promoted")\n  time.sleep(120)\n return original(services)\napp.start_services=start\nwith app.locked(): app.restore(Path(sys.argv[3]))\n'''
            marker = folder / 'promoted'
            with (folder / 'child.log').open('wb') as log:
                child = subprocess.Popen([sys.executable, '-c', child_code, str(ROOT / 'scripts'),
                                          json.dumps(options), str(backup), str(marker)],
                                         stdout=log, stderr=log, start_new_session=True)
                try:
                    deadline = time.monotonic() + 120
                    while not marker.exists() and child.poll() is None and time.monotonic() < deadline:
                        time.sleep(.2)
                    if not marker.exists():
                        raise AssertionError('Interruption injection never reached promotion')
                    os.killpg(child.pid, signal.SIGKILL)
                    child.wait(timeout=10)
                finally:
                    if child.poll() is None:
                        os.killpg(child.pid, signal.SIGKILL)
                        child.wait(timeout=10)
            with app.locked():
                assert app.journal.exists()
                app.up(build=False)
                assert not app.journal.exists()
                assert dbsql("SELECT md5(string_agg(row_to_json(p)::text, ',' ORDER BY id)) FROM portfolios p;") == baseline
                assert not any(n.startswith(('pinsight_restore_', 'pinsight_previous_')) for n in app.databases())
                checked('SIGKILL after promotion recovers original database and clears quarantine safely')
                first, second = login(), login('second')
                other_hash = dbsql('SELECT md5(content) FROM source_blobs WHERE user_id = 2;')
                response = client.post('/api/v1/account/requests/delete', headers=first)
                assert response.status_code == 202
                deadline = time.monotonic() + 60
                while dbsql('SELECT count(*) FROM account_erasures;') != '1':
                    if time.monotonic() > deadline:
                        raise AssertionError('Synthetic account erasure did not finish')
                    time.sleep(.5)
                app.restore(backup)
                assert dbsql('SELECT count(*) FROM source_blobs WHERE user_id = 1;') == '0'
                assert dbsql('SELECT is_disabled FROM users WHERE id = 1;') == 't'
                assert dbsql('SELECT md5(content) FROM source_blobs WHERE user_id = 2;') == other_hash
                assert client.get('/api/v1/portfolios/', headers=login()).status_code == 401
                assert client.get('/api/v1/portfolios/', headers=login('second')).status_code == 200
                checked('Restoring an older backup preserves newer erasures and the other owner originals')
                copies = len(list(app.backups.glob('*.zip')))
                app.run('down', '--remove-orphans')
                app.reset()
                assert len(list(app.backups.glob('*.zip'))) == copies + 1
                app.up(build=False)
                assert dbsql('SELECT count(*) FROM source_blobs;') == '0'
                assert dbsql('SELECT count(*) FROM users WHERE NOT is_disabled;') == '2'
                checked('Explicit reset backs up retained volumes even after containers were removed')
                app.check()
                checked('Final full-app sanity check')
                report['passed'] = True
        finally:
            app.run('down', '--volumes', '--remove-orphans')
            checked('Disposable resources removed; personal project untouched')
            destination = ROOT / '.local-reports' / 'local-app-acceptance.json'
            destination.parent.mkdir(exist_ok=True)
            destination.write_text(json.dumps(report, indent=2) + '\n')
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    raise SystemExit(main())
