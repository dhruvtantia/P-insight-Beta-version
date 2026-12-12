"""One-command synthetic local app. Requires Python 3.12+ and local Docker Desktop.

No cloud services, real identities, arbitrary database targets or port eviction.
"""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
from urllib.error import URLError
from urllib.request import urlopen
import zipfile

ROOT = Path(__file__).resolve().parents[1]
PROJECT = 'pinsight-w9-local'
SERVICES = ('api', 'worker', 'frontend', 'gateway')
MAX_DUMP = 1024 ** 3
MAX_JSON = 2 * 1024 ** 2


class LocalError(RuntimeError):
    """Actionable local failure safe to display without database contents."""


def private_dir(path):
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if path.is_symlink() or not path.is_dir() or path.stat().st_uid != os.getuid():
        raise LocalError('Local state directory must be owned by you and cannot be a symlink')
    path.chmod(0o700)


def read_json(path, limit=MAX_JSON):
    with path.open('rb') as handle:
        data = handle.read(limit + 1)
    if len(data) > limit:
        raise LocalError('Local metadata exceeds the supported limit')
    return json.loads(data)


def atomic_json(path, value):
    fd, name = tempfile.mkstemp(prefix='.pending-', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as handle:
            json.dump(value, handle, sort_keys=True)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(name, path)
        sync_dir(path.parent)
    finally:
        Path(name).unlink(missing_ok=True)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def local_endpoint(env):
    endpoint = env.get('DOCKER_HOST')
    if not endpoint:
        result = subprocess.run(['docker', 'context', 'inspect', '--format',
                                 '{{.Endpoints.docker.Host}}'], env=env,
                                check=True, capture_output=True, text=True, timeout=15)
        endpoint = result.stdout.strip()
    if not endpoint.startswith('unix:///'):
        raise LocalError('Use a local Docker Desktop Unix socket; remote Docker engines are refused')
    return endpoint


def validate_archive(path, destination):
    """Read bounded fixed members; never extract paths supplied by an archive."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_DUMP + 3 * MAX_JSON:
        raise LocalError('Backup is missing, a symlink, or exceeds the 1 GiB local limit')
    try:
        with zipfile.ZipFile(path) as archive:
            members = archive.infolist()
            if len(members) != 3 or {m.filename for m in members} != {
                'manifest.json', 'database.dump', 'erasures.json'
            }:
                raise LocalError('Backup must contain exactly the three expected members')
            for member in members:
                limit = MAX_DUMP if member.filename == 'database.dump' else MAX_JSON
                mode = member.external_attr >> 16
                if (member.file_size > limit or member.compress_type != zipfile.ZIP_STORED
                        or stat.S_ISLNK(mode) or member.flag_bits & 1):
                    raise LocalError('Unsupported or oversized backup member')
            manifest = json.loads(archive.read('manifest.json'))
            if (not isinstance(manifest, dict) or manifest.get('format') != 1 or manifest.get('profile') != 'synthetic-w9'
                    or not isinstance(manifest.get('heads'), list)):
                raise LocalError('Backup does not belong to the synthetic local profile')
            specifications = manifest.get('members')
            if not isinstance(specifications, dict) or any(
                not isinstance(specifications.get(name), dict) for name in ('database.dump', 'erasures.json')
            ):
                raise LocalError('Backup member metadata is invalid')
            for name in ('database.dump', 'erasures.json'):
                digest = sha256()
                size = 0
                with archive.open(name) as source, (destination / name).open('xb') as target:
                    while chunk := source.read(1024 * 1024):
                        size += len(chunk)
                        if size > (MAX_DUMP if name == 'database.dump' else MAX_JSON):
                            raise LocalError('Backup member exceeds the supported limit')
                        digest.update(chunk)
                        target.write(chunk)
                expected = specifications[name]
                if size != expected.get('size') or digest.hexdigest() != expected.get('sha256'):
                    raise LocalError('Backup integrity check failed; active data was not replaced')
            ledger = read_json(destination / 'erasures.json')
            if not isinstance(ledger, dict) or len(ledger) > 10_000:
                raise LocalError('Invalid backup erasure journal')
            for key, value in ledger.items():
                if (not isinstance(key, str) or not re.fullmatch('[a-f0-9]{64}', key) or not isinstance(value, str)
                        or len(value) > 64 or datetime.fromisoformat(value).tzinfo is None):
                    raise LocalError('Invalid backup erasure journal')
            return manifest, ledger
    except (zipfile.BadZipFile, json.JSONDecodeError, KeyError, ValueError, TypeError) as exc:
        raise LocalError('Backup is damaged or incompatible; active data was not replaced') from exc


class LocalApp:
    def __init__(self, *, project=PROJECT, compose=None, state=None, backups=None,
                 api_port=58009, frontend_port=3009):
        # Constructor injection is reserved for disposable acceptance tests, never a CLI option.
        if project != PROJECT and not re.fullmatch(r'pinsight-local-accept-[a-f0-9]{12}', project):
            raise LocalError('Unknown local project')
        self.project = project
        self.config = Path(compose or ROOT / 'compose.w9.yml')
        self.state = Path(state or ROOT / '.local-runtime' / 'w9')
        self.backups = Path(backups or ROOT / '.local-backups' / 'w9')
        self.api_port, self.frontend_port = api_port, frontend_port
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith(('COMPOSE_', 'PINSIGHT_LOCAL_'))}
        endpoint = local_endpoint(self.env)
        self.env.pop('DOCKER_HOST', None)
        self.env.pop('DOCKER_CONTEXT', None)
        self.docker = ['docker', '--host', endpoint]
        self.command = [*self.docker, 'compose', '--env-file', os.devnull,
                        '--project-directory', str(ROOT), '-p', project, '-f', str(self.config)]
        private_dir(self.state)
        private_dir(self.backups)
        self.journal = self.state / 'restore.json'

    @contextmanager
    def locked(self):
        fd = os.open(self.state / 'lifecycle.lock', os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
        try:
            os.fchmod(fd, 0o600)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise LocalError('Another local lifecycle operation is running; wait for it to finish') from exc
            epoch_path = self.state / 'session.json'
            if not epoch_path.exists():
                self.rotate_epoch()
            value = read_json(epoch_path)
            epoch = value.get('epoch') if isinstance(value, dict) else None
            if not isinstance(epoch, str) or not re.fullmatch('[a-f0-9]{32}', epoch):
                raise LocalError('Invalid local session state; preserve it and seek recovery')
            self.env['PINSIGHT_LOCAL_SESSION_EPOCH'] = epoch
            yield
        finally:
            os.close(fd)

    def rotate_epoch(self):
        epoch = secrets.token_hex(16)
        atomic_json(self.state / 'session.json', {'epoch': epoch})
        self.env['PINSIGHT_LOCAL_SESSION_EPOCH'] = epoch

    def run(self, *args, input=None, output=None, timeout=900):
        # Diagnostics remain local and are truncated on every command. No SQL rows/ledger printed.
        with (self.state / 'last-command.log').open('wb') as log:
            os.chmod(log.name, 0o600)
            result = subprocess.run([*self.command, *args], cwd=ROOT, env=self.env,
                                    input=input, stdout=output or subprocess.PIPE, stderr=log,
                                    timeout=timeout)
        if result.returncode:
            failure = self.state / ('failed-' + secrets.token_hex(6) + '.log')
            shutil.copyfile(self.state / 'last-command.log', failure)
            failure.chmod(0o600)
            raise LocalError(f'Docker operation failed ({args[0]}). See {failure}')
        return result.stdout or b''

    def tool(self, *args, input=None):
        raw = self.run('run', '--rm', '--no-deps', '-T', '--pull', 'never', 'maintenance',
                       'python', '-m', 'app.local_backup', *args, input=input)
        # Alembic logs to stderr. The helper's only stdout is its JSON result.
        return json.loads(raw)

    def sql(self, sql):
        return self.run('exec', '-T', 'postgres', 'psql', '-X', '-qAt', '-v', 'ON_ERROR_STOP=1',
                        '-U', 'p_insight', '-d', 'postgres', input=sql.encode(), timeout=60).decode().strip()

    def databases(self):
        return set(self.sql("SELECT datname FROM pg_database WHERE NOT datistemplate;").splitlines())

    def running(self):
        return set(self.run('ps', '--services', '--status', 'running').decode().splitlines())

    def stop_writers(self):
        self.run('stop', '--timeout', '30', 'gateway', 'frontend', 'api', 'worker')

    def start_services(self, services=SERVICES):
        if services:
            self.run('up', '-d', '--pull', 'never', '--no-build', '--wait', '--wait-timeout', '240',
                     *services)

    def pending_guard(self):
        if self.journal.exists():
            raise LocalError('An interrupted restore needs recovery. Run up before other operations')

    def preflight_ports(self):
        owned = set()
        for row in self.run('ps', '--format', 'json').decode().splitlines():
            if row.strip():
                for publisher in json.loads(row).get('Publishers') or []:
                    owned.add(publisher.get('PublishedPort'))
        for port in (self.api_port, self.frontend_port):
            if port in owned:
                continue
            with socket.socket() as sock:
                try:
                    # Recently closed app connections may be in TIME_WAIT after
                    # stop/restore. Reuse that address, but still reject a listener.
                    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                    sock.bind(('127.0.0.1', port))
                    sock.listen(1)
                except OSError as exc:
                    raise LocalError(f'Local port {port} is in use. Stop its owner before starting the app') from exc

    def check(self, *, accepting_restore=False):
        if not accepting_restore:
            self.pending_guard()
        if not set(('postgres', *SERVICES)) <= self.running():
            raise LocalError('The full local app is not running. Run up; stop preserves your data')
        self.tool('verify')
        self.run('exec', '-T', 'worker', 'python', '-m', 'app.local_runtime', 'check')
        self.run('exec', '-T', 'worker', 'python', '-c',
                 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8001/readiness", timeout=5)')
        for port, path in ((self.api_port, '/readiness'), (self.frontend_port, '/login')):
            try:
                with urlopen(f'http://127.0.0.1:{port}{path}', timeout=20) as response:
                    if response.status != 200:
                        raise LocalError('Local HTTP readiness failed')
            except (OSError, URLError) as exc:
                raise LocalError(f'Local readiness failed at port {port}; run up to recover') from exc

    def backup(self, *, resume=True):
        self.pending_guard()
        print('Creating a private local backup; app writes will pause briefly...', flush=True)
        prior = self.running() & set(SERVICES)
        if 'postgres' not in self.running():
            self.start_services(('postgres',))
        self.stop_writers()
        completed = False
        try:
            with tempfile.TemporaryDirectory(prefix='.backup-', dir=self.backups) as directory:
                folder = Path(directory)
                info = self.tool('info')
                atomic_json(folder / 'erasures.json', info['erasures'])
                with (folder / 'database.dump').open('xb') as dump:
                    self.run('exec', '-T', 'postgres', 'pg_dump', '-U', 'p_insight', '-d', 'p_insight',
                             '-Fc', '--no-owner', '--no-acl', '--no-publications', '--no-subscriptions',
                             output=dump)
                if not 0 < (folder / 'database.dump').stat().st_size <= MAX_DUMP:
                    raise LocalError('Database dump is empty or exceeds the 1 GiB local backup limit')
                members = {}
                for name in ('database.dump', 'erasures.json'):
                    digest = sha256()
                    with (folder / name).open('rb') as source:
                        while chunk := source.read(1024 * 1024):
                            digest.update(chunk)
                    members[name] = {'sha256': digest.hexdigest(), 'size': (folder / name).stat().st_size}
                manifest = {'format': 1, 'profile': 'synthetic-w9', 'heads': info['heads'],
                            'created_at': datetime.now(timezone.utc).isoformat(), 'members': members}
                atomic_json(folder / 'manifest.json', manifest)
                pending = folder / 'complete.zip'
                with zipfile.ZipFile(pending, 'x', compression=zipfile.ZIP_STORED) as archive:
                    for name in ('manifest.json', 'database.dump', 'erasures.json'):
                        archive.write(folder / name, name)
                pending.chmod(0o600)
                with pending.open('rb') as handle:
                    os.fsync(handle.fileno())
                name = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-') + secrets.token_hex(6) + '.zip'
                target = self.backups / name
                os.link(pending, target)  # atomic publication, never overwrites a backup
                sync_dir(self.backups)
                completed = True
                return target
        finally:
            if resume or not completed:
                self.start_services(tuple(s for s in SERVICES if s in prior))

    def drop(self, name):
        if not re.fullmatch(r'pinsight_(restore|previous)_[a-f0-9]{16}', name):
            raise LocalError('Refusing to remove an unowned database')
        self.sql(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE);')

    def swap(self, source, target):
        if not re.fullmatch(r'pinsight_(restore|previous)_[a-f0-9]{16}', source) or not re.fullmatch(
                r'pinsight_(restore|previous)_[a-f0-9]{16}', target):
            raise LocalError('Invalid local promotion target')
        self.sql("SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
                 "WHERE datname IN ('p_insight', '" + source + "') AND pid <> pg_backend_pid();"
                 f'BEGIN; ALTER DATABASE p_insight RENAME TO "{target}"; '
                 f'ALTER DATABASE "{source}" RENAME TO p_insight; COMMIT;')

    def recover(self):
        if not self.journal.exists():
            return
        print('Recovering the interrupted local restore before accepting app traffic...', flush=True)
        journal = read_json(self.journal)
        if not isinstance(journal, dict):
            raise LocalError('Restore recovery metadata is invalid; preserve the backups and seek recovery')
        stage, previous = journal.get('stage'), journal.get('previous')
        if (journal.get('project') != self.project or journal.get('phase') not in ('preparing', 'committed')
                or not isinstance(stage, str) or not re.fullmatch(r'pinsight_restore_[a-f0-9]{16}', stage)
                or not isinstance(previous, str) or not re.fullmatch(r'pinsight_previous_[a-f0-9]{16}', previous)):
            raise LocalError('Restore recovery metadata is invalid; keep the backups and seek recovery')
        self.stop_writers()
        names = self.databases()
        if journal['phase'] == 'preparing' and previous in names:
            if 'p_insight' not in names:
                raise LocalError('Active database is missing; preserve the recovery database and seek recovery')
            # Promotion is atomic. On any interruption before acceptance, revert to the original.
            failed = 'pinsight_restore_' + secrets.token_hex(8)
            self.swap(previous, failed)
            self.drop(failed)
        elif 'p_insight' not in names:
            raise LocalError('Local database is missing; restore recovery cannot safely continue')
        self.drop(stage)
        self.rotate_epoch()
        self.tool('verify')
        self.start_services()
        if journal['phase'] == 'committed':
            self.drop(previous)
        self.journal.unlink()
        sync_dir(self.state)

    def up(self, *, build=True):
        self.run('config', '--quiet')
        self.preflight_ports()
        if build:
            print('Building local images (the first build downloads public packages)...', flush=True)
            self.run('pull', '--policy', 'missing', 'postgres')
            self.run('build', 'api', 'frontend', timeout=1800)
        print('Starting the local database and checking migrations...', flush=True)
        self.start_services(('postgres',))
        if self.journal.exists():
            self.recover()
        self.stop_writers()
        info = self.tool('info')
        if info['heads'] and info['heads'] != info['expected_heads']:
            saved = self.backup()
            print(f'Pre-migration backup: {saved}')
        self.run('run', '--rm', '--no-deps', '-T', '--pull', 'never', 'migrate')
        self.run('run', '--rm', '--no-deps', '-T', '--pull', 'never', 'seed')
        self.tool('verify')
        print('Starting the API, worker and browser app; initial compilation can take a few minutes...', flush=True)
        self.start_services()
        self.check()

    def restore(self, path):
        self.pending_guard()
        with tempfile.TemporaryDirectory(prefix='restore-', dir=self.state) as directory:
            folder = Path(directory)
            _manifest, archived_ledger = validate_archive(Path(path), folder)
            print('Backup integrity passed. Preparing a safety copy and quarantine restore...', flush=True)
            # Archive validation precedes every service mutation.
            self.preflight_ports()
            prior = self.running() & set(SERVICES)
            safety = self.backup(resume=False)
            stage = 'pinsight_restore_' + secrets.token_hex(8)
            previous = 'pinsight_previous_' + secrets.token_hex(8)
            journal = {'project': self.project, 'phase': 'preparing', 'stage': stage,
                       'previous': previous, 'safety_backup': str(safety)}
            atomic_json(self.journal, journal)
            try:
                current = self.tool('info')['erasures']
                ledger = dict(archived_ledger)
                for digest, at in current.items():
                    if digest not in ledger or datetime.fromisoformat(at) > datetime.fromisoformat(ledger[digest]):
                        ledger[digest] = at
                self.sql(f'CREATE DATABASE "{stage}" OWNER p_insight;')
                with (folder / 'database.dump').open('rb') as dump:
                    # subprocess input=bytes would duplicate up to 1 GiB; stream stdin instead.
                    with (self.state / 'last-command.log').open('wb') as log:
                        result = subprocess.run([*self.command, 'exec', '-T', 'postgres', 'pg_restore',
                                                 '-U', 'p_insight', '-d', stage, '--single-transaction',
                                                 '--exit-on-error', '--no-owner', '--no-acl'],
                                                stdin=dump, stdout=log, stderr=log, env=self.env,
                                                cwd=ROOT, timeout=900)
                    if result.returncode:
                        raise LocalError('Database restore failed in quarantine; original data is preserved')
                self.tool('upgrade', '--database', stage)
                self.tool('reconcile', '--database', stage, input=json.dumps(ledger).encode())
                print('Quarantine checks passed. Promoting and checking the full local app...', flush=True)
                self.swap(stage, previous)
                self.rotate_epoch()
                self.start_services()
                # Journal intentionally remains until HTTP, worker and data checks pass.
                self.check(accepting_restore=True)
                journal['phase'] = 'committed'
                atomic_json(self.journal, journal)
                self.drop(previous)
                self.journal.unlink()
                sync_dir(self.state)
                if not prior:
                    self.stop_writers()
                return safety
            except BaseException:
                # Never mask the original error; a surviving journal makes next up recover.
                try:
                    self.recover()
                    if not prior:
                        self.stop_writers()
                except Exception:
                    pass
                raise

    def reset(self):
        self.pending_guard()
        volumes = subprocess.run([*self.docker, 'volume', 'ls', '--filter',
                                  f'label=com.docker.compose.project={self.project}', '--format', '{{.Name}}'],
                                 capture_output=True, check=True, text=True, env=self.env, timeout=30)
        if self.project + '_data' in volumes.stdout.splitlines():
            saved = self.backup()
            print(f'Pre-reset backup: {saved}')
        self.run('down', '--volumes', '--remove-orphans')
        self.rotate_epoch()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['up', 'check', 'status', 'stop', 'backup', 'backups', 'restore', 'reset'])
    parser.add_argument('backup_file', nargs='?')
    parser.add_argument('--no-build', action='store_true', help='Reuse already built local images')
    parser.add_argument('--confirm-delete-synthetic-data', action='store_true')
    parser.add_argument('--confirm-replace-local-data', action='store_true')
    args = parser.parse_args()
    if args.command == 'reset' and not args.confirm_delete_synthetic_data:
        parser.error('reset requires --confirm-delete-synthetic-data; stop preserves data')
    if args.command == 'restore' and (not args.backup_file or not args.confirm_replace_local_data):
        parser.error('restore requires a backup file and --confirm-replace-local-data')
    if args.command != 'restore' and args.backup_file:
        parser.error('Only restore accepts a backup file')
    try:
        app = LocalApp()
        with app.locked():
            if args.command == 'up':
                app.up(build=not args.no_build)
                print(f'Local app ready: http://127.0.0.1:{app.frontend_port}/login (synthetic data only)')
            elif args.command in ('check', 'status'):
                app.check()
                print('Frontend, API, worker, schema, ownership and original-source checks passed')
            elif args.command == 'stop':
                app.run('stop', '--timeout', '30')
                print('Local app stopped. Data and backups are preserved')
            elif args.command == 'backup':
                print(f'Backup saved: {app.backup()}')
            elif args.command == 'backups':
                for path in sorted(app.backups.glob('*.zip')):
                    print(path)
            elif args.command == 'restore':
                print(f'Restore passed. Recovery copy: {app.restore(args.backup_file)}')
            else:
                app.reset()
                print('Synthetic database removed; backups retained. Run up to reseed')
    except (LocalError, OSError, subprocess.SubprocessError, json.JSONDecodeError) as exc:
        # Docker invocation errors may contain command arguments but never SQL values.
        print(f'Local app: {exc}', file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print('Interrupted. Data is preserved; run up to recover any pending restore', file=sys.stderr)
        return 130
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
