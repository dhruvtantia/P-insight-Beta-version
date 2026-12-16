"""Per-adapter deadlines, retries, rate and concurrency limits.

A timed-out call retains its execution slot until it actually exits. The adapter
circuit then stops new work. W5's independent child deadline also reaps blocked
threads; no request thread or database transaction hosts provider computation.
"""
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass
import math
import threading
import time

from app.market_data.contracts import Observation, unavailable


@dataclass(frozen=True)
class ProviderBudget:
    timeout: float = 2
    attempts: int = 2
    concurrency: int = 1
    requests_per_second: float = 100000
    backoff: float = 0.05

    def __post_init__(self):
        if (
            not all(
                not isinstance(v, bool) and math.isfinite(v) and v > 0
                for v in (self.timeout, self.requests_per_second, self.backoff)
            )
            or isinstance(self.attempts, bool)
            or not isinstance(self.attempts, int)
            or not 1 <= self.attempts <= 3
            or isinstance(self.concurrency, bool)
            or not isinstance(self.concurrency, int)
            or not 1 <= self.concurrency <= 4
        ):
            raise ValueError("Invalid provider budget")


class BoundedAdapter:
    def __init__(self, adapter, budget, *, clock=time.monotonic, sleep=time.sleep):
        self.adapter, self.budget, self.clock, self.sleep = adapter, budget, clock, sleep
        self.slots = threading.BoundedSemaphore(budget.concurrency)
        self.rate_lock = threading.Lock()
        self.executor = ThreadPoolExecutor(
            max_workers=budget.concurrency, thread_name_prefix="provider"
        )
        self.next_at = 0.0
        self.timed_out = False

    def close(self):
        self.executor.shutdown(wait=False, cancel_futures=True)

    def call(self, method, holding):
        kind = {
            "resolve": "instrument",
            "profile": "profile",
            "price": "price",
            "fundamentals": "fundamentals",
            "peers": "peers",
            "history": "history",
        }[method]

        def failed(reason):
            result = unavailable(
                holding["ticker"],
                kind,
                quality="provider_failed",
                source={"LocalFixtureAdapter": "local_fixture", "PersonalAdapter": "personal_feed"}.get(
                    self.adapter.__class__.__name__, "offline"
                ),
                reason=reason,
            )
            return [result] if method == "history" else result

        if self.timed_out:
            return failed("timeout")
        deadline = self.clock() + self.budget.timeout
        for attempt in range(self.budget.attempts):
            with self.rate_lock:
                now = self.clock()
                wait = max(0, self.next_at - now)
                if now + wait >= deadline:
                    return failed("rate_limited")
                self.next_at = max(now, self.next_at) + 1 / self.budget.requests_per_second
            if wait:
                self.sleep(wait)
            remaining = deadline - self.clock()
            if remaining <= 0 or not self.slots.acquire(timeout=remaining):
                return failed("rate_limited")

            def invoke():
                try:
                    return getattr(self.adapter, method)(holding)
                finally:
                    self.slots.release()

            try:
                future = self.executor.submit(invoke)
            except Exception:
                self.slots.release()
                return failed("provider_failed")
            try:
                output = future.result(timeout=max(0.001, deadline - self.clock()))
                if self.clock() > deadline:
                    self.timed_out = True
                    return failed("timeout")
                rows = output if method == "history" else [output]
                if not isinstance(rows, list) or len(rows) > 400:
                    return failed("invalid_response")
                validated = [
                    Observation.model_validate(
                        row.model_dump() if isinstance(row, Observation) else row
                    )
                    for row in rows
                ]
                if any(o.ticker != holding["ticker"] or o.kind != kind for o in validated):
                    return failed("invalid_response")
                return validated if method == "history" else validated[0]
            except FutureTimeout:
                self.timed_out = True
                return failed("timeout")
            except (ValueError, TypeError, KeyError):
                return failed("invalid_response")
            except Exception:
                if attempt + 1 == self.budget.attempts:
                    return failed("provider_failed")
                delay = self.budget.backoff * 2**attempt
                if self.clock() + delay >= deadline:
                    return failed("timeout")
                self.sleep(delay)
        return failed("provider_failed")
