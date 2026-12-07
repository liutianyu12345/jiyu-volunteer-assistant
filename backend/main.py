import asyncio
import hashlib
import json
import os
import re
import sys
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.agent.browser import AdmissionBrowser
from backend.agent.catalog import public_catalog, validate_choices
from backend.agent.conversation import record_scores
from backend.agent.graph import build_admissions_graph
from backend.agent.jiangsu import JiangsuCatalog, RecommendationQuery, ResearchProfile
from backend.agent.ocr import MAX_UPLOAD_BYTES, read_scorecard
from backend.agent.state import MAX_CHOICES, Choice, Draft, ScoreFact, WorkflowError
from backend.agent.store import DraftStore
from backend.mcp_server.browser_mcp_server import reset_browser

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
FRONTEND = ROOT / "frontend"
DESKTOP_UI = FRONTEND / "pilotdeck" / "dist"
DESKTOP_ASSETS = DESKTOP_UI / "pilotdeck-assets"
PROJECT_ID = hashlib.sha256(os.path.normcase(str(ROOT)).encode()).hexdigest()
APP_PORT = int(os.getenv("APP_PORT", "8000"))
store = DraftStore(os.getenv("ADMISSIONS_DB_PATH", "admissions.sqlite"))
jiangsu = JiangsuCatalog(store)
graph = build_admissions_graph(store, AdmissionBrowser(f"http://127.0.0.1:{APP_PORT}"))
DRAFT_ID = re.compile(r"[A-Za-z0-9_-]{32}")


def proactor_loop_factory(use_subprocess: bool = False):
    return asyncio.ProactorEventLoop() if sys.platform == "win32" else asyncio.SelectorEventLoop()


@asynccontextmanager
async def lifespan(app: FastAPI):
    store.setup()
    jiangsu.setup()
    store.recover_interrupted_submissions()
    try:
        yield
    finally:
        await reset_browser()


app = FastAPI(title="高考志愿填报助手", lifespan=lifespan)
app.mount("/assets", StaticFiles(directory=FRONTEND), name="assets")
app.mount("/pilotdeck-assets", StaticFiles(directory=DESKTOP_ASSETS, check_dir=False), name="pilotdeck-assets")


class Version(BaseModel):
    revision: int = Field(ge=0)


class DraftChoices(Version):
    choices: list[Choice] = Field(max_length=MAX_CHOICES)


class Approval(Version):
    review_id: str = Field(min_length=1, max_length=32)


class CandidateScores(BaseModel):
    score: int | None = Field(default=None, ge=0, le=900)
    rank: int | None = Field(default=None, ge=1, le=9_999_999)


class ChatMessage(BaseModel):
    message: str = Field(min_length=1, max_length=1600)
    topic: Literal["jiangsu"] | None = None
    official_profile: ResearchProfile | None = None


class MockSubmission(BaseModel):
    approval: str = Field(max_length=100)
    choices: list[Choice] = Field(max_length=MAX_CHOICES)


@app.exception_handler(WorkflowError)
async def workflow_error(request: Request, error: WorkflowError):
    return JSONResponse({"detail": str(error)}, status_code=error.status_code)


def require_revision(draft: Draft, revision: int) -> None:
    if draft.revision != revision:
        raise WorkflowError("当前草稿已更新，请刷新后再操作。")


@app.get("/", include_in_schema=False)
async def home():
    return FileResponse(FRONTEND / "index.html")


def desktop_ready() -> bool:
    return (DESKTOP_UI / "index.html").is_file() and DESKTOP_ASSETS.is_dir()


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


@app.get("/mock/{draft_id}", include_in_schema=False)
async def mock_site(draft_id: str):
    if not DRAFT_ID.fullmatch(draft_id):
        raise WorkflowError("找不到这份志愿草稿。", 404)
    store.get(draft_id)
    return FileResponse(FRONTEND / "mock.html")


@app.get("/api/catalog")
async def catalog():
    return public_catalog()


@app.get("/api/jiangsu/catalog")
async def jiangsu_catalog():
    return jiangsu.info


@app.post("/api/jiangsu/recommendations")
async def jiangsu_recommendations(query: RecommendationQuery):
    return jiangsu.recommend(query)


@app.post("/api/drafts", status_code=201)
async def create_draft():
    return store.create()


@app.get("/api/drafts/{draft_id}")
async def get_draft(draft_id: str):
    return store.get(draft_id)


@app.put("/api/drafts/{draft_id}/choices")
async def set_choices(draft_id: str, data: DraftChoices):
    validate_choices(data.choices, require_choice=False)

    def apply(draft: Draft) -> None:
        require_revision(draft, data.revision)
        if data.choices != draft.choices:
            draft.choices = data.choices
            draft.invalidate_review()

    return store.edit(draft_id, apply)


