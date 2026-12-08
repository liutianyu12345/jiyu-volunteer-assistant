import asyncio
import hashlib
import os
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.agent.hebei.api import build_hebei_router, build_mock_router
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import WorkflowError
from backend.agent.hebei.settings import SettingsService
from backend.agent.hebei.store import HebeiStore
from backend.mcp_server.browser_mcp_server import reset_browser

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
FRONTEND = ROOT / "frontend"
DESKTOP_UI = FRONTEND / "pilotdeck" / "dist"
DESKTOP_ASSETS = DESKTOP_UI / "pilotdeck-assets"
HEBEI_MOCK = FRONTEND / "hebei"
PROJECT_ID = hashlib.sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()
APP_PORT = int(os.getenv("APP_PORT", "8000"))
ORIGIN = f"http://127.0.0.1:{APP_PORT}"

store = HebeiStore(os.getenv("ADMISSIONS_DB_PATH", "admissions.sqlite"))
catalog = HebeiCatalog(store)
settings_service = SettingsService(store)


def proactor_loop_factory(use_subprocess: bool = False):
    return asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.SelectorEventLoop()


@asynccontextmanager
async def lifespan(app: FastAPI):
    from backend.agent.hebei.browser import TaskService
    from backend.agent.hebei import export as _export_warmup  # 预热导出依赖，避免首次请求阻塞
    store.setup()
    catalog.setup()
    task_service = TaskService(store, catalog, ORIGIN)
    task_service.recover()
    app.include_router(build_hebei_router(store, catalog, settings_service, task_service))
    app.include_router(build_mock_router(store, task_service))
    app.state.task_service = task_service

    async def periodic_snapshot_check():
        # 考季内默认每 4 小时检查已配置来源（当前为本地快照文件；远端来源待配置）。
        while True:
            await asyncio.sleep(4 * 3600)
            try:
                catalog.refresh()
            except Exception:
                pass  # 网络/文件异常时继续查看已验证快照

    checker = asyncio.create_task(periodic_snapshot_check())
    try:
        yield
    finally:
        checker.cancel()
        await reset_browser()


app = FastAPI(title="河北高考志愿助手", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")
app.mount("/pilotdeck-assets", StaticFiles(directory=DESKTOP_ASSETS, check_dir=False), name="pilotdeck-assets")
app.mount("/hebei-assets", StaticFiles(directory=HEBEI_MOCK, check_dir=False), name="hebei-assets")


@app.exception_handler(WorkflowError)
async def workflow_error(request: Request, error: WorkflowError):
    return JSONResponse({"detail": str(error)}, status_code=error.status_code)


def desktop_ready() -> bool:
    return (DESKTOP_UI / "index.html").is_file() and DESKTOP_ASSETS.is_dir()


@app.get("/", include_in_schema=False)
async def home():
    if desktop_ready():
        return FileResponse(DESKTOP_UI / "index.html", headers={"Cache-Control": "no-cache"})
    return HTMLResponse(
        "<!doctype html><html lang='zh-CN'><meta charset='utf-8'>"
        "<title>河北高考志愿助手</title>"
        "<body style='font:16px/1.8 \"Microsoft YaHei\",sans-serif;padding:8vh 9vw'>"
        "<h1>河北高考志愿助手</h1><p>桌面前端尚未构建。请在项目根目录运行 "
        "<code>pnpm build:desktop</code> 后刷新，或使用 Electron 桌面版。</p></body></html>",
        status_code=503,
    )


@app.get("/api/desktop/health", include_in_schema=False)
async def desktop_health():
    return JSONResponse(
        {"app": "admissions-assistant", "protocol": 1, "project": PROJECT_ID, "ui_ready": desktop_ready()},
        headers={"Cache-Control": "no-store"},
    )


@app.get("/desktop", include_in_schema=False)
async def desktop_ui():
    if not desktop_ready():
        raise WorkflowError("桌面前端尚未构建，请先运行 pnpm build:desktop。", 503)
    return FileResponse(DESKTOP_UI / "index.html", headers={
        "Cache-Control": "no-cache",
        "Content-Security-Policy": (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'"
        ),
    })


@app.get("/hebei-mock/{task_id}", include_in_schema=False)
async def hebei_mock_site(task_id: str):
    store.get_task(task_id)
    page = HEBEI_MOCK / "mock.html"
    if not page.is_file():
        raise WorkflowError("河北模拟站页面尚未就绪。", 503)
    return FileResponse(page)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app, host="127.0.0.1", port=APP_PORT,
        loop="backend.main:proactor_loop_factory" if sys.platform == "win32" else "auto",
    )
