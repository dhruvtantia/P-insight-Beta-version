"""Fixed-name, synthetic-only Docker controls. Never accepts an arbitrary project."""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
COMPOSE = ["docker", "compose", "-p", "pinsight-w1-local", "-f", str(ROOT / "compose.w1.yml")]


def run(*args):
    subprocess.run([*COMPOSE, *args], cwd=ROOT, check=True, timeout=900)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["up", "check", "stop", "reset"])
    parser.add_argument("--confirm-delete-synthetic-data", action="store_true")
    args = parser.parse_args()
    if args.command == "reset":
        if not args.confirm_delete_synthetic_data:
            parser.error("reset requires --confirm-delete-synthetic-data")
        run("down", "--volumes")
    elif args.command == "stop":
        run("stop")
    elif args.command == "up":
        run("config", "--quiet")
        run("build")
        run("up", "-d", "--wait", "postgres")
        run("run", "--build", "--rm", "migrate")
        run("run", "--build", "--rm", "seed")
        run("up", "-d", "--wait", "api", "worker")
    else:
        started = datetime.now(timezone.utc).isoformat()
        passed = False
        try:
            run("exec", "-T", "api", "python", "-m", "app.local_runtime", "check")
            run("exec", "-T", "worker", "python", "-m", "app.local_runtime", "check")
            run("run", "--build", "--rm", "seed")
            run("run", "--build", "--rm", "seed")
            run("exec", "-T", "api", "python", "-c",
                "from app.db.database import SessionLocal; "
                "from app.models.user import User; from app.models.portfolio import Portfolio, Holding; "
                "s=SessionLocal(); assert s.query(User).count()==2; "
                "assert s.query(Portfolio).count()==2; assert s.query(Holding).count()==2; "
                "assert all(h.currency=='INR' and h.current_price is None for h in s.query(Holding)); "
                "s.close(); print('Seed idempotence passed')")
            run("restart", "postgres")
            run("up", "-d", "--wait", "postgres")
            run("exec", "-T", "api", "python", "-m", "app.local_runtime", "check")
            run("restart", "worker")
            run("up", "-d", "--wait", "api", "worker")
            with urlopen("http://127.0.0.1:58000/readiness", timeout=5) as response:
                assert response.status == 200
            run("exec", "-T", "api", "python", "-c",
                "import urllib.request; "
                "assert urllib.request.urlopen('http://localhost:8000/readiness').status==200")
            run("exec", "-T", "worker", "python", "-c",
                "import urllib.request,json; "
                "v=json.load(urllib.request.urlopen('http://localhost:8001/readiness')); "
                "assert v['runtime_ready'] and v['enrichment_enabled'] is True and v['mode']=='durable-worker' and v['provider_mode']=='offline'")
            run("exec", "-T", "api", "python", "-c",
                "import http.client; c=http.client.HTTPConnection('localhost',8000,timeout=5); "
                "c.request('GET','/api/v1/portfolios/'); assert c.getresponse().status==401")
            try:
                run("stop", "postgres")
                for service, port in (("api", 8000), ("worker", 8001)):
                    run("exec", "-T", service, "python", "-c",
                        f"import http.client; c=http.client.HTTPConnection('localhost',{port},timeout=10); "
                        "c.request('GET','/readiness'); assert c.getresponse().status==503")
            finally:
                run("up", "-d", "--wait", "postgres")
            run("up", "-d", "--wait", "api", "worker")
            passed = True
        finally:
            report = {"scope": "W1-runtime-only", "started": started,
                      "ended": datetime.now(timezone.utc).isoformat(), "passed": passed,
                      "enrichment_enabled": True, "provider_mode": "offline"}
            path = ROOT / ".local-reports"
            path.mkdir(exist_ok=True)
            (path / "w1.json").write_text(json.dumps(report, indent=2) + "\n")
            print(json.dumps(report))


if __name__ == "__main__":
    main()
