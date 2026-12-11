"""Disposable PostgreSQL proof for the cross-stage W0–W7 audit repairs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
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
        stage="W0-W7-integration-audit",
        synthetic_only=True,
        passed=False,
        started=datetime.now(timezone.utc).isoformat(),
        checks=[],
    )
    name = "pinsight-audit-" + uuid4().hex[:10]
    created, processes = False, []
    temporary = tempfile.TemporaryDirectory(prefix="pinsight-audit-")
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
        "FEATURE_PORTFOLIO_CORE": "true",
        "FEATURE_UPLOAD": "true",
        "FEATURE_HISTORY": "true",
        "JOB_PROVIDER_MODE": "offline",
        "UPLOAD_DB_LOCK_TIMEOUT_SECONDS": "2",
        "UPLOAD_DB_STATEMENT_TIMEOUT_SECONDS": "10",
        "FRONTEND_URL": "http://localhost:3000",
        "ALLOWED_ORIGINS": "",
        "PYTHONPATH": str(BACKEND),
    }

    def checked(label):
        report["checks"].append(dict(name=label, passed=True))
        print(label + ": PASS", flush=True)

    def until(check, timeout=20):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            value = check()
            if value:
                return value
            time.sleep(0.03)
        raise RuntimeError("Synthetic audit condition timed out")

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
                "POSTGRES_DB=pinsight_audit",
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
        ] = f"postgresql+psycopg2://postgres:synthetic-only@127.0.0.1:{port}/pinsight_audit"
        run([sys.executable, "-m", "alembic", "upgrade", "head"], env=env)
        os.environ.update(env)
        sys.path.insert(0, str(BACKEND))
        import httpx
        from sqlalchemy import select, text, event, func
        from unittest.mock import patch
        from app.db.database import SessionLocal, engine
        from app.local_runtime import seed
        from app.models.user import User
        from app.models.portfolio import Portfolio, Holding
        from app.models.revision import PortfolioRevision, HoldingRevision, SourceObject
        from app.models.source_blob import SourceBlob
        from app.models.market_observation import MarketObservation
        from app.schemas.portfolio import HoldingBase
        from app.services.portfolio_manager import PortfolioManagerService
        from app.services.portfolio_service import PortfolioReadService
        from app.services.observation_service import read_observations
        import app.services.observation_service as observation_service

        with SessionLocal.begin() as db:
            seed(db)
        with SessionLocal() as db:
            owner = db.scalar(
                select(User.id).where(User.supabase_user_id.endswith("000000000001"))
            )
        headers = {"Authorization": "Bearer local-fixture-1"}
        port = free_port()
        log = open(Path(temporary.name) / "api.log", "wb")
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
        checked(
            "fresh PostgreSQL migration and authenticated API start on the audited source"
        )

        def holding(ticker, quantity=1, cost=100, price=120):
            return HoldingBase(
                ticker=ticker,
                name=ticker,
                quantity=quantity,
                average_cost=cost,
                current_price=price,
                sector="Technology",
            )

        def save(ticker):
            with SessionLocal() as db:
                p = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                    [holding(ticker)],
                    "synthetic.csv",
                    source_content=("synthetic-" + ticker).encode(),
                )
                return p.id

        def get(path, status=200, who=headers):
            response = httpx.get(base + path, headers=who, timeout=10)
            assert response.status_code == status
            return response.json()

        def blocked(pid):
            with SessionLocal() as db:
                return (
                    db.scalar(
                        text("select cardinality(pg_blocking_pids(:pid))"), {"pid": pid}
                    )
                    > 0
                )

        # A02: pause a direct save after it holds portfolio write locks. A reader
        # must wait on the already acquired owner lock, not form a lock cycle.
        save("INITIAL")
        entered, release, reader_started = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        identities = {}

        def pause_update(
            connection, cursor, statement, parameters, context, executemany
        ):
            if (
                connection.info.get("audit_save")
                and statement.lstrip().upper().startswith("UPDATE PORTFOLIOS")
                and not entered.is_set()
            ):
                entered.set()
                if not release.wait(15):
                    raise RuntimeError("Synthetic save pause timed out")

        def write_save():
            with SessionLocal() as db:
                connection = db.connection()
                connection_info = connection.info
                connection_info["audit_save"] = True
                try:
                    p = PortfolioManagerService(
                        db, user_id=owner
                    ).save_uploaded_portfolio(
                        [holding("NEW")],
                        "new.csv",
                        source_content=b"synthetic-new",
                    )
                    return p.id
                finally:
                    connection_info.pop("audit_save", None)

        def read_active():
            with SessionLocal() as db:
                identities["reader"] = db.scalar(text("select pg_backend_pid()"))
                reader_started.set()
                return (
                    PortfolioReadService(db, user_id=owner)
                    .read_bundle()
                    .meta.portfolio_id
                )

        event.listen(engine, "after_cursor_execute", pause_update)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                writing = pool.submit(write_save)
                try:
                    assert entered.wait(10)
                    reading = pool.submit(read_active)
                    assert reader_started.wait(10)
                    until(lambda: blocked(identities["reader"]))
                finally:
                    release.set()
                assert writing.result(timeout=15) == reading.result(timeout=15)
        finally:
            event.remove(engine, "after_cursor_execute", pause_update)
        checked(
            "direct save and W7 read use one owner-first lock order without a deadlock"
        )

        # A01: a failure while choosing the next active portfolio cannot commit
        # removal of source bytes, revisions or holdings on its own.
        replacement = save("REPLACEMENT")
        target = save("DELETEFAIL")
        models = (
            Portfolio,
            Holding,
            PortfolioRevision,
            HoldingRevision,
            SourceObject,
            SourceBlob,
            MarketObservation,
        )

        def counts(db):
            return [
                db.scalar(select(func.count()).select_from(model)) for model in models
            ]

        with SessionLocal() as db:
            before = counts(db)

            def fail_replacement(session, flush_context, instances):
                if any(
                    isinstance(p, Portfolio) and p.id == replacement and p.is_active
                    for p in session.dirty
                ):
                    raise RuntimeError("synthetic replacement failure")

            event.listen(db, "before_flush", fail_replacement)
            try:
                try:
                    PortfolioManagerService(db, user_id=owner).delete(target)
                    raise AssertionError("Synthetic activation failure did not run")
                except RuntimeError:
                    db.rollback()
            finally:
                event.remove(db, "before_flush", fail_replacement)
            assert counts(db) == before and db.get(Portfolio, target).is_active
        checked(
            "replacement failure rolls back portfolio deletion and all private source/revision effects"
        )

        alternate = save("ALTERNATE")
        target = save("DELETEME")
        with SessionLocal.begin() as db:
            db.get(Portfolio, replacement).updated_at = datetime.now(
                timezone.utc
            ) + timedelta(minutes=1)
        entered, release, writer_started = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )

        def delete_paused():
            with SessionLocal() as db:

                def pause_replacement(session, flush_context, instances):
                    if not entered.is_set() and any(
                        isinstance(p, Portfolio) and p.id == replacement and p.is_active
                        for p in session.dirty
                    ):
                        entered.set()
                        if not release.wait(15):
                            raise RuntimeError("Synthetic delete pause timed out")

                event.listen(db, "before_flush", pause_replacement)
                try:
                    return (
                        PortfolioManagerService(db, user_id=owner)
                        .delete(target)
                        .success
                    )
                finally:
                    event.remove(db, "before_flush", pause_replacement)

        def activate():
            with SessionLocal() as db:
                identities["writer"] = db.scalar(text("select pg_backend_pid()"))
                writer_started.set()
                return (
                    PortfolioManagerService(db, user_id=owner)
                    .activate(alternate)
                    .activated_id
                )

        with ThreadPoolExecutor(max_workers=2) as pool:
            deleting = pool.submit(delete_paused)
            try:
                assert entered.wait(10)
                activating = pool.submit(activate)
                assert writer_started.wait(10)
                until(lambda: blocked(identities["writer"]))
            finally:
                release.set()
            assert (
                deleting.result(timeout=15)
                and activating.result(timeout=15) == alternate
            )
        with SessionLocal() as db:
            active = list(
                db.scalars(
                    select(Portfolio.id).where(
                        Portfolio.user_id == owner, Portfolio.is_active.is_(True)
                    )
                )
            )
            assert active == [alternate]
        assert get("/portfolio/full")["meta"]["portfolio_id"] == alternate
        checked(
            "delete and competing activation commit a single readable active portfolio"
        )

        # A03: normalized observation selection must hold the same read scope
        # through both revision identity and the observation query.
        observed = save("OBSOLD")
        entered, release, writer_started = (
            threading.Event(),
            threading.Event(),
            threading.Event(),
        )
        original = observation_service.current_observations

        def paused(*args, **kwargs):
            entered.set()
            if not release.wait(15):
                raise RuntimeError("Synthetic observation pause timed out")
            return original(*args, **kwargs)

        def read_page():
            with SessionLocal() as db:
                return read_observations(db, user_id=owner, portfolio_id=observed)

        def refresh():
            with SessionLocal() as db:
                identities["writer"] = db.scalar(text("select pg_backend_pid()"))
                writer_started.set()
                p, _, _ = PortfolioManagerService(db, user_id=owner).refresh_portfolio(
                    observed,
                    [holding("OBSNEW")],
                    "new.csv",
                    source_content=b"synthetic-observation-refresh",
                )
                return p.active_revision_id

        with ThreadPoolExecutor(max_workers=2) as pool:
            with patch.object(observation_service, "current_observations", paused):
                reading = pool.submit(read_page)
                try:
                    assert entered.wait(10)
                    writing = pool.submit(refresh)
                    assert writer_started.wait(10)
                    until(lambda: blocked(identities["writer"]))
                finally:
                    release.set()
                old = reading.result(timeout=15)
                new_revision = writing.result(timeout=15)
        assert old.revision_id != new_revision and {
            o.ticker for o in old.observations
        } == {"OBSOLD"}
        page = get(f"/portfolios/{observed}/observations")
        assert page["revision_id"] == new_revision and {
            o["ticker"] for o in page["observations"]
        } == {"OBSNEW"}
        with SessionLocal() as db:
            assert read_observations(db, user_id=None, portfolio_id=observed) is None
        get(
            f"/portfolios/{observed}/observations",
            404,
            {"Authorization": "Bearer local-fixture-2"},
        )
        checked(
            "observation reads cannot expose owned data in legacy scope or mix a refresh revision"
        )

        with SessionLocal.begin() as db:
            db.scalar(select(User).where(User.id == owner).with_for_update())
            response = httpx.get(
                base + f"/portfolios/{observed}/observations",
                headers=headers,
                timeout=10,
            )
            assert (
                response.status_code == 503 and response.headers["Retry-After"] == "1"
            )
        assert (
            get(f"/portfolios/{observed}/observations")["revision_id"] == new_revision
        )
        checked(
            "busy observation selection times out safely and recovers with current data"
        )

        with SessionLocal() as db:
            p = PortfolioManagerService(db, user_id=owner).save_uploaded_portfolio(
                [holding("ROUND", 1.005, 1, 1), holding("MISSING", 1, 1, None)],
                "round.csv",
                source_content=b"synthetic-round",
            )
            decimal_id = p.id
        core = get(f"/portfolio/full?portfolio_id={decimal_id}")
        provenance = core["meta"]["provenance"]
        performance = get(
            f'/portfolios/{decimal_id}/holdings/since-purchase?revision_id={provenance["revision_id"]}&expected_read_token={provenance["read_token"]}'
        )
        assert (
            performance["summary"]["total_invested_exact"]
            == core["summary"]["total_cost_exact"]
            == "2.01"
        )
        assert (
            performance["summary"]["total_current_value_exact"]
            == core["summary"]["total_value_exact"]
            == "1.01"
        )
        assert (
            performance["summary"]["total_pnl_exact"] is None
            and performance["summary"]["coverage_pct"] == 50
        )
        assert performance["provenance"]["read_token"] == provenance["read_token"]
        get(
            f"/portfolios/{decimal_id}/holdings/since-purchase?expected_read_token="
            + "a" * 64,
            409,
        )
        checked(
            "since-purchase uses the same exact partial ledger and pinned identity as the dashboard"
        )

        for method, path in [
            ("post", "/portfolios/"),
            ("patch", f"/portfolios/{decimal_id}/rename"),
        ]:
            response = getattr(httpx, method)(
                base + path, headers=headers, json={"name": "   "}, timeout=10
            )
            assert response.status_code == 422
        with SessionLocal.begin() as db:
            db.get(Portfolio, decimal_id).source_metadata = '{"legacy":NaN}'
        metadata = get("/portfolios/")
        item = next(p for p in metadata["portfolios"] if p["id"] == decimal_id)
        assert (
            item["source_meta_parsed"] == {}
            and item["source_metadata"] == '{"legacy":NaN}'
        )
        checked(
            "blank names reject without writes and malformed legacy metadata stays a safe object"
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
        (folder / "w0-w7-audit.json").write_text(json.dumps(report, indent=2) + "\n")
        print(
            "W0-W7 integration audit: " + ("PASS" if report["passed"] else "FAIL"),
            flush=True,
        )
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
