"""Run the loopback backend for Electron, using stdin to track its owner."""

# numpy/OpenBLAS 的初始化必须在进程只有单线程时完成：
# 若先启动 stdin 监视线程再导入 numpy（openpyxl 可选依赖），在部分 Windows
# 子进程环境下会死锁。此处提前导入，后续导入均为无操作。
import numpy  # noqa: F401

import asyncio
import os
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
        # 用原始 os.read 而非 sys.stdin.buffer.read：避免守护线程在解释器
        # 退出时持有 stdin 缓冲锁（_enter_buffered_busy 致命错误）。
        try:
            while os.read(0, 4096):
                pass
        except OSError:
            pass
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
