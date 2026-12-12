"""Fail-closed acceptance runner; W1 proof is not a complete-product claim."""

import argparse
from datetime import datetime, timezone
import json
import re
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["w1", "w4", "w5", "w6", "w7", "audit", "w8", "core"], default="core")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    report = {"started": now.isoformat(), "stage": args.stage, "passed": False, "checks": []}
    commands = [
        ("backend-lint", [sys.executable, "-m", "ruff", "check", "app", "tests", "scripts", "../scripts"], ROOT / "backend"),
        ("backend-tests", [sys.executable, "-m", "pytest", "tests", "-q"], ROOT / "backend"),
        ("runtime" if args.stage not in {'w4', 'w5', 'w6', 'w7', 'audit', 'w8'} else 'W0-W4 import acceptance',
         [sys.executable, "scripts/local_runtime.py", "check"] if args.stage not in {'w4', 'w5', 'w6', 'w7', 'audit', 'w8'}
         else [sys.executable, "scripts/check_w4_import.py"], ROOT),
    ]
    if args.stage in {'w5','w6','w7','audit','w8'}:
        commands.append(('W5 durable jobs acceptance', [sys.executable, 'scripts/check_w5_jobs.py'], ROOT))
    if args.stage in {'w6','w7','audit','w8'}:
        commands.append(('W6 provider quality acceptance', [sys.executable,'scripts/check_w6_providers.py'], ROOT))
    if args.stage in {'w7','audit','w8'}:
        commands.append(('W7 portfolio read acceptance', [sys.executable,'scripts/check_w7_read_model.py'], ROOT))
    if args.stage in {'audit','w8'}:
        commands[2:2] = [('W1 runtime regression', [sys.executable, 'scripts/local_runtime.py', 'check'], ROOT),
                         ('W2 identity regression', [sys.executable, 'scripts/check_local_identity.py'], ROOT)]
        commands.append(('W0-W7 integration audit', [sys.executable, 'scripts/check_w0_w7_audit.py'], ROOT))
    if args.stage == 'w8':
        commands.append(('W8 core browser acceptance', [sys.executable, 'scripts/check_w8_browser.py'], ROOT))
    try:
        report["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True))
        for name, command, cwd in commands:
            # Raw test output may include private paths or failure inputs. Persist status only.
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
                break
        else:
            report["passed"] = args.stage in {"w1", "w4", "w5", "w6", "w7", "audit", "w8"}
            if args.stage == "core":
                report["blocked"] = "W9 release acceptance remains open"
    except (OSError, subprocess.SubprocessError):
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
