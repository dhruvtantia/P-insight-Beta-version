"""Fixed isolated W9 synthetic backend controls; frontend commands are documented.

Never selects an arbitrary Compose project, external database or real identity.
"""
import argparse
from pathlib import Path
import subprocess
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ['docker', 'compose', '-p', 'pinsight-w9-local', '-f', str(ROOT / 'compose.w9.yml')]


def run(*args):
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, timeout=900)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['up', 'check', 'stop', 'reset'])
    parser.add_argument('--confirm-delete-synthetic-data', action='store_true')
    args = parser.parse_args()
    if args.command == 'up':
        run('config', '--quiet')
        run('build')
        run('up', '-d', '--wait', 'postgres')
        run('run', '--rm', 'migrate')
        run('run', '--rm', 'seed')
        run('up', '-d', '--wait', 'api', 'worker')
    elif args.command == 'stop':
        run('stop')
    elif args.command == 'reset':
        if not args.confirm_delete_synthetic_data:
            parser.error('reset requires --confirm-delete-synthetic-data')
        run('down', '--volumes')
    else:
        for service in ('api', 'worker'):
            run('exec', '-T', service, 'python', '-m', 'app.local_runtime', 'check')
        with urlopen('http://127.0.0.1:58009/readiness', timeout=5) as response:
            assert response.status == 200
        run('exec', '-T', 'worker', 'python', '-c',
            'import urllib.request; assert urllib.request.urlopen("http://localhost:8001/readiness", timeout=5).status == 200')
        print('W9 synthetic backend ready; start the frontend with the documented local settings')


if __name__ == '__main__':
    main()
