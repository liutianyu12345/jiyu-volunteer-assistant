"""Run the loopback backend for Electron, using stdin to track its owner."""

import asyncio
import sys
from threading import Thread

import uvicorn

from backend.main import APP_PORT, app, proactor_loop_factory


async def run() -> bool:
    loop = asyncio.get_running_loop()
    server = uvicorn.Server(uvicorn.Config(
        app, host="127.0.0.1", port=APP_PORT, access_log=False, timeout_graceful_shutdown=8,
    ))

    def stop_when_owner_exits() -> None:
        # Electron closes the pipe on exit. No command protocol is needed.
        sys.stdin.buffer.read()
        try:
            loop.call_soon_threadsafe(setattr, server, "should_exit", True)
        except RuntimeError:
            pass

    Thread(target=stop_when_owner_exits, daemon=True).start()
    await server.serve()
    return server.started


if __name__ == "__main__":
    with asyncio.Runner(loop_factory=proactor_loop_factory) as runner:
        sys.exit(0 if runner.run(run()) else 1)
