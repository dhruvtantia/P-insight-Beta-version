"""Synthetic-only local runtime with a separate durable worker."""

import argparse
import json
import os
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

from sqlalchemy.engine import make_url

from app.core.config import settings
from app.db.database import SessionLocal
from app.db.init_db import verify_managed_schema
from app.models.user import User
from app.models.portfolio import Portfolio, Holding


def validate_local():
    url = make_url(settings.DATABASE_URL)
    if (
        settings.APP_ENV != "test"
        or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true"
        or os.environ.get("PINSIGHT_DATA_REGION") != "local-synthetic"
        or url.host != "postgres"
        or url.database != "p_insight"
        or url.username != "p_insight"
        or url.get_backend_name() != "postgresql"
        or not settings.AUTH_ENABLED
        or settings.SUPABASE_URL != "http://identity.invalid"
        or settings.SUPABASE_JWT_SECRET
    ):
        raise RuntimeError("Local runtime requires the isolated synthetic Compose configuration")


def seed(session):
    """Idempotent fixtures: do not overwrite modified or unrelated portfolios."""
    for number in (1, 2):
        subject = f"00000000-0000-4000-8000-{number:012d}"
        user = session.query(User).filter_by(supabase_user_id=subject).one_or_none()
        if user is None:
            user = User(supabase_user_id=subject, email=f"fixture{number}@example.invalid")
            session.add(user)
            session.flush()
        from app.services.import_lock import lock_import_owner
        lock_import_owner(session, user_id=user.id, allow_disabled=True)
        session.refresh(user)
        if user.is_disabled:
            continue
        existing = session.query(Portfolio).filter_by(user_id=user.id).first()
        fixture = session.query(Portfolio).filter_by(
            user_id=user.id, description="Synthetic W1 fixture, not market data"
        ).first()
        if existing is None:
            portfolio = Portfolio(user_id=user.id, name=f"Synthetic INR {number}",
                                  source="mock", data_classification="synthetic", is_active=True,
                                  description="Synthetic W1 fixture, not market data")
            portfolio.holdings = [Holding(ticker="FIXTURE.NS", name="Synthetic equity",
                                         quantity=number, average_cost=100, currency="INR",
                                         current_price=None, price_status="missing")]
            session.add(portfolio)
        elif fixture is not None:
            fixture.source = "mock"
            fixture.data_classification = "synthetic"
    session.flush()


def worker():
    from app.jobs_worker import DurableWorker
    runner = DurableWorker()
    thread = threading.Thread(target=runner.run, name='durable-worker', daemon=True)
    thread.start()

    class Probe(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/readiness":
                self.send_error(404)
                return
            try:
                verify_managed_schema()
                recent = runner.last_success is not None and time.monotonic() - runner.last_success < (
                    settings.JOB_STAGE_TIMEOUT_SECONDS + settings.JOB_LEASE_SECONDS + 10)
                code = 200 if thread.is_alive() and recent else 503
            except Exception:
                code = 503
            payload = json.dumps({"runtime_ready": code == 200,
                                  "mode": "durable-worker", "enrichment_enabled": True,
                                  "provider_mode": settings.JOB_PROVIDER_MODE}).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, *_args):
            pass

    server = HTTPServer(("0.0.0.0", 8001), Probe)
    def shutdown(*_args):
        runner.stop.set()
        threading.Thread(target=server.shutdown).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, shutdown)
    print("Durable worker ready; provider mode: " + settings.JOB_PROVIDER_MODE, flush=True)
    try:
        server.serve_forever()
    finally:
        runner.stop.set()
        thread.join(timeout=5)
        server.server_close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["api", "worker", "seed", "check"])
    args = parser.parse_args()
    validate_local()
    verify_managed_schema()
    if args.command == "seed":
        with SessionLocal.begin() as session:
            seed(session)
        print("Synthetic seed complete")
    elif args.command == "api":
        import uvicorn
        uvicorn.run("app.main:app", host="0.0.0.0", port=8000)
    elif args.command == "worker":
        worker()
    else:
        print("Local schema check passed")


if __name__ == "__main__":
    main()
