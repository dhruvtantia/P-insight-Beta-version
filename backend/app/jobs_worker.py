"""Independent durable worker/dispatcher. Provider work never runs in the API."""
import argparse
import json
import logging
import multiprocessing
import os
from pathlib import Path
import signal
import threading
import time

from app.core.config import settings
from app.db.database import SessionLocal
from app.jobs_executor import provider_child
from app.services.durable_jobs import JobQueue

logger = logging.getLogger(__name__)


class DurableWorker:
    def __init__(self, *, db_factory=SessionLocal, stop=None, pause_stage=None, marker=None,
                 failure_stage=None, after_publish=False, compute_stage=None, compute_marker=None):
        self.db_factory = db_factory
        self.stop = stop or threading.Event()
        self.pause_stage, self.marker = pause_stage, marker
        self.failure_stage, self.after_publish = failure_stage, after_publish
        self.compute_stage, self.compute_marker = compute_stage, compute_marker
        self.last_success = None
        if bool(pause_stage) != bool(marker):
            raise ValueError('Pause stage and marker must be supplied together')
        if bool(compute_stage) != bool(compute_marker):
            raise ValueError('Compute stage and marker must be supplied together')
        if any((pause_stage, marker, failure_stage, after_publish, compute_stage, compute_marker)) and (
            settings.APP_ENV != 'test' or settings.JOB_PROVIDER_MODE != 'synthetic'
            or os.environ.get('PINSIGHT_SYNTHETIC_ONLY') != 'true'
        ):
            raise ValueError('Fault injection requires the explicit synthetic test profile')

    def heartbeat(self, lease):
        with self.db_factory.begin() as db:
            return JobQueue(db).heartbeat(lease)

    def _pause(self, lease):
        if self.pause_stage != lease.stage:
            return True
        Path(self.marker).write_text(lease.stage)
        while not self.stop.wait(settings.JOB_HEARTBEAT_SECONDS):
            if not self.after_publish and not self.heartbeat(lease):
                return False
        raise InterruptedError

    def compute(self, lease, holdings):
        context = multiprocessing.get_context('spawn')
        receiver, sender = context.Pipe(duplex=False)
        process = context.Process(target=provider_child, args=(sender, lease.stage, holdings,
            settings.JOB_PROVIDER_MODE, {'memory_mb': settings.UPLOAD_PARSER_MEMORY_MB,
                                       'timeout': settings.JOB_STAGE_TIMEOUT_SECONDS}, self.failure_stage,
            os.getpid(), self.compute_stage, self.compute_marker), daemon=True)
        deadline = time.monotonic() + settings.JOB_STAGE_TIMEOUT_SECONDS
        heartbeat_at = time.monotonic() + settings.JOB_HEARTBEAT_SECONDS
        try:
            process.start()
            sender.close()
            while not self.stop.is_set():
                now = time.monotonic()
                if now >= deadline:
                    raise TimeoutError
                if now >= heartbeat_at:
                    if not self.heartbeat(lease):
                        return None
                    heartbeat_at = now + settings.JOB_HEARTBEAT_SECONDS
                if receiver.poll(min(.05, max(.001, deadline - now))):
                    message = json.loads(receiver.recv_bytes(settings.JOB_MAX_RESULT_BYTES + 1024))
                    if message[0] != 'ok':
                        raise RuntimeError('provider_failed')
                    return message[1]
                if not process.is_alive():
                    raise RuntimeError('provider_failed')
            raise InterruptedError
        finally:
            sender.close()
            if process.pid:
                if process.is_alive():
                    process.terminate()
                process.join(timeout=1)
                if process.is_alive():
                    process.kill()
                    process.join(timeout=1)
                process.close()
            receiver.close()

    def once(self):
        with self.db_factory.begin() as db:
            JobQueue(db).dispatch(limit=1)
        with self.db_factory.begin() as db:
            JobQueue(db).recover(limit=1)
        with self.db_factory.begin() as db:
            lease = JobQueue(db).claim()
        self.last_success = time.monotonic()
        if lease is None:
            return False
        try:
            with self.db_factory.begin() as db:
                holdings = JobQueue(db).inputs(lease)
            if holdings is None:
                return True
            result = self.compute(lease, holdings)
            if result is None:
                return True
            if not self.after_publish and not self._pause(lease):
                return True
            with self.db_factory.begin() as db:
                published = JobQueue(db).publish(lease, result)
            if published and self.after_publish:
                self._pause(lease)
        except InterruptedError:
            raise
        except Exception as error:
            reason = 'provider_timeout' if isinstance(error, TimeoutError) else (
                'invalid_stage_output' if isinstance(error, (ValueError, TypeError, KeyError)) else 'provider_failed')
            with self.db_factory.begin() as db:
                JobQueue(db).fail(lease, reason)
        return True

    def run(self):
        while not self.stop.is_set():
            try:
                worked = self.once()
                if settings.ACCOUNT_FULFILLMENT_ENABLED:
                    from app.services.account_fulfillment import AccountProcessor
                    worked = AccountProcessor(db_factory=self.db_factory).once() or worked
            except InterruptedError:
                break
            except Exception:
                worked = False  # DB outage: durable rows/leases remain for recovery.
                logger.warning('Durable worker database cycle failed; waiting to recover')
            if not worked:
                self.stop.wait(settings.JOB_POLL_SECONDS)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--once', action='store_true')
    parser.add_argument('--test-pause-stage', choices=('enrichment', 'prices', 'history', 'finalize'))
    parser.add_argument('--test-marker')
    parser.add_argument('--test-failure-stage', choices=('enrichment', 'prices', 'history', 'finalize'))
    parser.add_argument('--test-after-publish', action='store_true')
    parser.add_argument('--test-compute-stage', choices=('enrichment', 'prices', 'history', 'finalize'))
    parser.add_argument('--test-compute-marker')
    args = parser.parse_args()
    from app.db.init_db import verify_managed_schema
    verify_managed_schema()
    worker = DurableWorker(pause_stage=args.test_pause_stage, marker=args.test_marker,
                          failure_stage=args.test_failure_stage, after_publish=args.test_after_publish,
                          compute_stage=args.test_compute_stage, compute_marker=args.test_compute_marker)
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: worker.stop.set())
    if args.once:
        worker.once()
    else:
        worker.run()


if __name__ == '__main__':
    main()
