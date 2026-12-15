import argparse
import asyncio
import logging
import os
import socket
import subprocess
from pathlib import Path

import uvicorn

from .access import HOST, PORT, ORIGIN, authorize
from .server import make_app

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def assets():
    # Build in memory before prompting. Never pass the operator's inputs to Node.
    ui = FRONTEND / "broker-preview"
    js = subprocess.check_output(["node", "compile.cjs"], cwd=ui, timeout=30)
    modules = FRONTEND / "node_modules"
    return {
        "/index.html": (ui / "index.html").read_bytes(),
        "/preview.css": (ui / "preview.css").read_bytes(),
        "/preview.js": b";\n".join(
            [
                (modules / name / "umd" / f"{name}.production.min.js").read_bytes()
                for name in ("react", "react-dom")
            ]
            + [js]
        ),
    }


def main():
    parser = argparse.ArgumentParser(description="P-Insight local Zerodha comparison")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--personal", action="store_true", help="Interactive private account mode")
    mode.add_argument("--check", action="store_true", help="Check local assets, no login or server")
    args = parser.parse_args()
    try:
        files = assets()
    except (OSError, subprocess.SubprocessError):
        raise SystemExit(
            "Check Node and the installed frontend dependencies in docs/ZERODHA_PREVIEW.md."
        ) from None
    if args.check:
        print("Preview dependencies and assets ready. No broker connection made.")
        return
    logging.disable(logging.CRITICAL)
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind((HOST, PORT))
            sock.listen(32)
        except OSError:
            raise SystemExit(
                f"Cannot start on {ORIGIN}. Check for another preview process."
            ) from None
        try:
            profile = authorize(args.personal)
        except (ValueError, EOFError, KeyboardInterrupt) as exc:
            raise SystemExit(str(exc) or "Cancelled.") from None
        store = None
        if profile is None:
            # The preview never points the application engine at a configured service.
            os.environ.update(DATABASE_URL="sqlite:///:memory:", UPLOAD_SCHEDULE_ENRICHMENT="false")
            from .storage import MockPortfolio

            try:
                store = MockPortfolio(
                    FRONTEND.parent / ".local-runtime" / "mock-zerodha" / "portfolio.db"
                )
                store.read()
            except Exception:
                raise SystemExit(
                    "Cannot open the mock portfolio. Preserve the database and check the local setup."
                ) from None
        app = make_app(profile, files, store)
        config = uvicorn.Config(
            app,
            host=HOST,
            port=PORT,
            log_config=None,
            access_log=False,
            proxy_headers=False,
            ws="none",
            server_header=False,
            timeout_graceful_shutdown=3,
        )
        if profile:
            print(f"One-time browser unlock code (keep private): {profile.unlock}")
        else:
            print("Synthetic holdings only. Local SQLite storage. No broker connection.")
        print(f"Open {ORIGIN} in a private browser window. Stop with Control-C.", flush=True)
        try:
            asyncio.run(uvicorn.Server(config).serve(sockets=[sock]))
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
