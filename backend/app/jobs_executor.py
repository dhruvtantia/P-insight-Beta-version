"""Provider-independent, bounded stage executor; W6 owns live adapters."""
import os
import json
import signal
import sys
import time


def execute_stage(stage, holdings, mode="offline", *, failure_stage=None):
    from app.core.config import settings

    if mode == "synthetic" and (
        settings.APP_ENV != "test" or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true"
    ):
        raise RuntimeError("Synthetic execution requires opted-in test mode")
    if mode == "personal":
        from app.core.provider_policy import external_provider_allowed

        if not external_provider_allowed():
            raise RuntimeError("Personal mode requires the local personal feed")
    if failure_stage == stage:
        if (
            mode != "synthetic"
            or settings.APP_ENV != "test"
            or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true"
        ):
            raise RuntimeError("Fault injection requires opted-in synthetic execution")
        time.sleep(3600)  # Only reachable through the guarded synthetic harness.
    from app.market_data.adapters import adapter_for
    from app.market_data.budgets import BoundedAdapter, ProviderBudget
    from app.market_data.contracts import unavailable

    adapter = BoundedAdapter(
        adapter_for(mode, holdings),
        ProviderBudget(
            timeout=settings.PROVIDER_TIMEOUT_SECONDS,
            attempts=settings.PROVIDER_MAX_ATTEMPTS,
            concurrency=settings.PROVIDER_CONCURRENCY,
            requests_per_second=settings.PROVIDER_REQUESTS_PER_SECOND,
        ),
    )
    try:
        result = {
            "state": "succeeded",
            "source": mode,
            "patches": [],
            "history": [],
            "observations": [],
        }
        selected = holdings[: settings.PROVIDER_MAX_INSTRUMENTS]

        def observe(method, h):
            identity = adapter.call("resolve", h)
            if method == "resolve":
                return identity
            if identity.value is None:
                kind = {
                    "profile": "profile",
                    "price": "price",
                    "fundamentals": "fundamentals",
                    "peers": "peers",
                    "history": "history",
                }[method]
                value = unavailable(
                    h["ticker"],
                    kind,
                    quality=identity.quality,
                    source=identity.source,
                    reason=identity.reason,
                )
                return [value] if method == "history" else value
            return adapter.call(method, h)

        def record(value):
            rows = value if isinstance(value, list) else [value]
            result["observations"].extend(o.model_dump(mode="json") for o in rows)

        for h in selected if stage != "finalize" else []:
            if stage == "enrichment":
                identity, profile, fundamentals, peers = [
                    observe(method, h) for method in ("resolve", "profile", "fundamentals", "peers")
                ]
                for item in (identity, profile, fundamentals, peers):
                    record(item)
                patch = {
                    "ticker": h["ticker"],
                    "normalized_ticker": h["ticker"],
                    "name_status": "from_file"
                    if h.get("name") and h["name"] != h["ticker"]
                    else "ticker_fallback",
                    "sector_status": "from_file" if h.get("sector") else "unknown",
                    "fundamentals_status": "fetched"
                    if fundamentals.value is not None
                    else "not_applicable"
                    if h.get("asset_class") == "ETF"
                    else "unavailable",
                    "peers_status": "none" if peers.value == [] else "unavailable",
                    "enrichment_status": "partial",
                }
                if profile.value:
                    patch.update(
                        profile.value,
                        name_status="from_file"
                        if h.get("name") and h["name"] != h["ticker"]
                        else "synthetic",
                        sector_status="from_file"
                        if h.get("sector") and h["sector"] != "Unknown"
                        else "synthetic",
                        enrichment_status="enriched",
                    )
                result["patches"].append(patch)
            elif stage == "prices":
                price = observe("price", h)
                record(price)
                if price.value is not None:
                    result["patches"].append({"ticker": h["ticker"], "current_price": price.value})
            elif stage == "history":
                record(observe("history", h))
            else:
                raise ValueError("Unknown stage")
        if stage == "history" and selected:
            from app.market_data.contracts import Observation

            points = [Observation.model_validate(o) for o in result["observations"]]
            dates = sorted({o.as_of.date().isoformat() for o in points if o.value is not None})
            for index, day in enumerate(dates):
                values = {
                    o.ticker: o.value
                    for o in points
                    if o.value is not None and o.as_of.date().isoformat() == day
                }
                if len(values) == len(holdings) and all(
                    o.quality == ("available" if mode == "personal" else "synthetic") for o in points
                ):
                    result["history"].append(
                        {
                            "date": day,
                            "total_value": sum(
                                h["quantity"] * values[h["ticker"]] for h in holdings
                            ),
                            "benchmark": 100.0 + index,
                        }
                    )
        valued = {"synthetic", "available"}
        disabled = mode == "offline" or (mode == "personal" and stage == "enrichment")
        if stage != "finalize" and (
            disabled
            or len(selected) != len(holdings)
            or any(
                o["quality"] not in valued
                and not (o["kind"] == "fundamentals" and o["reason"] == "not_applicable")
                for o in result["observations"]
            )
        ):
            result.update(
                state="partial",
                reason="provider_disabled" if disabled else "provider_failed",
            )
        if stage == "history" and not result["history"]:
            result.update(
                state="partial",
                reason="provider_disabled" if disabled else "provider_failed",
            )
        return result
    finally:
        adapter.close()


def provider_child(
    connection,
    stage,
    holdings,
    mode,
    limits,
    failure_stage,
    parent_pid,
    compute_stage=None,
    compute_marker=None,
):
    from app.ingestion.worker import configure_resource_limits

    try:
        # A killed parent cannot leave a blocked adapter running indefinitely.
        # Linux also terminates immediately on parent death; the independent
        # wall alarm covers macOS and the race during spawn/startup.
        signal.setitimer(signal.ITIMER_REAL, limits["timeout"])
        if sys.platform.startswith("linux"):
            import ctypes

            if ctypes.CDLL(None).prctl(1, signal.SIGTERM, 0, 0, 0) != 0:
                raise RuntimeError("Child lifetime guard unavailable")
        if os.getppid() != parent_pid:
            return
        configure_resource_limits(
            {
                "UPLOAD_PARSER_MEMORY_MB": limits["memory_mb"],
                "UPLOAD_PARSE_TIMEOUT_SECONDS": limits["timeout"],
            }
        )
        if compute_stage == stage:
            from app.core.config import settings

            if (
                mode != "synthetic"
                or settings.APP_ENV != "test"
                or os.environ.get("PINSIGHT_SYNTHETIC_ONLY") != "true"
            ):
                raise RuntimeError("Fault injection requires opted-in synthetic execution")
            from pathlib import Path

            Path(compute_marker).write_text(str(os.getpid()))
            time.sleep(3600)
        from app.services.job_effects import validate_result

        result = validate_result(
            stage, execute_stage(stage, holdings, mode, failure_stage=failure_stage)
        )
        connection.send_bytes(
            json.dumps(["ok", result], allow_nan=False, separators=(",", ":")).encode()
        )
    except BaseException:
        connection.send_bytes(b'["error","provider_failed"]')
    finally:
        connection.close()
