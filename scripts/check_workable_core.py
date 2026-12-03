"""Fail-closed acceptance runner; W1 proof is not a complete-product claim."""

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--stage", choices=["w1", "core"], default="core")
    args = parser.parse_args()
    now = datetime.now(timezone.utc)
    report = {"started": now.isoformat(), "stage": args.stage, "passed": False, "checks": []}
    commands = [
        ("backend-lint", [sys.executable, "-m", "ruff", "check", "app", "tests", "scripts", "../scripts"], ROOT / "backend"),
        ("backend-tests", [sys.executable, "-m", "pytest", "tests", "-q"], ROOT / "backend"),
        ("runtime", [sys.executable, "scripts/local_runtime.py", "check"], ROOT),
    ]
    try:
        report["commit"] = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
        report["dirty"] = bool(subprocess.check_output(["git", "status", "--porcelain"], cwd=ROOT, text=True))
        for name, command, cwd in commands:
            # Raw test output may include private paths or failure inputs. Persist status only.
            result = subprocess.run(command, cwd=cwd, capture_output=True, timeout=900)
            report["checks"].append({"name": name, "exit_code": result.returncode})
            print(f"{name}: {'PASS' if result.returncode == 0 else 'FAIL'}", flush=True)
            if result.returncode:
                break
        else:
            report["passed"] = args.stage == "w1"
            if args.stage == "core":
                report["blocked"] = "W2-W9 browser, ownership and durable-job acceptance not implemented"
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
