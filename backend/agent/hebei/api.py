"""河北志愿助手 FastAPI 路由：/api/hebei/*、模拟站与 SSE。

由 backend/main.py 挂载。所有写操作校验乐观版本；审核绑定快照与规则版本。
"""
import asyncio
import json
import tempfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field, ValidationError

from backend.agent.hebei import conversation, learning, recommend, review as review_mod
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.memories import MemoryCreate, MemoryService, MemoryUpdate
from backend.agent.hebei.models import (
    Constraint, Fact, PlanItem, Plan, Preferences, Profile, WorkflowError,
)
from backend.agent.hebei.planops import (
    ChangeAction, checked_changes, apply_changes, diff_items, needs_confirmation, restore_version,
)
from backend.agent.hebei.providers import ProviderInput, ProviderService
from backend.agent.hebei.rules import MAX_CHOICES, public_rules
from backend.agent.hebei.settings import SettingsService
from backend.agent.hebei.store import HebeiStore

FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


class ProfilePatch(BaseModel):
    version: int = Field(ge=0)
    patch: dict = Field(default_factory=dict)
    draft_revision: str | None = None


class DraftInput(BaseModel):
    version: int = Field(ge=0)
    revision: str | None = None
    fields: dict
    base: dict


class ProfileCreate(BaseModel):
    label: str = Field(min_length=1, max_length=40)


class CandidateQuery(BaseModel):
    profile_id: str
    batch: Literal["本科批", "专科批"]
    round: str = "集中填报"
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=20, ge=1, le=96)
    keyword: str = Field(default="", max_length=80)
    eligibility: Literal["可填", "禁报", "待核验"] | None = None


class FavoriteInput(BaseModel):
    plan_id: str = Field(min_length=1, max_length=64)
    batch: Literal["本科批", "专科批"]
    round: str
    snapshot_id: str
    tag: Literal["优先考虑", "可以接受", "备选", "不考虑"] = "备选"
    note: str = Field(default="", max_length=500)


class ManualPlan(BaseModel):
    profile_id: str
    batch: Literal["本科批", "专科批"]
    round: str
    items: list[PlanItem] = Field(min_length=1, max_length=MAX_CHOICES)
    accept_pending: bool = False
    snapshot_id: str
    profile_version: int


class PlanCreate(BaseModel):
    profile_id: str
    batch: Literal["本科批", "专科批"]
    round: str = "集中填报"
    name: str = Field(default="", max_length=60)
    target_count: int = Field(default=96, ge=1, le=MAX_CHOICES)
    mix: dict[str, float] | None = None
    include_pending: bool = False
    profile_version: int | None = None
    snapshot_id: str | None = None


class PlanChanges(BaseModel):
    expected_version: int = Field(ge=1)
    actions: list[ChangeAction] = Field(default_factory=list)
    confirm: bool = False
    preview_only: bool = False
    profile_version: int | None = None
    snapshot_id: str | None = None


class PlanRestore(BaseModel):
    profile_version: int | None = None
    snapshot_id: str | None = None
    expected_version: int = Field(ge=1)
    target_version: int = Field(ge=1)
    confirm: bool = False


class PlanCompare(BaseModel):
    a: dict
    b: dict


class PlanCopy(BaseModel):
    name: str = Field(default="", max_length=60)
    sort_by: Literal["tier", "city", "tuition", "reference"] | None = None


class ExplainRequest(BaseModel):
    version: int = Field(ge=1)
    row: int = Field(ge=1, le=MAX_CHOICES)
    question: str = Field(default="", max_length=2000)


class ReviewRequest(BaseModel):
    version: int | None = None


class TaskCreate(BaseModel):
    plan_id: str
    version: int | None = None
    review_id: str
    mode: Literal["内置模拟", "第三方演练", "河北正式"] = "内置模拟"


class TaskAuthorize(BaseModel):
    plan_version: int = Field(ge=1)
    review_id: str


class MockSubmission(BaseModel):
    authorization: str = Field(max_length=100)
    rows: list[dict] = Field(max_length=MAX_CHOICES)


class ExportPreview(BaseModel):
    plan_id: str
    version: int | None = None
    format: Literal["xlsx", "pdf", "both"] = "both"
    anonymized: bool = True
    hide_scores: bool = True
    draft: bool = False


class ExportWrite(BaseModel):
    request_id: str
    path: str = Field(min_length=1, max_length=500)
    overwrite: bool = False


class ModelSettingsUpdate(BaseModel):
    provider: str = "openai-compat"
    base_url: str = ""
    model: str = ""
    api_key: str | None = None
    enabled: bool = False
    send_minimal_context: bool = True


