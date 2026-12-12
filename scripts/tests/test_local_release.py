"""Safety boundaries of the local lifecycle, using no Docker or network."""
from datetime import datetime, timezone
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SPEC = importlib.util.spec_from_file_location('local_release', Path(__file__).parents[1] / 'local_release.py')
local = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = local
SPEC.loader.exec_module(local)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.folder = Path(self.temporary.name)
        self.archive = self.folder / 'backup.zip'
        self.out = self.folder / 'out'
        self.out.mkdir()

    def make(self, *, extra=None, digest=None, mode=None, profile='synthetic-w9', ledger=None):
        data = {'database.dump': b'PGDMP-synthetic', 'erasures.json': json.dumps(ledger or {}).encode()}
        manifest = {'format': 1, 'profile': profile, 'heads': ['head'], 'members': {
            name: {'size': len(value), 'sha256': digest or sha256(value).hexdigest()}
            for name, value in data.items()}}
        with zipfile.ZipFile(self.archive, 'w') as archive:
            archive.writestr('manifest.json', json.dumps(manifest))
            for name, value in data.items():
                info = zipfile.ZipInfo(name)
                if mode and name == 'database.dump':
                    info.external_attr = mode << 16
                archive.writestr(info, value)
            if extra:
                archive.writestr(extra, b'unsafe')

    def test_valid_archive_preserves_bytes_and_ledger(self):
        ledger = {'a' * 64: datetime.now(timezone.utc).isoformat()}
        self.make(ledger=ledger)
        _, actual = local.validate_archive(self.archive, self.out)
        self.assertEqual(actual, ledger)
        self.assertEqual((self.out / 'database.dump').read_bytes(), b'PGDMP-synthetic')

    def test_wrong_digest(self):
        self.make(digest='0' * 64)
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)

    def test_extra_path_rejected_without_extraction(self):
        self.make(extra='../escaped')
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertFalse((self.folder / 'escaped').exists())

    def test_symlink_member(self):
        self.make(mode=stat.S_IFLNK | 0o777)
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)

    def test_wrong_profile(self):
        self.make(profile='production')
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)

    def test_unzoned_ledger_timestamp(self):
        self.make(ledger={'a' * 64: '2026-12-12T10:00:00'})
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)

    def test_truncated_archive(self):
        self.make()
        self.archive.write_bytes(self.archive.read_bytes()[:30])
        with self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)

    def test_archive_limit(self):
        self.make()
        with patch.object(local, 'MAX_DUMP', 1), self.assertRaises(local.LocalError):
            local.validate_archive(self.archive, self.out)


class LifecycleTests(unittest.TestCase):
    def test_remote_engine_rejected_without_network(self):
        with patch.object(local.subprocess, 'run') as run:
            for host in ('tcp://127.0.0.1:2375', 'ssh://remote', 'tcp://remote:2376'):
                with self.assertRaises(local.LocalError):
                    local.local_endpoint({'DOCKER_HOST': host})
            run.assert_not_called()

    def test_local_socket_and_private_state(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {'DOCKER_HOST': 'unix:///tmp/local.sock'}):
            app = local.LocalApp(state=Path(folder) / 'state', backups=Path(folder) / 'backups')
            with app.locked():
                epoch = app.env['PINSIGHT_LOCAL_SESSION_EPOCH']
                self.assertEqual(len(epoch), 32)
                with self.assertRaises(local.LocalError), app.locked():
                    pass
            with app.locked():
                self.assertEqual(app.env['PINSIGHT_LOCAL_SESSION_EPOCH'], epoch)
                app.rotate_epoch()
                self.assertNotEqual(app.env['PINSIGHT_LOCAL_SESSION_EPOCH'], epoch)
            self.assertEqual(app.state.stat().st_mode & 0o777, 0o700)
            for path in app.state.iterdir():
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_unsafe_project_rejected(self):
        with self.assertRaises(local.LocalError):
            local.LocalApp(project='production')

    def test_unowned_database_cannot_be_removed(self):
        app = local.LocalApp.__new__(local.LocalApp)
        with patch.object(app, 'sql') as sql:
            for name in ('p_insight', 'postgres', 'remote; DROP DATABASE p_insight'):
                with self.assertRaises(local.LocalError):
                    app.drop(name)
            sql.assert_not_called()

    def test_confirmation_required_before_docker(self):
        for args in (['reset'], ['restore', 'file.zip']):
            with patch.object(sys, 'argv', ['local_release.py', *args]), patch.object(local, 'LocalApp') as app:
                with self.assertRaises(SystemExit) as result:
                    local.main()
                self.assertEqual(result.exception.code, 2)
                app.assert_not_called()

    def test_corrupt_backup_cannot_mutate_services(self):
        app = local.LocalApp.__new__(local.LocalApp)
        with tempfile.TemporaryDirectory() as folder:
            app.state = Path(folder)
            app.journal = app.state / 'journal'
            bad = app.state / 'bad.zip'
            bad.write_bytes(b'broken')
            with patch.object(app, 'backup') as backup, patch.object(app, 'preflight_ports') as ports:
                with self.assertRaises(local.LocalError):
                    app.restore(bad)
                backup.assert_not_called()
                ports.assert_not_called()

    def test_failed_dump_publishes_nothing_and_resumes_writers(self):
        app = local.LocalApp.__new__(local.LocalApp)
        with tempfile.TemporaryDirectory() as folder:
            app.backups = Path(folder)
            with patch.object(app, 'pending_guard'), patch.object(app, 'running', return_value={'postgres', *local.SERVICES}), \
                    patch.object(app, 'stop_writers'), patch.object(app, 'start_services') as start, \
                    patch.object(app, 'tool', return_value={'heads': ['head'], 'erasures': {}}), \
                    patch.object(app, 'run', side_effect=local.LocalError('dump failed')):
                with self.assertRaises(local.LocalError):
                    app.backup()
                start.assert_called_once_with(local.SERVICES)
                self.assertEqual(list(app.backups.iterdir()), [])

    def test_busy_port_is_not_evicted(self):
        app = local.LocalApp.__new__(local.LocalApp)
        app.api_port = app.frontend_port = 3009
        with patch.object(local.socket, 'socket') as socket:
            socket.return_value.__enter__.return_value.bind.side_effect = OSError('busy')
            with patch.object(app, 'run', return_value=b''), self.assertRaises(local.LocalError):
                app.preflight_ports()


if __name__ == '__main__':
    unittest.main()
