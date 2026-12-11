"""Disposable PostgreSQL/API proof of W7 exact reads and synthetic trust scope."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

from check_w4_import import ROOT, BACKEND, run, free_port, checkout_identity


def main():
    report = dict(
        stage="W7-portfolio-read-model",
        synthetic_only=True,
        passed=False,
        started=datetime.now(timezone.utc).isoformat(),
        checks=[],
    )
    name = "pinsight-w7-accept-" + uuid4().hex[:10]
    created, processes = False, []
    temporary = tempfile.TemporaryDirectory(prefix="pinsight-w7-accept-")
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
        "LIVE_API_ENABLED": "false",
        "UPLOAD_SCHEDULE_ENRICHMENT": "false",
        "UPLOAD_ISOLATE_PARSER": "true",
        "FEATURE_UPLOAD": "true",
        "FEATURE_PORTFOLIO_CORE": "true",
        "FEATURE_HISTORY": "false",
        "FEATURE_QUANT": "false",
        "FEATURE_FUNDAMENTALS": "false",
        "JOB_PROVIDER_MODE": "synthetic",
        "JOB_LEASE_SECONDS": "30",
        "UPLOAD_DB_LOCK_TIMEOUT_SECONDS": "1",
        "UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS": "10",
        "JOB_STAGE_TIMEOUT_SECONDS": "20",
        "JOB_HEARTBEAT_SECONDS": "3",
        "FRONTEND_URL": "http://localhost:3000",
        "ALLOWED_ORIGINS": "",
        "PYTHONPATH": str(BACKEND),
    }

    def checked(label):
        report["checks"].append(dict(name=label, passed=True))
        print(label + ": PASS", flush=True)

    def until(check, timeout=30):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.05)
        raise RuntimeError("Synthetic acceptance condition timed out")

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
                "POSTGRES_DB=pinsight_w7",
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
        ] = f"postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_w7"
        run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import httpx
        from openpyxl import Workbook
        from sqlalchemy import select, text, func
        from unittest.mock import patch
        from app.core.config import settings
        from app.db.database import SessionLocal
        from app.local_runtime import seed
        from app.models.portfolio import Portfolio, Holding
        from app.models.revision import HoldingRevision
        from app.models.user import User
        from app.models.market_observation import MarketObservation
        from app.schemas.portfolio import HoldingBase
        from app.services.portfolio_service import PortfolioReadService
        from app.services.portfolio_manager import PortfolioManagerService
        from app.services.durable_jobs import JobQueue
        from app.jobs_executor import execute_stage
        import app.services.portfolio_read_model as read_model

        with SessionLocal.begin() as db:
            seed(db)
        with SessionLocal() as db:
            owner = db.scalar(
                select(User.id).where(User.supabase_user_id.endswith("000000000001"))
            )
            other_owner = db.scalar(
                select(User.id).where(User.supabase_user_id.endswith("000000000002"))
            )
        headers = {"Authorization": "Bearer local-fixture-1"}
        other = {"Authorization": "Bearer local-fixture-2"}
        bases = []
        for app_env in ('test', 'test', 'development'):
            port = free_port()
            log = open(Path(temporary.name) / (uuid4().hex + ".log"), "wb")
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app.main:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "warning",
                ],
                cwd=BACKEND,
                env={**env, 'APP_ENV': app_env,
                     'JOB_PROVIDER_MODE': 'synthetic' if app_env == 'test' else 'offline'},
                stdout=log,
                stderr=subprocess.STDOUT,
            )
            processes.append((process, log))
            base = f"http://127.0.0.1:{port}/api/v1"

            def ready():
                if process.poll() is not None:
                    raise RuntimeError("Synthetic API exited")
                try:
                    return (
                        httpx.get(
                            base.replace("/api/v1", "/readiness"), timeout=1
                        ).status_code
                        == 200
                    )
                except httpx.HTTPError:
                    return False

            until(ready)
            bases.append(base)
        checked(
            "W6 schema and isolated API processes start with deferred features disabled"
        )

        def get(path="/portfolio/full", *, who=headers, api=0, status=200):
            response = httpx.get(bases[api] + path, headers=who, timeout=10)
            assert response.status_code == status
            return response.json()

        def full(portfolio=None, revision=None, **options):
            query = f"?portfolio_id={portfolio}" if portfolio else "?mode=uploaded"
            if revision:
                query += f"&revision_id={revision}"
            return get("/portfolio/full" + query, **options)

        def reconcile(bundle):
            summary = bundle["summary"]
            exact = summary["total_value_exact"]
            expected = sum(
                (
                    Decimal(h["market_value_exact"])
                    for h in bundle["holdings"]
                    if h["market_value_exact"] is not None
                ),
                Decimal(0),
            )
            assert (exact is None and not summary["priced_holdings"]) or Decimal(
                exact
            ) == expected
            assert bundle["consistency"]["reconciled"]
            assert (
                bundle["consistency"]["holdings_value_exact"]
                == bundle["consistency"]["sectors_value_exact"]
                == exact
            )
            provenance = bundle["meta"]["provenance"]
            assert all(
                x["provenance"] == provenance
                for x in [summary, *bundle["holdings"], *bundle["sectors"]]
            )
            assert bundle["risk_snapshot"] is None and bundle["meta"][
                "deferred_features"
            ] == ["history", "risk", "quant"]

        def import_file(content, filename="w7.csv"):
            mapping = {
                key: key
                for key in [
                    "ticker",
                    "quantity",
                    "average_cost",
                    "current_price",
                    "sector",
                ]
            }
            response = httpx.post(
                bases[0] + "/upload/v2/confirm",
                headers=headers,
                files={"file": (filename, content)},
                data={
                    "column_mapping": json.dumps(mapping),
                    "source_digest": sha256(content).hexdigest(),
                    "import_command_id": uuid4().hex,
                },
                timeout=30,
            )
            assert response.status_code == 200
            result = response.json()
            with SessionLocal() as db:
                p = db.get(Portfolio, result["portfolio_id"])
                return p.id, p.active_revision_id

        golden = b"ticker,quantity,average_cost,current_price,sector\nAAA,1.005,1,2,Technology\nBBB,1.005,1,1,Financial Services\n"
        csv_id, csv_revision = import_file(golden)
        csv_bundle = full(csv_id, csv_revision)
        reconcile(csv_bundle)
        assert csv_bundle["summary"]["total_value_exact"] == "3.02"
        assert csv_bundle["summary"]["total_cost_exact"] == "2.02"
        assert csv_bundle["summary"]["total_pnl_exact"] == "1.00"
        book = Workbook()
        for line in [
            ("ticker", "quantity", "average_cost", "current_price", "sector"),
            ("AAA", 1.005, 1, 2, "Technology"),
            ("BBB", 1.005, 1, 1, "Financial Services"),
        ]:
            book.active.append(line)
        buffer = BytesIO()
        book.save(buffer)
        xlsx_id, xlsx_revision = import_file(buffer.getvalue(), "w7.xlsx")
        xlsx_bundle = full(xlsx_id, xlsx_revision, api=1)
        reconcile(xlsx_bundle)
        for key in (
            "total_value_exact",
            "total_cost_exact",
            "total_pnl_exact",
            "total_pnl_pct",
        ):
            assert csv_bundle["summary"][key] == xlsx_bundle["summary"][key]
        checked(
            "golden CSV and XLSX decimal ledgers agree with half-up paise and exact displayed totals"
        )

        large_id, large_revision = import_file(
            b"ticker,quantity,average_cost,current_price,sector\nLARGE,999999999999.1234,999999999.9999,999999999.9999,Technology\nSMALL,0.000001,1,12345.6789,Financial Services\n"
        )
        large = full(large_id, large_revision)
        reconcile(large)
        assert Decimal(large["summary"]["total_value_exact"]) > Decimal(2**53)
        assert (
            next(h for h in large["holdings"] if h["ticker"] == "SMALL")[
                "market_value_exact"
            ]
            == "0.01"
        )
        checked(
            "large and tiny accepted positions retain exact paise beyond binary-number precision"
        )

        partial_id, partial_revision = import_file(
            b"ticker,quantity,average_cost,current_price,sector\nAAA,2,100,120,Technology\nBBB,3,200,,Technology\nCCC,1,50,,Unpriced\n"
        )
        partial = full(partial_id, partial_revision)
        reconcile(partial)
        assert (
            partial["summary"]["total_value_exact"] == "240.00"
            and partial["summary"]["total_cost_exact"] == "850.00"
        )
        assert (
            partial["summary"]["coverage_pct"] == 33.33
            and partial["summary"]["total_pnl_exact"] is None
        )
        assert all(h["weight"] is None for h in partial["holdings"])
        assert (
            partial["sectors"][0]["weight_basis"] == "available_prices"
            and partial["sectors"][0]["coverage_pct"] == 50
        )
        checked(
            "partial valuation and allocation identify their priced subset without whole-portfolio P&L"
        )

        with SessionLocal.begin() as db:
            point = db.scalar(
                select(MarketObservation).where(
                    MarketObservation.portfolio_id == partial_id,
                    MarketObservation.ticker == "AAA",
                )
            )
            payload = dict(point.payload)
            payload["as_of"] = "2024-01-01T00:00:00Z"
            point.payload = payload
        aged = full(partial_id)
        reconcile(aged)
        assert (
            aged["summary"]["total_value_exact"] is None
            and aged["summary"]["total_cost_exact"] == "850.00"
        )
        assert (
            aged["sectors"] == []
            and aged["holdings"][0]["price_observation"]["quality"] == "stale"
        )
        checked(
            "stale and missing prices retain provenance but cannot become zero or cost-basis valuations"
        )

        pinned = full(csv_id, csv_revision)
        token = pinned["meta"]["provenance"]["read_token"]
        for route in ("/portfolio/", "/portfolio/summary", "/portfolio/sectors"):
            payload = get(
                route
                + f"?portfolio_id={csv_id}&revision_id={csv_revision}&expected_read_token={token}",
                api=1,
            )
            rows = payload if isinstance(payload, list) else [payload]
            assert all(
                row["provenance"]["revision_id"] == csv_revision
                and row["provenance"]["read_token"] == token
                for row in rows
            )
        assert full(csv_id)["meta"]["provenance"]["read_token"] == token
        checked(
            "dashboard holdings summary and sectors share stable explicit revision and observation identity"
        )

        for route in (
            "/portfolio/full",
            "/portfolio/",
            "/portfolio/summary",
            "/portfolio/sectors",
        ):
            get(route + f"?portfolio_id={csv_id}", who=other, status=404)
            get(route, who={}, status=401)
        full(csv_id, csv_revision + 100000, status=409)
        assert full(who=other)["meta"]["portfolio_id"] not in (
            csv_id,
            xlsx_id,
            large_id,
            partial_id,
        )
        checked(
            "all four core reads reject anonymous other-owner and noncurrent-revision selection"
        )

        def pause_read_during(write, portfolio, read_owner=owner):
            entered, release, writer_started = (
                threading.Event(),
                threading.Event(),
                threading.Event(),
            )
            identity = {}
            original = read_model.current_observations

            def paused(*args, **kwargs):
                entered.set()
                if not release.wait(15):
                    raise RuntimeError("Synthetic read pause timed out")
                return original(*args, **kwargs)

            def read():
                with SessionLocal() as db:
                    return (
                        PortfolioReadService(db, user_id=read_owner)
                        .read_bundle(portfolio_id=portfolio)
                        .model_dump(mode="json")
                    )

            def writer():
                with SessionLocal() as db:
                    identity["pid"] = db.scalar(text("select pg_backend_pid()"))
                    writer_started.set()
                    return write(db)

            with ThreadPoolExecutor(max_workers=2) as pool:
                with patch.object(read_model, "current_observations", paused):
                    reading = pool.submit(read)
                    try:
                        assert entered.wait(10)
                        writing = pool.submit(writer)
                        assert writer_started.wait(10)

                        def blocked():
                            with SessionLocal() as db:
                                return (
                                    db.scalar(
                                        text(
                                            "select cardinality(pg_blocking_pids(:pid))"
                                        ),
                                        {"pid": identity["pid"]},
                                    )
                                    > 0
                                )

                        until(blocked, timeout=10)
                        assert not reading.done() and not writing.done()
                    finally:
                        release.set()
                    before = reading.result(timeout=15)
                    after = writing.result(timeout=15)
            reconcile(before)
            return before, after

        def refresh(db):
            p, _, _ = PortfolioManagerService(db, user_id=owner).refresh_portfolio(
                csv_id,
                [
                    HoldingBase(
                        ticker="NEW",
                        name="New accepted",
                        quantity=3,
                        average_cost=20,
                        current_price=22,
                    )
                ],
                "new.csv",
                source_content=b"new-synthetic-source",
                expected_revision_id=csv_revision,
                check_expected_revision=True,
            )
            return p.active_revision_id

        before, refreshed_revision = pause_read_during(refresh, csv_id)
        assert (
            before["meta"]["revision_id"] == csv_revision
            and before["summary"]["total_value_exact"] == "3.02"
        )
        refreshed = full(csv_id, refreshed_revision)
        reconcile(refreshed)
        assert refreshed["summary"]["total_value_exact"] == "66.00" and [
            h["ticker"] for h in refreshed["holdings"]
        ] == ["NEW"]
        full(csv_id, csv_revision, status=409)
        checked(
            "concurrent refresh waits for the read lock and cannot mix accepted positions or observations"
        )

        def activate(db):
            return (
                PortfolioManagerService(db, user_id=owner)
                .activate(xlsx_id)
                .activated_id
            )

        before, activated = pause_read_during(activate, csv_id)
        assert before["meta"]["portfolio_id"] == csv_id and activated == xlsx_id
        assert full()["meta"]["portfolio_id"] == xlsx_id
        checked(
            "concurrent activation preserves the captured portfolio identity and later reads select the new active portfolio"
        )

        with SessionLocal.begin() as db:
            db.scalar(select(User).where(User.id == owner).with_for_update())
            db.query(Portfolio).filter(Portfolio.user_id == owner).update(
                {Portfolio.is_active: False}
            )
            db.query(Portfolio).filter(Portfolio.id == large_id).update(
                {Portfolio.is_active: True}
            )
            response = httpx.get(
                bases[0] + "/portfolio/full", headers=headers, timeout=10
            )
            assert (
                response.status_code == 503 and response.headers["Retry-After"] == "1"
            )
            assert response.json()["detail"] == "Portfolio is busy. Retry the read."
        assert full()["meta"]["portfolio_id"] == large_id
        checked(
            "a busy selection has a bounded safe 503 and recovery cannot fabricate an empty active portfolio"
        )

        with SessionLocal.begin() as db:
            legacy = Portfolio(
                name="Synthetic legacy", source="uploaded", is_active=False
            )
            db.add(legacy)
            db.flush()
            legacy_id = legacy.id
            db.add(
                Holding(
                    portfolio_id=legacy.id,
                    ticker="OLD",
                    name="Synthetic legacy",
                    quantity=1,
                    average_cost=100,
                    current_price=110,
                    currency="INR",
                    price_status="uploaded_current_price",
                    price_timestamp=datetime.now(timezone.utc),
                )
            )

        def refresh_legacy(db):
            p, _, _ = PortfolioManagerService(db).refresh_portfolio(
                legacy_id,
                [
                    HoldingBase(
                        ticker="UPDATED",
                        name="Synthetic replacement",
                        quantity=2,
                        average_cost=20,
                        current_price=25,
                    )
                ],
                "legacy.csv",
                source_content=b"synthetic-legacy-replacement",
            )
            return p.id

        before, _ = pause_read_during(refresh_legacy, legacy_id, read_owner=None)
        assert (
            before["summary"]["total_value_exact"] == "110.00"
            and before["meta"]["provenance"]["position_source"] == "legacy_projection"
        )
        with SessionLocal() as db:
            legacy_after = PortfolioReadService(db).read_bundle(portfolio_id=legacy_id)
            assert legacy_after.summary.total_value_exact == "50.00"
        checked(
            "legacy unowned reads share the import lock and never read owned rows or mixed replacements"
        )

        settings.UPLOAD_SCHEDULE_ENRICHMENT = True
        with SessionLocal() as db:
            p = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                [
                    HoldingBase(
                        ticker="TCS",
                        name="Synthetic fixture",
                        quantity=2,
                        average_cost=100,
                    )
                ],
                "fixture.csv",
                source_content=b"synthetic-worker-read",
            )
            worker_id = p.id
        settings.UPLOAD_SCHEDULE_ENRICHMENT = False
        for _ in range(2):
            with SessionLocal.begin() as db:
                q = JobQueue(db)
                q.dispatch()
                lease = q.claim()
                inputs = q.inputs(lease)
            result = execute_stage(lease.stage, inputs, "synthetic")
            if lease.stage == "enrichment":
                with SessionLocal.begin() as db:
                    assert JobQueue(db).publish(lease, result)
            else:
                assert lease.stage == "prices"

                def publish(db):
                    published = JobQueue(db).publish(lease, result)
                    db.commit()
                    return published

                before, published = pause_read_during(publish, worker_id)
                assert published and before["summary"]["total_value_exact"] is None
        after = full(worker_id)
        reconcile(after)
        assert after["summary"]["total_value_exact"] == "222.00"
        get(
            "/portfolio/summary"
            + f'?portfolio_id={worker_id}&expected_read_token={before["meta"]["provenance"]["read_token"]}',
            status=409,
        )
        checked(
            "fenced provider publication waits for the read and an old same-revision observation token is rejected"
        )

        assert after['fundamentals_summary']['available']
        outside_test = full(worker_id, api=2)
        assert outside_test['summary']['total_value_exact'] is None
        assert outside_test['holdings'][0]['sector'] == 'Unknown'
        assert outside_test['fundamentals_summary']['available'] is False
        assert outside_test['fundamentals_summary']['holdings_with_data'] == 0
        assert outside_test['fundamentals_summary']['coverage_pct'] == 0
        checked('development reads exclude persisted synthetic prices profiles and fundamentals consistently')

        with SessionLocal.begin() as db:
            row = db.scalar(select(Holding).where(Holding.portfolio_id == csv_id))
            row.quantity = 999
        full(csv_id, status=409)
        with SessionLocal.begin() as db:
            row = db.scalar(select(Holding).where(Holding.portfolio_id == csv_id))
            row.quantity = 3
            p = db.get(Portfolio, csv_id)
            p.active_revision_id = xlsx_revision
        full(csv_id, status=409)
        with SessionLocal.begin() as db:
            db.get(Portfolio, csv_id).active_revision_id = refreshed_revision
        checked(
            "projection drift and a foreign portfolio revision pointer fail closed without leaking accepted data"
        )

        with SessionLocal() as db:
            accepted_before = list(
                db.scalars(select(HoldingRevision.payload).order_by(HoldingRevision.id))
            )
            observations_before = db.scalar(
                select(func.count()).select_from(MarketObservation)
            )
        for process, _ in processes:
            stop(process)
        # Restart one real API; stored source/revision identity needs no in-memory provider state.
        port = free_port()
        log = open(Path(temporary.name) / "restart.log", "wb")
        process = subprocess.Popen(
            [
                sys.executable,
                "-m",
                "uvicorn",
                "app.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                str(port),
                "--log-level",
                "warning",
            ],
            cwd=BACKEND,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
        )
        processes.append((process, log))
        bases[0] = f"http://127.0.0.1:{port}/api/v1"

        def restarted():
            try:
                return (
                    httpx.get(
                        bases[0].replace("/api/v1", "/readiness"), timeout=1
                    ).status_code
                    == 200
                )
            except httpx.HTTPError:
                return False

        until(restarted)
        reconcile(full(xlsx_id, xlsx_revision))
        with SessionLocal() as db:
            assert (
                list(
                    db.scalars(
                        select(HoldingRevision.payload).order_by(HoldingRevision.id)
                    )
                )
                == accepted_before
            )
            assert (
                db.scalar(select(func.count()).select_from(MarketObservation))
                == observations_before
            )
            assert (
                db.scalar(select(Portfolio.user_id).where(Portfolio.id == xlsx_id))
                == owner
                != other_owner
            )
        checked(
            "API restart preserves exact read state and read requests never mutate accepted positions or observations"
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
        (folder / "w7.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            "W7 portfolio read model: " + ("PASS" if report["passed"] else "FAIL"),
            flush=True,
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
