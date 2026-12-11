"""Disposable PostgreSQL/API/worker acceptance for normalized W6 observations."""
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from uuid import uuid4

from check_w4_import import run, free_port, checkout_identity, ROOT, BACKEND


def main():
    report = {
        "stage": "W6-provider-quality",
        "synthetic_only": True,
        "passed": False,
        "started": datetime.now(timezone.utc).isoformat(),
        "checks": [],
    }
    name = "pinsight-w6-accept-" + uuid4().hex[:10]
    created = False
    processes = []
    temporary = tempfile.TemporaryDirectory(prefix="pinsight-w6-accept-")
    env = {
        **os.environ,
        "APP_ENV": "test",
        "AUTH_ENABLED": "true",
        "LOCAL_IDENTITY_ENABLED": "true",
        "PINSIGHT_SYNTHETIC_ONLY": "true",
        "PINSIGHT_DATA_REGION": "local-synthetic",
        "SUPABASE_URL": "http://identity.invalid",
        "SUPABASE_JWT_SECRET": "",
        "LOCAL_DB_BOOTSTRAP": "false",
        "EXTERNAL_PROVIDER_INTEGRATION_ENABLED": "false",
        "LIVE_API_ENABLED": "true",
        "LOG_LEVEL": "WARNING",
        "UPLOAD_ISOLATE_PARSER": "true",
        "UPLOAD_SCHEDULE_ENRICHMENT": "true",
        "FEATURE_UPLOAD": "true",
        "FEATURE_PORTFOLIO_CORE": "true",
        "FEATURE_HISTORY": "true",
        "JOB_PROVIDER_MODE": "synthetic",
        "JOB_POLL_SECONDS": ".05",
        "JOB_BACKOFF_SECONDS": ".1",
        "JOB_MAX_BACKOFF_SECONDS": ".2",
        "JOB_STAGE_TIMEOUT_SECONDS": "6",
        "JOB_LEASE_SECONDS": "3",
        "JOB_HEARTBEAT_SECONDS": ".3",
        "FRONTEND_URL": "http://localhost:3000",
        "ALLOWED_ORIGINS": "",
        "PYTHONPATH": str(BACKEND),
    }

    def checked(label):
        report["checks"].append({"name": label, "passed": True})
        print(label + ": PASS", flush=True)

    def until(check, timeout=45):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            result = check()
            if result:
                return result
            time.sleep(0.05)
        raise RuntimeError("Synthetic acceptance condition timed out")

    def start(module, *args, extra=None):
        log = open(Path(temporary.name) / (uuid4().hex + ".log"), "wb")
        process = subprocess.Popen(
            [sys.executable, "-m", module, *args],
            cwd=BACKEND,
            env={**env, **(extra or {})},
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        processes.append((process, log))
        return process

    def stop(process):
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)

    try:
        report.update(
            checkout_identity(
                expected_commit=os.environ.get("PINSIGHT_EXPECTED_COMMIT"),
                require_clean=os.environ.get("CI") == "true",
            )
        )
        run(
            [
                "docker",
                "run",
                "--rm",
                "-d",
                "--name",
                name,
                "-e",
                "POSTGRES_PASSWORD=synthetic-only",
                "-e",
                "POSTGRES_DB=pinsight_w6_upgrade",
                "-p",
                "127.0.0.1::5432",
                "postgres:16",
            ]
        )
        created = True
        until(
            lambda: run(
                ["docker", "exec", name, "pg_isready", "-U", "postgres"], check=False
            ).returncode
            == 0
        )
        port = run(["docker", "port", name, "5432"]).stdout.strip().rsplit(":", 1)[1]
        env[
            "DATABASE_URL"
        ] = f"postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_w6_upgrade"
        run([sys.executable, "-m", "alembic", "upgrade", "d93f2a401b65"], env=env)
        run(
            [
                sys.executable,
                "-c",
                """
from app.db.database import SessionLocal
from app.local_runtime import seed
from app.models.portfolio import Holding
with SessionLocal.begin() as db:
 seed(db)
 h=db.query(Holding).order_by(Holding.id).first(); h.current_price=123; h.currency=None; h.price_status='live'; h.price_source='yfinance'
""",
            ],
            env=env,
        )
        run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
        run(
            [
                sys.executable,
                "-c",
                """
from app.db.database import SessionLocal
from app.models.portfolio import Holding
from app.models.market_observation import MarketObservation
with SessionLocal() as db:
 h=db.query(Holding).order_by(Holding.id).first(); assert h.current_price==123 and h.currency is None
 assert db.query(MarketObservation).count()==0
""",
            ],
            env=env,
        )
        checked(
            "W5 migration preserves legacy values without inventing verified provenance"
        )
        run(["docker", "exec", name, "createdb", "-U", "postgres", "pinsight_w6_fresh"])
        env["DATABASE_URL"] = env["DATABASE_URL"].replace(
            "/pinsight_w6_upgrade", "/pinsight_w6_fresh"
        )
        run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
        checked("empty PostgreSQL database migrates to W6")
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import httpx
        from sqlalchemy import select, func
        from app.db.database import SessionLocal
        from app.local_runtime import seed
        from app.models.jobs import DurableJob, JobStage, OutboxEvent
        from app.models.portfolio import Portfolio, Holding
        from app.models.market_observation import MarketObservation
        from app.models.user import User
        from app.services.durable_jobs import JobQueue, Lease
        from app.services.portfolio_manager import PortfolioManagerService
        from app.schemas.portfolio import HoldingBase
        from unittest.mock import patch

        with SessionLocal.begin() as db:
            seed(db)
        with SessionLocal() as db:
            owner = db.scalar(
                select(User.id).where(User.supabase_user_id.endswith("000000000001"))
            )
        headers = {"Authorization": "Bearer local-fixture-1"}
        other = {"Authorization": "Bearer local-fixture-2"}

        def api():
            port = free_port()
            process = start(
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            )
            base = f"http://127.0.0.1:{port}"

            def ready():
                if process.poll() is not None:
                    raise RuntimeError("Synthetic API exited")
                try:
                    return httpx.get(base + "/readiness", timeout=1).status_code == 200
                except httpx.HTTPError:
                    return False

            until(ready)
            return base + "/api/v1", process

        base, api_process = api()

        def get(path, who=headers):
            response = httpx.get(base + path, headers=who, timeout=10)
            assert response.status_code == 200
            return response.json()

        def import_file(content, portfolio=None, key=None):
            mapping = json.dumps(
                {
                    "ticker": "ticker",
                    "quantity": "quantity",
                    "average_cost": "average_cost",
                    "current_price": "current_price",
                }
            )
            fields = {
                "column_mapping": mapping,
                "source_digest": sha256(content).hexdigest(),
                "import_command_id": key or uuid4().hex,
            }
            path = (
                "/upload/v2/confirm"
                if portfolio is None
                else f"/portfolios/{portfolio}/refresh"
            )
            response = httpx.post(
                base + path,
                headers=headers,
                files={"file": ("w6.csv", content, "text/csv")},
                data=fields,
                timeout=30,
            )
            assert response.status_code == 200
            portfolio = response.json()["portfolio_id"]
            with SessionLocal() as db:
                p = db.get(Portfolio, portfolio)
                job = db.scalar(
                    select(DurableJob)
                    .where(DurableJob.revision_id == p.active_revision_id)
                    .order_by(DurableJob.id.desc())
                )
                return portfolio, job.id, p.active_revision_id, response.json()

        def state(job):
            with SessionLocal() as db:
                return db.get(DurableJob, job).state

        def complete(job, mode="synthetic", expected="succeeded", args=(), extra=None):
            worker = start(
                "app.jobs_worker",
                *args,
                extra={"JOB_PROVIDER_MODE": mode, **(extra or {})},
            )
            until(
                lambda: state(job)
                in ("succeeded", "partial", "failed", "cancelled", "superseded")
            )
            stop(worker)
            assert state(job) == expected

        def full():
            return get("/portfolio/full?mode=uploaded")

        content = (
            b"ticker,quantity,average_cost,current_price\nTCS,2,100,120\nINFY,1,100,\n"
        )
        key = uuid4().hex
        p, j, r, response = import_file(content, key=key)
        before = get(f"/portfolios/{p}/observations?kind=price")
        assert (
            before["total"] == 2
            and before["observations"][0]["timestamp_kind"] == "recorded"
        )
        complete(j, "offline", "partial")
        bundle = full()
        summary = bundle["summary"]
        assert (
            summary["total_value"] == 240
            and summary["priced_holdings"] == 1
            and summary["coverage_pct"] == 50
        )
        assert summary["total_pnl"] is None and not summary["valuation_complete"]
        assert (
            bundle["holdings"][1]["market_value"] is None
            and bundle["risk_snapshot"] is None
        )
        checked(
            "offline completion preserves reported prices and exposes partial valuation coverage without cost fallback"
        )
        before = get(f"/portfolios/{p}/observations")
        _, same, _, replayed = import_file(content, key=key)
        assert (
            same == j
            and replayed == response
            and get(f"/portfolios/{p}/observations") == before
        )
        stop(api_process)
        base, api_process = api()
        assert get(f"/portfolios/{p}/observations") == before
        checked("observation provenance and repeat-safe import survive API restart")
        assert (
            httpx.get(base + f"/portfolios/{p}/observations", headers=other).status_code
            == 404
        )
        assert httpx.get(base + f"/portfolios/{p}/observations").status_code == 401
        checked("observation API rejects unauthenticated and other-owner reads")
        assert (
            httpx.get(base + "/portfolio/full?mode=live", headers=headers).status_code
            == 503
        )
        checked("LIVE_API_ENABLED cannot enable an unapproved customer feed")
        rows = b"ticker,quantity,average_cost,current_price\nTCS,1,100,\nFIXTUREMISS,1,100,\nFIXTUREFAIL,1,100,\nFIXTURESTALE,1,100,\nFIXTUREUNSUP,1,100,\nFIXTUREUSD,1,100,\n"
        p, j, r, _ = import_file(rows)
        complete(j, expected="partial")
        bundle = full()
        prices = {h["ticker"]: h["price_observation"] for h in bundle["holdings"]}
        assert (
            bundle["summary"]["total_value"] == 111
            and bundle["summary"]["coverage_pct"] == 16.67
        )
        assert (
            bundle["summary"]["missing_holdings"] == 5
            and bundle["summary"]["total_pnl"] is None
        )
        assert (
            prices["FIXTUREMISS"]["quality"] == "missing"
            and prices["FIXTUREFAIL"]["quality"] == "provider_failed"
        )
        assert (
            prices["FIXTURESTALE"]["quality"] == "stale"
            and prices["FIXTUREUNSUP"]["quality"] == "unsupported"
        )
        assert (
            prices["FIXTUREUSD"]["quality"] == "provider_failed"
            and prices["FIXTUREUSD"]["value"] is None
        )
        assert all(
            o["currency"] == "INR" and o["as_of"] and o["source"] == "local_fixture"
            for o in prices.values()
            if o["value"] is not None
        )
        checked(
            "deterministic failures distinguish missing stale failed unsupported and rejected foreign-currency quotes"
        )
        observations = get(f"/portfolios/{p}/observations")["observations"]
        assert {o["kind"] for o in observations} == {
            "price",
            "instrument",
            "profile",
            "fundamentals",
            "peers",
            "history",
        }
        assert all(
            not (set(o) & {"api_key", "raw", "vendor_payload"}) for o in observations
        )
        checked(
            "all six capabilities persist closed normalized units and safe provenance"
        )
        with SessionLocal.begin() as db:
            db.scalar(
                select(OutboxEvent).where(OutboxEvent.job_id == j)
            ).dispatched_at = None
        before = get(f"/portfolios/{p}/observations")
        worker = start("app.jobs_worker")

        def dispatched():
            with SessionLocal() as db:
                return (
                    db.scalar(
                        select(OutboxEvent).where(OutboxEvent.job_id == j)
                    ).dispatched_at
                    is not None
                )

        until(dispatched)
        stop(worker)
        assert get(f"/portfolios/{p}/observations") == before
        checked("duplicate queue delivery does not duplicate normalized observations")
        symbol_tickers = {'SYNTH&CO', 'SYNTH&CO.BO', 'SYNTH_CO', 'SYNTH-CO'}
        p, j, r, _ = import_file(
            b'ticker,quantity,average_cost,current_price\nSYNTH&CO,2,100,120\nSYNTH&CO.BO,1,100,\nSYNTH_CO,1,100,\nSYNTH-CO,1,100,\n'
        )
        complete(j)
        bundle = full()
        assert {h['ticker'] for h in bundle['holdings']} == symbol_tickers
        assert bundle['summary']['priced_holdings'] == 4
        assert {o['ticker'] for o in get(f'/portfolios/{p}/observations')['observations']} == symbol_tickers
        checked('supported ampersand underscore hyphen and BSE symbols survive acceptance all worker stages and core reads')
        p, j, r, _ = import_file(rows)
        complete(j, expected="partial", extra={"PROVIDER_MAX_INSTRUMENTS": "1"})
        assert full()["summary"]["priced_holdings"] == 1
        assert (
            len(
                [
                    o
                    for o in get(f"/portfolios/{p}/observations")["observations"]
                    if o["kind"] == "instrument"
                ]
            )
            == 1
        )
        checked(
            "provider instrument budget bounds output while keeping accepted holdings"
        )
        p, j, r, _ = import_file(
            b"ticker,quantity,average_cost,current_price\nTCS,1,100,\n"
        )
        complete(j, expected="failed", args=("--test-failure-stage", "prices"))
        assert full()["summary"]["total_value"] is None
        assert (
            full()["holdings"][0]["price_observation"]["quality"] == "provider_failed"
        )
        checked(
            "exhausted provider timeouts persist a failed price observation without a zero quote"
        )
        p, j, r, _ = import_file(content)
        marker = Path(temporary.name) / "prices.marker"
        worker = start(
            "app.jobs_worker",
            "--test-pause-stage",
            "prices",
            "--test-marker",
            str(marker),
        )
        until(marker.exists)
        with SessionLocal() as db:
            job = db.get(DurableJob, j)
            stage = db.scalar(
                select(JobStage).where(JobStage.job_id == j, JobStage.name == "prices")
            )
            lease = Lease(j, owner, p, r, stage.id, "prices", job.lease_token)
        p, newjob, newrev, _ = import_file(
            b"ticker,quantity,average_cost,current_price\nNEW,1,100,130\n", portfolio=p
        )
        stop(worker)
        assert state(j) == "superseded"
        from app.jobs_executor import execute_stage

        with SessionLocal.begin() as db:
            assert not JobQueue(db).publish(
                lease,
                execute_stage(
                    "prices", [{"ticker": "TCS", "quantity": 2}], "synthetic"
                ),
            )
        assert all(
            o["ticker"] == "NEW"
            for o in get(f"/portfolios/{p}/observations")["observations"]
        )
        checked(
            "new revision fences old provider results and hides previous revision observations"
        )
        complete(newjob)
        with SessionLocal() as db:
            before_count = db.scalar(
                select(func.count()).select_from(MarketObservation)
            )
        original = __import__(
            "app.market_data.storage", fromlist=["record_accepted_prices"]
        ).record_accepted_prices

        def crash(db, *args):
            original(db, *args)
            db.flush()
            raise RuntimeError("synthetic rollback")

        try:
            with patch("app.market_data.storage.record_accepted_prices", crash):
                with SessionLocal() as db:
                    PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                        [
                            HoldingBase(
                                ticker="BAD", name="BAD", quantity=1, average_cost=100
                            )
                        ],
                        "bad.csv",
                        source_content=b"bad",
                    )
        except RuntimeError:
            pass
        else:
            raise AssertionError("Acceptance did not roll back")
        with SessionLocal() as db:
            assert (
                db.scalar(select(func.count()).select_from(MarketObservation))
                == before_count
            )
        checked(
            "normalized uploaded observations roll back with failed revision acceptance"
        )
        assert (
            httpx.delete(base + f"/portfolios/{p}", headers=headers).status_code == 200
        )
        with SessionLocal() as db:
            assert not list(
                db.scalars(
                    select(MarketObservation).where(MarketObservation.portfolio_id == p)
                )
            )
        checked("portfolio deletion removes owned normalized observations")
        with SessionLocal.begin() as db:
            legacy = Portfolio(
                user_id=owner, name="Legacy unknown", source="uploaded", is_active=False
            )
            db.add(legacy)
            db.flush()
            db.add(
                Holding(
                    portfolio_id=legacy.id,
                    ticker="LEGACY",
                    name="Legacy",
                    quantity=1,
                    average_cost=100,
                    current_price=123,
                    currency="USD",
                    price_status="live",
                    price_source="yfinance",
                )
            )
            legacy_id = legacy.id
        with SessionLocal() as db:
            PortfolioManagerService(db, user_id=owner).activate(legacy_id)
        bundle = full()
        assert (
            bundle["summary"]["total_value"] is None
            and bundle["summary"]["total_cost"] is None
        )
        assert (
            bundle["holdings"][0]["current_price"] is None
            and bundle["holdings"][0]["currency"] == "USD"
        )
        assert bundle["holdings"][0]["price_observation"]["quality"] == "unsupported"
        checked(
            "legacy unknown provenance and unsupported currencies never silently become INR values"
        )
        final = checkout_identity(
            expected_commit=os.environ.get("PINSIGHT_EXPECTED_COMMIT"),
            require_clean=os.environ.get("CI") == "true",
        )
        assert final["tested_tree"] == report["tested_tree"]
        report["tracked_source_dirty_after"] = final["tracked_source_dirty"]
        report["passed"] = True
    except Exception as error:
        report["failure_type"] = type(error).__name__
        if os.environ.get("CI") != "true":
            import traceback

            traceback.print_exc()
    finally:
        for process, log in processes:
            stop(process)
            log.close()
        if created:
            cleanup = run(["docker", "rm", "-f", name], check=False)
            report["disposable_database_removed"] = cleanup.returncode == 0
            report["passed"] = report["passed"] and cleanup.returncode == 0
        report["owned_processes_stopped"] = all(
            p.poll() is not None for p, _ in processes
        )
        report["passed"] = report["passed"] and report["owned_processes_stopped"]
        temporary.cleanup()
        report["ended"] = datetime.now(timezone.utc).isoformat()
        folder = ROOT / ".local-reports"
        folder.mkdir(exist_ok=True)
        (folder / "w6.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            "W6 provider quality: " + ("PASS" if report["passed"] else "FAIL"),
            flush=True,
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
