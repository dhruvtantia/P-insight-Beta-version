"""Fail-closed acceptance runner; W1 proof is not a complete-product claim."""

import argparse
from datetime import datetime, timezone
import json
import os
import shutil
import re
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["w1", "w4", "w5", "w6", "w7", "audit", "w8", "w9", "core"], default="core")
    args = parser.parse_args()
    requested_stage = args.stage
    if args.stage == "core":
        args.stage = "w9"
    now = datetime.now(timezone.utc)
    report = {"started": now.isoformat(), "stage": requested_stage, "passed": False, "checks": []}
    commands = [
        ("backend-lint", [sys.executable, "-m", "ruff", "check", "app", "tests", "scripts", "../scripts"], ROOT / "backend"),
        ("backend-tests", [sys.executable, "-m", "pytest", "tests", "-q"], ROOT / "backend"),
        ("runtime" if args.stage not in {'w4', 'w5', 'w6', 'w7', 'audit', 'w8', 'w9'} else 'W0-W4 import acceptance',
         [sys.executable, "scripts/local_runtime.py", "check"] if args.stage not in {'w4', 'w5', 'w6', 'w7', 'audit', 'w8', 'w9'}
         else [sys.executable, "scripts/check_w4_import.py"], ROOT),
    ]
    if args.stage in {'w5','w6','w7','audit','w8','w9'}:
        commands.append(('W5 durable jobs acceptance', [sys.executable, 'scripts/check_w5_jobs.py'], ROOT))
    if args.stage in {'w6','w7','audit','w8','w9'}:
        commands.append(('W6 provider quality acceptance', [sys.executable,'scripts/check_w6_providers.py'], ROOT))
    if args.stage in {'w7','audit','w8','w9'}:
        commands.append(('W7 portfolio read acceptance', [sys.executable,'scripts/check_w7_read_model.py'], ROOT))
    if args.stage in {'audit','w8','w9'}:
        commands[2:2] = [('W1 runtime regression', [sys.executable, 'scripts/local_runtime.py', 'check'], ROOT),
                         ('W2 identity regression', [sys.executable, 'scripts/check_local_identity.py'], ROOT)]
        commands.append(('W0-W7 integration audit', [sys.executable, 'scripts/check_w0_w7_audit.py'], ROOT))
    if args.stage in {'w8', 'w9'}:
        commands.append(('W8 core browser acceptance', [sys.executable, 'scripts/check_w8_browser.py'], ROOT))
    if args.stage == 'w9':
        maintenance = os.environ.get('PINSIGHT_DEPENDENCY_PYTHON', sys.executable)
        pnpm_cli = os.environ.get('PINSIGHT_PNPM_CLI')
        pnpm = [shutil.which('node') or 'node', pnpm_cli] if pnpm_cli else [shutil.which('pnpm') or 'pnpm']
        scanner = os.environ.get('PINSIGHT_SECRET_SCANNER', shutil.which('gitleaks') or 'gitleaks')
        commands.extend([
            ('W9 account/restart/restore rehearsal', [sys.executable, 'scripts/check_w9_rehearsal.py'], ROOT),
            ('W9 account browser acceptance', [sys.executable, 'scripts/check_w9_browser.py'], ROOT),
            ('backend-package-integrity', [sys.executable, '-m', 'pip', 'check'], ROOT / 'backend'),
            ('backend-lock-exports', [maintenance, 'scripts/export_dependencies.py', '--check'], ROOT / 'backend'),
            ('backend-advisories', [maintenance, '-m', 'pip_audit', '--disable-pip', '--no-deps', '--strict',
                                    '-r', 'requirements-dev-lock.txt', '-r', 'requirements-tools-lock.txt',
                                    '-r', 'requirements-bootstrap.txt'], ROOT / 'backend'),
        ])
        for script in ('test:toolchain', 'test:dependencies', 'test:patches', 'test:remediation', 'test:licenses',
                       'test:lint', 'test:upload-asset-class', 'test:w8-state', 'lint', 'build', 'type-check',
                       'generate:api-types', 'audit:dependencies'):
            commands.append(('frontend-' + script, [*pnpm, 'run', script], ROOT / 'frontend'))
        commands.extend([
            ('tooling-contracts', [sys.executable, '-m', 'unittest', 'discover', '-s', 'scripts/tests', '-v'], ROOT),
            ('committed-history-secrets', [sys.executable, 'scripts/security_checks.py', 'scan', '--scanner', scanner], ROOT),
        ])
    try:
        report["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True))
        if args.stage == 'w9':
            from check_w4_import import checkout_identity
            report['source'] = checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'), require_clean=True)
        for name, command, cwd in commands:
            # Publish status only. Bounded failure diagnostics stay private and ignored.
            result = subprocess.run(command, cwd=cwd, capture_output=True, timeout=900)
            check = {"name": name, "exit_code": result.returncode}
            if name == 'backend-tests':
                output = result.stdout.decode(errors='replace') if isinstance(result.stdout, bytes) else result.stdout
                check['counts'] = {label: int(count) for count, label in re.findall(
                    r'(\d+) (passed|failed|skipped|warnings?)\b', output or '',
                )}
            report["checks"].append(check)
            print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'}", flush=True)
            if result.returncode:
                diagnostic_folder = ROOT / '.local-reports'
                diagnostic_folder.mkdir(exist_ok=True)
                diagnostic = diagnostic_folder / (now.strftime('%Y%m%dT%H%M%S%fZ') + '-core-private.log')
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0)
                with os.fdopen(os.open(diagnostic, flags, 0o600), 'wb') as private:
                    private.write((name + '\n').encode())
                    for output in (result.stdout, result.stderr):
                        data = output.encode() if isinstance(output, str) else output or b''
                        private.write(data[-500_000:])
                break
        else:
            report["passed"] = args.stage in {"w1", "w4", "w5", "w6", "w7", "audit", "w8", "w9"}
            if args.stage == 'w9':
                # Exit codes alone cannot certify stale/mismatched child reports.
                source = checkout_identity(expected_commit=os.environ.get('PINSIGHT_EXPECTED_COMMIT'), require_clean=True)
                if source['commit'] != report['commit'] or source['tested_tree'] != report['source']['tested_tree']:
                    raise ValueError('Source changed during acceptance')
                for name in ('w4', 'w5', 'w6', 'w7', 'w0-w7-audit', 'w8', 'w9', 'w9-browser'):
                    child = json.loads((ROOT / '.local-reports' / (name + '.json')).read_text())
                    if (not child.get('passed') or child.get('tested_tree') != source['tested_tree']
                            or child.get('tracked_source_dirty') or child.get('tracked_source_dirty_after')
                            or not child.get('disposable_database_removed')):
                        raise ValueError('Missing or mismatched acceptance evidence')
                report['source'] = source
                report['acceptance'] = 'local-rehearsal-candidate; reviewed PR and owner acceptance required'

    except KeyboardInterrupt:
        report['passed'] = False
        report['blocked'] = 'Acceptance was interrupted'
        raise
    except (OSError, ValueError, ImportError, RuntimeError, subprocess.SubprocessError):
        report["passed"] = False
        report["blocked"] = "Required tool failed or timed out; run the documented check separately"
    finally:
        report["ended"] = datetime.now(timezone.utc).isoformat()
        folder = ROOT / ".local-reports"
        folder.mkdir(exist_ok=True)
        path = folder / (now.strftime("%Y%m%dT%H%M%S%fZ") + "-" + args.stage + ".json")
        path.write_text(json.dumps(report, indent=2) + "\n")
        (folder / "gate-latest.json").write_text(json.dumps(report, indent=2) + "\n")
        print(path)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