@app.put("/api/drafts/{draft_id}/scores")
async def set_scores(draft_id: str, data: CandidateScores):
    def apply(draft: Draft) -> None:
        for field, value in data.model_dump(exclude_unset=True).items():
            existing = getattr(draft, field)
            source = existing.source if existing and existing.value == value else "manual"
            setattr(draft, field, None if value is None else ScoreFact(
                value=value, source=source, confirmed=True,
            ))

    return store.edit(draft_id, apply)


@app.post("/api/drafts/{draft_id}/scorecard")
async def scorecard(draft_id: str, request: Request):
    store.get(draft_id).ensure_editable()
    content_type = request.headers.get("Content-Type", "").split(";", 1)[0]
    if content_type not in {"image/jpeg", "image/png", "image/webp", "application/octet-stream", ""}:
        raise WorkflowError("请选择 JPEG、PNG 或 WebP 成绩单照片。", 415)
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_UPLOAD_BYTES:
            raise WorkflowError("成绩单照片不能超过 8 MB。", 413)
        data.extend(chunk)
    if not data:
        raise WorkflowError("请选择成绩单照片。", 422)
    values = await asyncio.to_thread(read_scorecard, bytes(data))
    notes = []

    def apply(draft: Draft) -> None:
        notes.extend(record_scores(draft, values, "photo"))

    draft = store.edit(draft_id, apply)
    missing = [label for key, label in (("score", "总分"), ("rank", "位次")) if len(values.get(key, ())) != 1]
    if missing:
        notes.append("请手动补充或确认" + "、".join(missing) + "。")
    return {"draft": draft, "reply": "\n".join(notes) or "照片数据与已确认的成绩一致。"}


@app.post("/api/drafts/{draft_id}/chat")
async def chat(draft_id: str, data: ChatMessage):
    message = data.message.strip()
    if not message:
        raise WorkflowError("请输入想补充的内容。", 422)
    draft = store.get(draft_id)
    if data.topic == "jiangsu" or re.search(r"江苏.*(?:推荐|查|筛|数据|本科|志愿|位次|选科)|(?:查|推荐|筛).*江苏|官方数据", message):
        profile = data.official_profile or ResearchProfile()
        reply, quick_replies = profile.advance(message)
        return {
            "draft": draft, "suggestions": [], "reply": reply,
            "quick_replies": quick_replies, "jiangsu": profile,
        }
    draft.ensure_editable()
    result = await graph.ainvoke({"action": "chat", "draft": draft, "message": message})
    return {"draft": result["draft"], "reply": result["reply"], "suggestions": result["suggestions"]}


@app.post("/api/drafts/{draft_id}/preview")
async def preview(draft_id: str, data: Version):
    draft = store.get(draft_id)
    draft.ensure_editable()
    require_revision(draft, data.revision)
    result = await graph.ainvoke({"action": "preview", "draft": draft})
    return {"draft": result["draft"], "screenshot": result.get("screenshot")}


@app.post("/api/drafts/{draft_id}/approve")
async def approve(draft_id: str, data: Approval):
    draft, token = store.claim(draft_id, data.revision, data.review_id)
    if token is None:
        return draft
    try:
        result = await graph.ainvoke({"action": "submit", "draft": draft, "approval_token": token})
        return result["draft"]
    finally:
        # Also release a claim if execution was canceled before the graph entered its submit node.
        store.release(draft_id, token, invalidate=True)


@app.post("/api/mock/{draft_id}/submit")
async def mock_submit(draft_id: str, data: MockSubmission):
    validate_choices(data.choices)
    return store.accept(draft_id, data.approval, data.choices)


@app.get("/api/mock/{draft_id}/receipt")
async def mock_receipt(draft_id: str):
    return store.get(draft_id).receipt


@app.get("/api/drafts/{draft_id}/events")
async def events(draft_id: str, request: Request):
    store.get(draft_id)
    try:
        last_id = int(request.headers.get("Last-Event-ID", "0"))
    except ValueError:
        last_id = 0

    async def stream():
        cursor = max(last_id, 0)
        while not await request.is_disconnected():
            for event_id, message in store.events_after(draft_id, cursor):
                cursor = event_id
                yield f"id: {event_id}\ndata: {json.dumps(message, ensure_ascii=False)}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(0.75)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
    })


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        app, host="127.0.0.1", port=APP_PORT,
        loop="backend.main:proactor_loop_factory" if sys.platform == "win32" else "auto",
    )