class ChatMessage(BaseModel):
    profile_id: str
    plan_id: str | None = None
    message: str = Field(min_length=1, max_length=2000)
    batch: Literal["本科批", "专科批"] | None = None
    round: str | None = Field(default=None, max_length=20)
    model_id: str = Field(
        default="local", max_length=180,
        pattern=r"^(local|[a-z][a-z0-9-]{0,47}/[^\s/]{1,128})$",
    )


class ProviderTest(BaseModel):
    model_ids: list[str] = Field(default_factory=list, max_length=200)


class MemorySettingsUpdate(BaseModel):
    memory_learning_enabled: bool = True


class MemoryConfirm(BaseModel):
    action: Literal["confirm", "reject"] = "confirm"


class ImportPublish(BaseModel):
    staging_id: str
    confirm: bool = False


_STAGING: dict = {}


def _apply_fact(patch: dict, key: str, profile: Profile) -> None:
    value = patch[key]
    if value is None:
        setattr(profile, key, None)
    elif isinstance(value, dict):
        setattr(profile, key, Fact(
            value=value["value"], source=value.get("source", "对话录入"),
            confirmed=value.get("confirmed", True),
        ))
    else:
        setattr(profile, key, Fact(value=value, source="对话录入", confirmed=True))


def build_hebei_router(store: HebeiStore, catalog: HebeiCatalog,
                       settings_service: SettingsService, task_service) -> APIRouter:
    router = APIRouter(prefix="/api/hebei")
    provider_service = ProviderService(store)
    memory_service = MemoryService(store)

    # ---------- 元数据与快照 ----------

    @router.get("/meta")
    async def meta():
        snapshot = None
        if catalog.bundle is not None:
            snapshot = catalog.coverage()
        return {"rules": public_rules(), "snapshot": snapshot, "data_env": "内置回放"}

    @router.post("/snapshot/refresh")
    async def snapshot_refresh():
        return catalog.refresh()

    @router.post("/snapshot/rollback")
    async def snapshot_rollback():
        digest = store.rollback_snapshot()
        current = store.current_snapshot()
        if current:
            catalog.bundle, catalog.digest = current
        return {"digest": digest}

    # ---------- 快照导入（解析→校验→差异预览→版本发布） ----------

    @router.post("/snapshot/import/preview")
    async def import_preview(request: Request, name: str = "plans.xlsx",
                             publisher: str = "", title: str = "", url: str = "",
                             year: int = 2026):
        import secrets
        from backend.agent.hebei import importer
        from backend.agent.hebei.models import SourceRef
        data = await request.body()
        if not data:
            raise WorkflowError("请选择要导入的文件。", 422)
        if len(data) > 40 * 1024 * 1024:
            raise WorkflowError("导入文件不能超过 40 MB。", 413)
        problems: list[str] = []
        if name.lower().endswith(".json"):
            bundle = importer.parse_bundle(data)
        else:
            if not publisher or not title or not url:
                raise WorkflowError("表格导入须填写发布机构、资料标题与原文链接。", 422)
            rows, _format = importer.parse_upload(name, data)
            source = SourceRef(id="src-import-" + secrets.token_hex(4),
                               publisher=publisher, title=title, url=url)
            plans, problems = importer.parse_plan_rows(rows, source.id)
            if not plans:
                raise WorkflowError("没有解析到有效计划行。" + ("；".join(problems[:3])), 422)
            bundle = importer.merge_plans(catalog.bundle, plans, source, year)
        old = catalog.bundle
        diff = importer.diff_bundles(old, bundle)
        staging_id = secrets.token_urlsafe(12)
        _STAGING[staging_id] = bundle
        return {"staging_id": staging_id, "diff": diff, "problems": problems[:50],
                "digest": importer.bundle_digest(bundle)}

    @router.post("/snapshot/import")
    async def import_publish(data: ImportPublish):
        from backend.agent.hebei import importer
        bundle = _STAGING.get(data.staging_id)
        if bundle is None:
            raise WorkflowError("导入预览已失效，请重新上传。", 404)
        if not data.confirm:
            raise WorkflowError("发布新快照需要明确确认。", 422)
        digest = importer.bundle_digest(bundle)
        store.install_snapshot(bundle, digest)
        catalog.bundle, catalog.digest = bundle, digest
        _STAGING.pop(data.staging_id, None)
        return catalog.coverage()

    # ---------- 站点适配器与正式站指引 ----------

    @router.get("/adapters")
    async def adapters():
        from backend.agent.hebei.adapters import adapter_status
        return {"adapters": adapter_status()}

    @router.get("/official/guidance")
    async def official_guidance(plan_id: str, version: int | None = None):
        from backend.agent.hebei.adapters import official_guidance as guidance
        plan = store.get_plan(plan_id)
        return guidance(plan, plan.version(version))

    # ---------- 档案 ----------

    @router.get("/profiles")
    async def list_profiles():
        return {"profiles": [p.model_dump(mode="json") for p in store.list_profiles()]}

    @router.post("/profiles", status_code=201)
    async def create_profile(data: ProfileCreate):
        return store.create_profile(data.label).model_dump(mode="json")

    @router.get("/profiles/{profile_id}")
    async def get_profile(profile_id: str):
        return store.get_profile(profile_id).model_dump(mode="json")

    @router.get("/profiles/{profile_id}/draft")
    async def get_draft(profile_id: str):
        return {"draft": store.draft(profile_id)}

    @router.put("/profiles/{profile_id}/draft")
    async def put_draft(profile_id: str, data: DraftInput):
        allowed = set(Profile.model_fields) - {"id", "created_at", "version", "province", "year"}
        if (data.fields.keys() != data.base.keys() or not data.fields.keys() <= allowed
                or len(data.model_dump_json()) > 64000):
            raise WorkflowError("草稿字段或长度不合法。", 422)
        return store.draft(profile_id, data.model_dump())

    @router.delete("/profiles/{profile_id}/draft")
    async def discard_draft(profile_id: str, revision: str):
        store.draft(profile_id, {"revision": revision}, discard=True)
        return {"deleted": True}

    @router.put("/profiles/{profile_id}")
    async def update_profile(profile_id: str, data: ProfilePatch):
        def change(current: Profile) -> None:
            patch = data.patch
            for key in ("label", "first_subject", "electives", "health", "qualifications"):
                if key in patch:
                    setattr(current, key, patch[key])
            for key in ("score", "rank", "language"):
                if key in patch:
                    _apply_fact(patch, key, current)
            if "subject_scores" in patch:
                current.subject_scores = {
                    subject: Fact(**fact) if isinstance(fact, dict) else fact
                    for subject, fact in patch["subject_scores"].items()
                }
            if "preferences" in patch:
                current.preferences = Preferences.model_validate(patch["preferences"])
        def after_save(profile, conn):
            if data.draft_revision:
                deleted = conn.execute("DELETE FROM hebei_drafts WHERE profile_id=? AND revision=?",
                                       (profile_id, data.draft_revision))
                if not deleted.rowcount:
                    raise WorkflowError("草稿已变化，请重新核对。", 409)
            memory_service.sync_from_profile(profile, conn)
        try:
            return store.edit_profile(
                profile_id, data.version, change,
                after=after_save,
            ).model_dump(mode="json")
        except ValidationError as error:
            raise WorkflowError("请核对档案字段格式、数值和来源后重试。", 422) from error

    @router.delete("/profiles/{profile_id}")
    async def delete_profile(profile_id: str, confirm: str = ""):
        if confirm != "yes":
            raise WorkflowError("删除档案需要明确确认（confirm=yes）。", 422)
        store.delete_profile(profile_id)
        return {"deleted": True}

    @router.post("/profiles/{profile_id}/backup")
    async def backup_profile(profile_id: str, request: Request):
        """把选定档案与其方案版本备份到用户选定位置（一次授权一个文件）。"""
        import os
        import tempfile
        from backend.agent.hebei.models import now_iso
        body = await request.json()
        path = body.get("path", "")
        if not path or not Path(path).parent.is_dir():
            raise WorkflowError("请选择有效的备份保存位置。", 422)
        profile = store.get_profile(profile_id)
        plans = store.list_plans(profile_id)
        payload = {
            "format_version": 2, "favorites":store.favorites(profile_id),
            "backup_at": now_iso(),
            "profile": profile.model_dump(mode="json"),
            "plans": [plan.model_dump(mode="json") for plan in plans],
            "reviews": [
                store.latest_review(plan.id, plan.current_version).model_dump(mode="json")
                for plan in plans
                if store.latest_review(plan.id, plan.current_version)
            ],
        }
        target = Path(path)
        if target.exists():
            raise WorkflowError("备份目标文件已存在，请更换文件名或明确覆盖。", 409)
        handle, temp_path = tempfile.mkstemp(dir=str(target.parent), suffix=".tmp")
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(payload, stream, ensure_ascii=False, indent=1)
            os.replace(temp_path, target)
        except BaseException:
            Path(temp_path).unlink(missing_ok=True)
            raise
        return {"path": str(target), "plans": len(plans)}

    @router.post("/profiles/{profile_id}/scorecard")
    async def scorecard(profile_id: str, request: Request):
        from backend.agent.ocr import MAX_UPLOAD_BYTES, read_scorecard
        store.get_profile(profile_id)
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
        notes: list[str] = []

        def change(current: Profile) -> None:
            for field, label in (("score", "总分"), ("rank", "位次")):
                matches = values.get(field, set())
                if len(matches) > 1:
                    notes.append(f"检测到多个可能的{label}，请手动确认。")
                    continue
                if not matches:
                    continue
                value = next(iter(matches))
                old = getattr(current, field)
                if old and old.confirmed and old.value != value:
                    notes.append(f"照片中的{label}与已确认值不同，请手动复核。")
                    continue
                setattr(current, field, Fact(value=value, source="OCR", confirmed=False))
                notes.append(f"已识别{label} {value}，请核对后确认。")

        profile = store.edit_profile(
            profile_id, store.get_profile(profile_id).version, change,
            after=memory_service.sync_from_profile,
        )
        missing = [label for key, label in (("score", "总分"), ("rank", "位次")) if len(values.get(key, ())) != 1]
        if missing:
            notes.append("请手动补充或确认" + "、".join(missing) + "。")
        return {"profile": profile.model_dump(mode="json"),
                "reply": "\n".join(notes) or "照片数据与已确认的成绩一致。"}

    # ---------- 候选 ----------

    @router.post("/candidates")
    async def candidates(query: CandidateQuery):
        profile = store.get_profile(query.profile_id)
        items = recommend.build_candidates(catalog, profile, query.batch, query.round)
        if query.eligibility:
            items = [item for item in items if item.eligibility == query.eligibility]
        if query.keyword:
            keyword = query.keyword.casefold()
            items = [
                item for item in items
                if keyword in item.plan.college.casefold() or keyword in item.plan.major.casefold()
                or keyword in item.plan.city.casefold()
            ]
        start = (query.page - 1) * query.page_size
        _, rank_basis = recommend.student_rank(catalog, profile)
        return {
            "total": len(items), "page": query.page, "page_size": query.page_size,
            "items": [item.model_dump(mode="json") for item in items[start:start + query.page_size]],
            "rank_basis": rank_basis,
        }

    # ---------- 方案 ----------

    @router.get("/profiles/{profile_id}/favorites")
    async def favorites(profile_id: str):
        return {"items": store.favorites(profile_id)}

    @router.put("/profiles/{profile_id}/favorites")
    async def favorite(profile_id: str, data: FavoriteInput):
        from .models import now_iso
        profile = store.get_profile(profile_id)
        if catalog.digest != data.snapshot_id:
            raise WorkflowError("快照变化，请重新查询候选。", 409)
        scope = [profile.year, profile.first_subject, data.batch, data.round, catalog.digest]
        match = next((c for c in recommend.build_candidates(catalog, profile, data.batch, data.round)
                      if c.plan.plan_id == data.plan_id), None)
        if not match:
            raise WorkflowError("此计划不在当前查询范围。", 422)
        key = json.dumps(scope, ensure_ascii=False, separators=(",", ":"))
        entry = dict(**data.model_dump(), key=key, updated_at=now_iso(), year=profile.year,
                     first_subject=profile.first_subject, candidate=match.model_dump(mode="json"),
                     profile_version=profile.version)
        return store.favorites(profile_id, (key, data.plan_id), entry)

    @router.delete("/profiles/{profile_id}/favorites")
    async def remove_favorite(profile_id: str, scope: str, plan_id: str):
        store.favorites(profile_id, (scope, plan_id), delete=True)
        return {"deleted": True}

    @router.post("/plans/manual", status_code=201)
    async def manual_plan(data: ManualPlan):
        import secrets
        from .planops import checked_items
        from .rules import RULES_VERSION
        profile = store.get_profile(data.profile_id)
        if data.profile_version != profile.version or data.snapshot_id != catalog.digest:
            raise WorkflowError("档案或快照已变更，请重选候选。", 409)
        items = checked_items(catalog, profile, data.batch, data.round, data.items, data.accept_pending)
        if len({i.plan_id for i in items}) != len(items):
            raise WorkflowError("候选重复，请移除重复项。",422)
        plan = Plan(id=secrets.token_urlsafe(16),profile_id=profile.id,batch=data.batch,
                    round=data.round, year=profile.year, first_subject=profile.first_subject,
                    name=f"{data.batch}{data.round}自选方案")
        plan.append_version(items, "手动选择", profile.version,catalog.digest,RULES_VERSION)
        store.save_new_plan(plan)
        return {"plan":plan.model_dump(mode="json")}

    @router.post("/profiles/{profile_id}/compare")
    async def compare_candidates(profile_id: str, selected: list[FavoriteInput]):
        if not 2 <= len(selected) <= 4 or len({x.plan_id for x in selected})!=len(selected):
            raise WorkflowError("请选择 2 至 4 个不同的专业。", 422)
        first = selected[0]
        if any((x.batch,x.round,x.snapshot_id)!=(first.batch,first.round,catalog.digest) for x in selected):
            raise WorkflowError("请选择同批次、轮次及当前快照的候选。", 422)
        profile = store.get_profile(profile_id)
        wanted = {x.plan_id for x in selected}
        choices = {c.plan.plan_id:c.model_dump(mode="json")
                   for c in recommend.build_candidates(catalog,profile,first.batch,first.round)
                   if c.plan.plan_id in wanted}
        if len(wanted)!=len(choices):
            raise WorkflowError("部分专业与当前科类或档案不符，请重新查询。", 409)
        return {"items":[choices[s.plan_id] for s in selected]}

    @router.post("/plans/preview")
    async def preview_plan(data: PlanCreate):
        profile = store.get_profile(data.profile_id)
        _, report = recommend.generate_plan(
            catalog, store, profile, batch=data.batch, round_name=data.round,
            name=data.name, target_count=data.target_count, mix=data.mix,
            include_pending=data.include_pending, preview=True,
        )
        return {"report": report}

    @router.post("/plans", status_code=201)
    async def create_plan(data: PlanCreate):
        profile = store.get_profile(data.profile_id)
        if ((data.profile_version is not None and data.profile_version != profile.version)
                or (data.snapshot_id is not None and data.snapshot_id != catalog.digest)):
            raise WorkflowError("档案或数据快照已变化，请重新预览。", 409)
        plan, report = recommend.generate_plan(
            catalog, store, profile, batch=data.batch, round_name=data.round,
            name=data.name, target_count=data.target_count, mix=data.mix,
            include_pending=data.include_pending,
        )
        return {"plan": plan.model_dump(mode="json"), "report": report}

    @router.get("/plans")
    async def list_plans(profile_id: str | None = None):
        return {"plans": [p.model_dump(mode="json") for p in store.list_plans(profile_id)]}

    @router.post("/plans/{plan_id}/explain")
    async def explain_item(plan_id: str, data: ExplainRequest):
        plan = store.get_plan(plan_id)
        profile = store.get_profile(plan.profile_id)
        if data.version != plan.current_version or data.row>len(plan.version().items):
            raise WorkflowError("方案已变化，请重新选择志愿并预览。",409)
        row = plan.version().items[data.row-1]
        candidates = recommend.build_candidates(catalog,profile,plan.batch,plan.round)
        selected = next((item for item in candidates if item.plan.plan_id==row.plan_id), None)
        if selected is None:
            raise WorkflowError("当前数据无法匹配该条，请先复核代号及档案。",422)
        existing = {i.plan_id for i in plan.version().items}
        peers = [c for c in candidates if c.plan.plan_id not in existing and c.eligibility!="禁报"]
        peers.sort(key=lambda c: (c.plan.major!=selected.plan.major, c.tier!=row.tier,
                                 c.plan.city!=selected.plan.city))
        return {"plan_id":plan.id, "version":plan.current_version, "row":data.row,
                "profile_version":profile.version,"snapshot_id":catalog.digest,
                "selected":selected.model_dump(mode="json"),"locked":row.locked,
                "alternatives":[c.model_dump(mode="json") for c in peers[:4]],
                "focus":"替换" if any(word in data.question for word in ("替换","相近","类似")) else "依据"}

    @router.get("/plans/{plan_id}/status")
    async def plan_status(plan_id: str):
        plan = store.get_plan(plan_id)
        report = store.latest_review(plan.id, plan.current_version)
        return {"status": review_mod.review_status(plan,store.get_profile(plan.profile_id),catalog,report),
                "review": report.model_dump(mode="json") if report else None}

    @router.get("/plans/{plan_id}")
    async def get_plan(plan_id: str):
        plan = store.get_plan(plan_id)
        report = store.latest_review(plan.id, plan.current_version)
        return {**plan.model_dump(mode="json"),
                "latest_review": report.model_dump(mode="json") if report else None,
                "review_status": review_mod.review_status(plan, store.get_profile(plan.profile_id), catalog, report)}

    @router.post("/plans/{plan_id}/items/resolve")
    async def resolve_items(plan_id: str, data: ReviewRequest):
        plan = store.get_plan(plan_id)
        items = plan.version(data.version).items
        wanted = {i.plan_id for i in items}
        records = {r.plan_id: r for r in catalog.require_bundle().plans if r.plan_id in wanted}
        return {"items": [
            dict(plan_id=i.plan_id, college_code=i.college_code, major_code=i.major_code, missing=r is None,
                 college=r.college if r else "", major=r.major if r else "")
            for i in items for r in [records.get(i.plan_id)]
        ]}

    @router.delete("/plans/{plan_id}")
    async def delete_plan(plan_id: str):
        store.delete_plan(plan_id)
        return {"deleted": True}

    @router.post("/plans/{plan_id}/changes")
    async def plan_changes(plan_id: str, data: PlanChanges):
        plan = store.get_plan(plan_id)
        profile = store.get_profile(plan.profile_id)
        version = plan.version()
        if ((data.profile_version is not None and data.profile_version!=profile.version) or
                (data.snapshot_id is not None and data.snapshot_id!=catalog.digest)):
            raise WorkflowError("档案或快照已变化，请重新预览。",409)
        if data.expected_version != plan.current_version:
            raise WorkflowError("方案已更新，请刷新后重新预览。", 409)
        new_items, summary = checked_changes(catalog, profile, plan, data.actions, data.confirm)
        diff = diff_items(version.items, new_items)
        if data.preview_only or (needs_confirmation(data.actions) and not data.confirm):
            return {"needs_confirmation": True, "preview": diff, "summary": summary}

        def change(current: Plan) -> None:
            current.append_version(new_items, summary, profile.version, catalog.digest,
                                   version.rules_version)
        updated = store.edit_plan(plan_id, data.expected_version, change)
        return {"plan": updated.model_dump(mode="json"), "diff": diff, "summary": summary}

    @router.post("/plans/{plan_id}/restore")
    async def plan_restore(plan_id: str, data: PlanRestore):
        plan = store.get_plan(plan_id)
        profile = store.get_profile(plan.profile_id)
        if (data.expected_version != plan.current_version
                or data.profile_version is not None and data.profile_version != profile.version
                or data.snapshot_id is not None and data.snapshot_id != catalog.digest):
            raise WorkflowError("档案、方案或快照已更新，请重新预览。", 409)
        items, summary = restore_version(plan, data.target_version)
        existing = {item.plan_id for item in plan.version().items}
        added = [item for item in items if item.plan_id not in existing]
        if added:
            from .planops import checked_items
            if profile.year != plan.year or profile.first_subject != plan.first_subject:
                raise WorkflowError("档案与目标方案的年份或科类不符。", 422)
            checked_items(catalog, profile, plan.batch, plan.round, added, accept_pending=True)
            summary += " 恢复的待核验项目仅用于讨论，请重新审核。"
        diff = diff_items(plan.version().items, items)
        for pos, old in enumerate(plan.version().items):
            if old.locked and (pos >= len(items) or items[pos].plan_id != old.plan_id or not items[pos].locked):
                raise WorkflowError(f"第 {pos+1} 位已锁定，请先解锁。", 422)
        if not data.confirm:
            return {"needs_confirmation": True, "preview": diff, "summary": summary}

        def change(current: Plan) -> None:
            current.append_version(items, summary, profile.version, catalog.digest,
                                   current.version().rules_version)
        updated = store.edit_plan(plan_id, data.expected_version, change)
        return {"plan": updated.model_dump(mode="json"), "diff": diff, "summary": summary}

    @router.post("/plans/compare")
    async def plans_compare(data: PlanCompare):
        a = store.get_plan(data.a["plan_id"])
        b = store.get_plan(data.b["plan_id"])
        va = a.version(data.a.get("version"))
        vb = b.version(data.b.get("version"))
        review_a = store.latest_review(a.id, va.version)
        review_b = store.latest_review(b.id, vb.version)
        return {
            "diff": diff_items(va.items, vb.items),
            "a_name": a.name, "b_name": b.name,
            "a_version": va.version, "b_version": vb.version,
            "review_diff": {
                "a": {"blocked": review_a.count("阻断"), "pending": review_a.count("待核验")} if review_a else None,
                "b": {"blocked": review_b.count("阻断"), "pending": review_b.count("待核验")} if review_b else None,
            },
        }

    @router.post("/plans/{plan_id}/copy")
    async def plan_copy(plan_id: str, data: PlanCopy):
        import secrets
        plan = store.get_plan(plan_id)
        profile = store.get_profile(plan.profile_id)
        version = plan.version()
        items = [item.model_copy(deep=True) for item in version.items]
        if data.sort_by:
            items, _ = apply_changes(catalog, items, [ChangeAction(op="sort", by=data.sort_by)])
        copied = Plan(
            id=secrets.token_urlsafe(16), profile_id=plan.profile_id,
            name=data.name or f"{plan.name}副本", batch=plan.batch, round=plan.round,
            year=plan.year, first_subject=plan.first_subject,
        )
        copied.append_version(items, f"复制自 {plan.name} 版本 {version.version}",
                              profile.version, catalog.digest, version.rules_version)
        store.save_new_plan(copied)
        return {"plan": copied.model_dump(mode="json")}

    # ---------- 审核 ----------

    @router.post("/plans/{plan_id}/review")
    async def plan_review(plan_id: str, data: ReviewRequest):
        plan = store.get_plan(plan_id)
        profile = store.get_profile(plan.profile_id)
        report = review_mod.review_plan(catalog, store, profile, plan, data.version)
        return report.model_dump(mode="json")

    @router.get("/reviews/{review_id}")
    async def get_review(review_id: str):
        return store.get_review(review_id).model_dump(mode="json")

    # ---------- 浏览器任务 ----------

    @router.post("/tasks", status_code=201)
    async def create_task(data: TaskCreate):
        plan = store.get_plan(data.plan_id)
        version = data.version or plan.current_version
        report = store.get_review(data.review_id)
        if report.plan_id != plan.id or report.plan_version != version:
            raise WorkflowError("审核记录与方案版本不匹配，请重新审核。")
        if report.snapshot_id != catalog.digest:
            raise WorkflowError("招生快照已更新，旧审核失效，请重新审核。")
        task = task_service.create_task(plan, version, data.review_id, data.mode)
        return task.model_dump(mode="json")

    @router.get("/tasks")
    async def list_tasks(profile_id: str | None = None):
        return {"tasks": [t.model_dump(mode="json") for t in store.list_tasks(profile_id)]}

    @router.get("/tasks/{task_id}")
    async def get_task(task_id: str):
        return store.get_task(task_id).model_dump(mode="json")

    @router.post("/tasks/{task_id}/authorize")
    async def authorize_task(task_id: str, data: TaskAuthorize):
        task = await task_service.authorize(task_id, data.plan_version, data.review_id)
        return {"task": task.model_dump(mode="json")}

    @router.post("/tasks/{task_id}/pause")
    async def pause_task(task_id: str):
        return {"task": (await task_service.pause(task_id)).model_dump(mode="json")}

    @router.post("/tasks/{task_id}/resume")
    async def resume_task(task_id: str):
        return {"task": (await task_service.resume(task_id)).model_dump(mode="json")}

    @router.post("/tasks/{task_id}/stop")
    async def stop_task(task_id: str):
        return {"task": (await task_service.stop(task_id)).model_dump(mode="json")}

    @router.post("/tasks/{task_id}/confirm-submit")
    async def confirm_submit(task_id: str):
        task = await task_service.confirm_submit(task_id)
        return {"task": task.model_dump(mode="json")}

    @router.get("/tasks/{task_id}/events")
    async def task_events(task_id: str, request: Request):
        store.get_task(task_id)
        try:
            last_id = int(request.headers.get("Last-Event-ID", "0"))
        except ValueError:
            last_id = 0

        async def stream():
            cursor = max(last_id, 0)
            while not await request.is_disconnected():
                for event_id, payload in store.task_events_after(task_id, cursor):
                    cursor = event_id
                    yield f"id: {event_id}\ndata: {payload}\n\n"
                yield ": keep-alive\n\n"
                await asyncio.sleep(0.75)

        return StreamingResponse(stream(), media_type="text/event-stream", headers={
            "Cache-Control": "no-cache", "X-Accel-Buffering": "no",
        })

    # ---------- 模拟站数据端点 ----------

    @router.get("/mock/{task_id}/config")
    async def mock_config(task_id: str):
        return task_service.mock_config(task_id)

    @router.post("/mock/{task_id}/submit")
    async def mock_submit(task_id: str, data: MockSubmission):
        return task_service.accept_submission(task_id, data.authorization, data.rows)

    @router.get("/mock/{task_id}/receipt")
    async def mock_receipt(task_id: str):
        return store.get_task(task_id).receipt

    # ---------- 导出 ----------

    @router.post("/exports/preview")
    async def export_preview(data: ExportPreview):
        from backend.agent.hebei import export as export_mod
        plan = store.get_plan(data.plan_id)
        if data.format == "both":
            previews = [
                export_mod.preview_export(store, catalog, plan, data.version, fmt, data.anonymized, data.hide_scores, data.draft)
                for fmt in ("xlsx", "pdf")
            ]
            return {"previews": previews}
        return export_mod.preview_export(store, catalog, plan, data.version, data.format, data.anonymized, data.hide_scores, data.draft)

    @router.post("/exports")
    async def export_write(data: ExportWrite):
        from backend.agent.hebei import export as export_mod
        try:
            result = export_mod.write_export(store, catalog, data.request_id, data.path, data.overwrite)
        except WorkflowError as error:
            if getattr(error, "needs_overwrite", False):
                return JSONResponse({"detail": str(error), "needs_overwrite": True}, status_code=409)
            raise
        return result

    @router.get("/exports/{request_id}/download")
    async def export_download(request_id: str):
        from backend.agent.hebei import export as export_mod
        record = store.get_export(request_id)
        export_mod.validate_preview(store, catalog, record)
        if record.path and Path(record.path).is_file():
            return FileResponse(record.path, filename=Path(record.path).name)
        directory = tempfile.mkdtemp(prefix="hebei-export-")
        target = str(Path(directory) / f"{record.plan_id}-v{record.plan_version}.{record.format}")
        result = export_mod.write_export(store, catalog, request_id, target, overwrite=True)
        path = result["paths"][0] if isinstance(result, dict) and result.get("paths") else target
        return FileResponse(path, filename=Path(path).name)

    # ---------- 模型设置 ----------

    @router.get("/settings/model")
    async def get_model_settings():
        return settings_service.read().model_dump(mode="json")

    @router.put("/settings/model")
    async def put_model_settings(data: ModelSettingsUpdate):
        return settings_service.save(
            provider=data.provider, base_url=data.base_url, model=data.model,
            api_key=data.api_key, enabled=data.enabled,
            send_minimal_context=data.send_minimal_context,
        ).model_dump(mode="json")

    @router.delete("/settings/model")
    async def delete_model_settings():
        return settings_service.clear().model_dump(mode="json")

    @router.post("/settings/model/test")
    async def test_model_settings():
        return await settings_service.test()

    # ---------- 服务商连接（记忆与模型管理实施方案 第四节） ----------

    @router.get("/providers")
    async def list_providers():
        return provider_service.list_providers()

    @router.post("/providers", status_code=201)
    async def create_provider(data: ProviderInput):
        return provider_service.create(data)

    @router.put("/providers/{provider_id}")
    async def update_provider(provider_id: str, data: ProviderInput):
        return provider_service.update(provider_id, data)

    @router.delete("/providers/{provider_id}")
    async def delete_provider(provider_id: str):
        return provider_service.delete(provider_id)

    @router.post("/providers/{provider_id}/discover")
    async def discover_models(provider_id: str):
        return await provider_service.discover(provider_id)

    @router.post("/providers/{provider_id}/test")
    async def test_provider_models(provider_id: str, data: ProviderTest):
        return await provider_service.test_models(provider_id, data.model_ids)

    @router.get("/models")
    async def model_catalog():
        return {"models": provider_service.catalog()}

    # ---------- 记忆 ----------

    @router.get("/memories/settings")
    async def get_memory_settings():
        return memory_service.settings()

    @router.put("/memories/settings")
    async def put_memory_settings(data: MemorySettingsUpdate):
        return memory_service.save_settings(data.memory_learning_enabled)

    @router.get("/memories")
    async def list_memories(profile_id: str | None = None, q: str = ""):
        return memory_service.list_memories(profile_id=profile_id, q=q)

    @router.post("/memories", status_code=201)
    async def create_memory(data: MemoryCreate):
        try:
            return {"memory": memory_service.create(data)}
        except WorkflowError as error:
            if getattr(error, "needs_confirmation", False):
                return JSONResponse({
                    "detail": str(error), "needs_confirmation": True,
                    "summary": error.summary,
                    "existing_memory_id": error.existing_memory_id,
                }, status_code=409)
            raise

    @router.put("/memories/{memory_id}")
    async def update_memory(memory_id: str, data: MemoryUpdate):
        return {"memory": memory_service.update(memory_id, data)}

    @router.delete("/memories/{memory_id}")
    async def delete_memory(memory_id: str):
        memory_service.delete(memory_id)
        return {"deleted": True}

    @router.post("/memories/{memory_id}/confirm")
    async def confirm_memory(memory_id: str, data: MemoryConfirm):
        return {"memory": memory_service.confirm(memory_id, data.action)}

    @router.get("/memories/{memory_id}/audit")
    async def memory_audit(memory_id: str):
        return {"events": memory_service.audit(memory_id)}

    # ---------- 对话 ----------

    @router.post("/chat")
    async def chat(data: ChatMessage):
        message = data.message.strip()
        if not message:
            raise WorkflowError("请输入想补充的内容。", 422)
        runner = conversation.build_llm_runner(
            settings_service, provider_service=provider_service,
            model_id=data.model_id, memory_service=memory_service,
        )
        result = await conversation.handle_chat(
            store, catalog, profile_id=data.profile_id, plan_id=data.plan_id,
            message=message, llm_runner=runner,
            context_batch=data.batch, context_round=data.round,
            memory_service=memory_service,
        )
        # 自动学习：模型回复后追加一次提取调用；失败静默，不影响主回复。
        try:
            await learning.extract_candidates(
                store, memory_service, settings_service, provider_service,
                profile_id=data.profile_id, user_text=message,
                reply_text=result.reply, model_id=data.model_id,
            )
        except Exception:
            pass
        return result.model_dump(mode="json")

    return router


def build_mock_router(store: HebeiStore, task_service) -> APIRouter:
    """模拟站页面调用的独立前缀（与契约 /api/hebei-mock/* 一致）。"""
    router = APIRouter(prefix="/api/hebei-mock")

    @router.get("/{task_id}/config")
    async def mock_config(task_id: str):
        return task_service.mock_config(task_id)

    @router.post("/{task_id}/submit")
    async def mock_submit(task_id: str, data: MockSubmission):
        return task_service.accept_submission(task_id, data.authorization, data.rows)

    @router.get("/{task_id}/receipt")
    async def mock_receipt(task_id: str):
        receipt = store.get_task(task_id).receipt
        return receipt.model_dump(mode="json") if receipt else None

    return router
