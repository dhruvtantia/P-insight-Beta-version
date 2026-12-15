"""Exercise the private UI on a disposable loopback socket, with both Kite endpoints replaced."""
import asyncio
import socket
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import uvicorn

from broker_preview import kite, samples, server
from broker_preview.__main__ import FRONTEND, assets
from broker_preview.access import HOST, Personal


async def check(store=None):
    app_key = samples.SAMPLE
    owner = Personal(app_key.key, app_key.secret, app_key.owner, unlock="sample-unlock")
    app = server.make_app(None if store else owner, assets(), store)
    retrieve = kite.retrieve

    async def simulated_exchange(profile, request_token, transport):
        if store:
            assert transport is not None
            return await retrieve(profile, request_token, transport)
        assert transport is None
        return await retrieve(
            profile, request_token, samples.simulated("balanced", "sample_return")
        )

    config = uvicorn.Config(
        app, log_level="error", access_log=False, proxy_headers=False, ws="none"
    )
    runtime = uvicorn.Server(config)
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        port = sock.getsockname()[1]
        with (
            patch.object(server, "ORIGIN", f"http://{HOST}:{port}"),
            patch.object(kite, "LOGIN", f"http://localhost:{port}/test-login"),
            patch.object(kite, "retrieve", simulated_exchange),
        ):
            task = asyncio.create_task(runtime.serve(sockets=[sock]))
            try:
                async with asyncio.timeout(10):
                    while not runtime.started:
                        if task.done():
                            await task
                            raise RuntimeError("Test server stopped")
                        await asyncio.sleep(0.05)
                script = (
                    "scripts/test-zerodha-preview.mjs"
                    if store
                    else "broker-preview/private-check.mjs"
                )
                result = await asyncio.create_subprocess_exec(
                    "node", str(FRONTEND / script), str(port)
                )
                if await result.wait():
                    raise SystemExit("Browser simulation failed")
            finally:
                runtime.should_exit = True
                await task


if __name__ == "__main__":
    asyncio.run(check())
    from broker_preview.storage import MockPortfolio

    with TemporaryDirectory() as directory:
        portfolio = MockPortfolio(Path(directory) / "sample.db")
        asyncio.run(check(portfolio))
        portfolio.engine.dispose()
