# -*- coding: utf-8 -*-
"""记忆子系统测试：迁移种子/唯一活跃槽/取代链/protected/确认拒绝/投影双入口/
档案版本 bump/审计/自动学习 pending 不自动生效/脱敏/检索。

模型调用全部 monkeypatch 模拟，不访问外网；keyring 用内存后端隔离。
"""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.agent.hebei import conversation, learning
from backend.agent.hebei import providers as prov_mod
from backend.agent.hebei import recommend, review as review_mod
from backend.agent.hebei.api import build_hebei_router
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.memories import (
    MemoryCreate, MemoryService, MemoryUpdate, migrate_from_profiles, redact_sensitive,
)
from backend.agent.hebei.models import Fact, Profile, WorkflowError
from backend.agent.hebei.settings import SettingsService
from backend.agent.hebei.store import HebeiStore
from tests.test_hebei_core import make_bundle


class FakeKeyring:
    def __init__(self):
        self.items = {}

    def set_password(self, service, user, value):
        self.items[(service, user)] = value

    def get_password(self, service, user):
        return self.items.get((service, user))

    def delete_password(self, service, user):
        self.items.pop((service, user), None)


def make_client(store: HebeiStore, catalog: HebeiCatalog) -> TestClient:
    app = FastAPI()

    @app.exception_handler(WorkflowError)
    async def workflow_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=error.status_code)

    app.include_router(build_hebei_router(
        store, catalog, SettingsService(store), None))
    return TestClient(app)


def fill_profile(current: Profile) -> None:
    current.first_subject = "物理"
    current.electives = ["化学", "生物"]
    current.score = Fact(value=600, source="考生确认", confirmed=True)
    current.rank = Fact(value=10000, source="考生确认", confirmed=True)


class MemoryCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HebeiStore(str(Path(self.directory.name) / "test.sqlite"))
        self.store.setup()
        self.catalog = HebeiCatalog(self.store)
        self.bundle = make_bundle()
        self.store.install_snapshot(self.bundle, "digest-test")
        self.catalog.bundle, self.catalog.digest = self.bundle, "digest-test"
        self.memories = MemoryService(self.store)
        self.profile = self.store.create_profile("考生A")
        self.profile = self.store.edit_profile(
            self.profile.id, 0, fill_profile,
            after=self.memories.sync_from_profile)
        self.keyring = FakeKeyring()
        service_name = prov_mod.KEYRING_SERVICE
        patchers = [
            mock.patch.object(prov_mod, "store_key",
                              lambda pid, k: self.keyring.set_password(service_name, pid, k)),
            mock.patch.object(prov_mod, "load_key",
                              lambda pid: self.keyring.get_password(service_name, pid) or ""),
            mock.patch.object(prov_mod, "delete_key",
                              lambda pid: self.keyring.delete_password(service_name, pid)),
        ]
        for patcher in patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def active(self, key: str) -> dict:
        return next(m for m in self.memories.list_active(self.profile.id)
                    if m["memory_key"] == key)

    def add_provider(self, provider_id="deepseek", models=("deepseek-chat",)):
        return prov_mod.ProviderService(self.store).create(prov_mod.ProviderInput(
            id=provider_id, name="DeepSeek", template="deepseek",
            base_url="https://api.deepseek.com", api_key="sk-test-1234567890abcd",
            models=[{"id": mid} for mid in models]))


class MigrationTests(unittest.TestCase):
    def test_seed_preserves_source_and_version(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = HebeiStore(str(Path(directory.name) / "mig.sqlite"))
        store.setup()
        profile = store.create_profile("旧考生")

        def fill(current: Profile) -> None:
            current.first_subject = "历史"
            current.score = Fact(value=580, source="考生确认", confirmed=True)
            current.rank = Fact(value=20000, source="OCR", confirmed=False)
            current.preferences.interests = ["医学"]
        profile = store.edit_profile(profile.id, 0, fill)  # 旧路径：无记忆同步
        with store.connection() as connection:
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM hebei_memories").fetchone()[0], 0)
        seeded = migrate_from_profiles(store)
        self.assertGreater(seeded, 0)
        memories = MemoryService(store)
        rank = next(m for m in memories.list_active(profile.id)
                    if m["memory_key"] == "fact.rank")
        self.assertEqual(rank["source"], "OCR")
        self.assertFalse(rank["confirmed"])
        score = next(m for m in memories.list_active(profile.id)
                     if m["memory_key"] == "fact.score")
        self.assertEqual(score["source"], "考生确认")
        self.assertTrue(score["confirmed"])
        self.assertEqual(score["value"]["value"], 580)
        interests = next(m for m in memories.list_active(profile.id)
                         if m["memory_key"] == "preference.interests")
        self.assertEqual(interests["value"], ["医学"])
        # 迁移不 bump 档案版本；备份文件存在
        self.assertEqual(store.get_profile(profile.id).version, profile.version)
        self.assertTrue(Path(store.path + ".pre-memory.bak").is_file())
        # 再次 setup 不重复迁移
        before = len(memories.list_active(profile.id))
        store.setup()
        self.assertEqual(len(MemoryService(store).list_active(profile.id)), before)
        events = memories.audit(rank["id"])
        self.assertEqual(events[0]["event"], "migrate")
        self.assertEqual(events[0]["actor"], "系统")

    def test_delete_all_memories_no_reseed(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = HebeiStore(str(Path(directory.name) / "mig2.sqlite"))
        store.setup()
        profile = store.create_profile("旧考生")
        store.edit_profile(profile.id, 0, fill_profile)
        migrate_from_profiles(store)
        memories = MemoryService(store)
        for memory in memories.list_active(profile.id):
            memories.delete(memory["id"])
        store.setup()  # 已迁移标记防止重新种子
        self.assertEqual(len(MemoryService(store).list_memories(
            profile_id=profile.id)["memories"]), 0)


class SlotTests(MemoryCase):
    def test_unique_active_slot_conflict_409(self):
        self.memories.create(MemoryCreate(
            profile_id=self.profile.id, kind="fact", memory_key="fact.language",
            label="外语语种", value={"value": "英语", "source": "考生确认", "confirmed": True}))
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="fact", memory_key="fact.language",
                label="外语语种", value={"value": "日语", "source": "对话录入", "confirmed": True}))
        self.assertEqual(ctx.exception.status_code, 409)
        self.assertIn("编辑", str(ctx.exception))
        self.assertTrue(ctx.exception.needs_confirmation)
        # confirm=true → 取代链
        replacement = self.memories.create(MemoryCreate(
            profile_id=self.profile.id, kind="fact", memory_key="fact.language",
            label="外语语种", value={"value": "日语", "source": "对话录入", "confirmed": True},
            confirm=True))
        olds = [m for m in self.memories.list_memories(profile_id=self.profile.id)["memories"]
                if m["memory_key"] == "fact.language" and m["status"] == "superseded"]
        self.assertEqual(len(olds), 1)
        self.assertEqual(olds[0]["superseded_by"], replacement["id"])
        self.assertEqual(self.store.get_profile(self.profile.id).language.value, "日语")

    def test_concurrent_same_slot_create_conflict(self):
        import threading
        barrier = threading.Barrier(2, timeout=15)
        results = []
        lock = threading.Lock()

        def worker():
            barrier.wait()
            try:
                self.memories.create(MemoryCreate(
                    profile_id=self.profile.id, kind="fact", memory_key="fact.language",
                    label="外语语种",
                    value={"value": "英语", "source": "考生确认", "confirmed": True}))
                with lock:
                    results.append("ok")
            except WorkflowError as error:
                with lock:
                    results.append(error.status_code)

        threads = [threading.Thread(target=worker) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        self.assertEqual(sorted(results, key=str), [409, "ok"])
        actives = [m for m in self.memories.list_active(self.profile.id)
                   if m["memory_key"] == "fact.language"]
        self.assertEqual(len(actives), 1)  # 部分唯一索引兜底：仅一个活跃槽

    def test_supersede_chain_and_version_bump(self):
        slot = self.active("fact.score")
        version0 = self.store.get_profile(self.profile.id).version
        updated = self.memories.update(slot["id"], MemoryUpdate(
            value={"value": 628, "source": "考生确认", "confirmed": True}))
        old = self.memories.get(slot["id"])
        self.assertEqual(old["status"], "superseded")
        self.assertEqual(old["superseded_by"], updated["id"])
        self.assertEqual(updated["status"], "active")
        profile = self.store.get_profile(self.profile.id)
        self.assertEqual(profile.score.value, 628)
        self.assertEqual(profile.version, version0 + 1)
        events = self.memories.audit(slot["id"])
        self.assertIn("superseded", [e["event"] for e in events])
        # 取代后的旧槽不可再编辑
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.update(slot["id"], MemoryUpdate(label="改"))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_note_in_place_no_bump(self):
        version0 = self.store.get_profile(self.profile.id).version
        note = self.memories.create(MemoryCreate(
            profile_id=self.profile.id, kind="note", label="备考笔记",
            value="周末整理错题本"))
        self.assertIsNone(note["memory_key"])
        updated = self.memories.update(note["id"], MemoryUpdate(
            value="周末整理错题本，周日休息", label="备考笔记改"))
        self.assertEqual(updated["id"], note["id"])  # 原地编辑
        self.assertEqual(self.store.get_profile(self.profile.id).version, version0)
        self.memories.delete(note["id"])
        self.assertEqual(self.store.get_profile(self.profile.id).version, version0)
        self.assertEqual(self.memories.get(note["id"])["status"], "deleted")

    def test_note_requires_text_and_no_key(self):
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="note", label="x", value={"a": 1}))
        self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="note", memory_key="fact.score",
                label="x", value="文本"))
        self.assertEqual(ctx.exception.status_code, 422)

    def test_invalid_slot_value_422(self):
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="fact", memory_key="fact.first_subject",
                label="首选科目", value="化学"))
        self.assertEqual(ctx.exception.status_code, 422)
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="fact", memory_key="fact.unknown",
                label="x", value=1))
        self.assertEqual(ctx.exception.status_code, 422)

    def test_delete_typed_removes_projection_and_reindexes(self):
        for index, city in enumerate((["石家庄"], ["唐山"])):
            self.memories.create(MemoryCreate(
                profile_id=self.profile.id, kind="preference",
                memory_key=f"preference.hard.{index}", label=f"硬条件{index + 1}",
                value={"field": "city", "op": "in", "value": city, "label": f"城市{index}"}))
        profile = self.store.get_profile(self.profile.id)
        self.assertEqual(len(profile.preferences.hard), 2)
        first = self.active("preference.hard.0")
        version0 = profile.version
        self.memories.delete(first["id"])
        profile = self.store.get_profile(self.profile.id)
        self.assertEqual(len(profile.preferences.hard), 1)
        self.assertEqual(profile.preferences.hard[0].value, ["唐山"])
        self.assertEqual(profile.version, version0 + 1)
        # 剩余槽键顺延为 hard.0
        remaining = self.active("preference.hard.0")
        self.assertEqual(remaining["value"]["value"], ["唐山"])
        events = self.memories.audit(remaining["id"])
        self.assertIn("reindex", [e["event"] for e in events])


class ProtectedAndConfirmTests(MemoryCase):
    def test_protected_blocks_learning(self):
        slot = self.active("fact.score")
        self.memories.update(slot["id"], MemoryUpdate(protected=True))
        self.assertTrue(self.active("fact.score")["protected"])
        result = self.memories.add_pending(
            profile_id=self.profile.id, kind="fact", memory_key="fact.score",
            label="总分", value={"value": 700, "source": "对话录入", "confirmed": False},
            reason="模型提取")
        self.assertIsNone(result)
        pending = [m for m in self.memories.list_memories(profile_id=self.profile.id)["memories"]
                   if m["status"] == "pending"]
        self.assertEqual(pending, [])

    def test_confirm_supersedes_active(self):
        old = self.active("fact.rank")
        candidate = self.memories.add_pending(
            profile_id=self.profile.id, kind="fact", memory_key="fact.rank",
            label="位次", value={"value": 9000, "source": "对话录入", "confirmed": False},
            reason="用户说位次约九千")
        self.assertEqual(candidate["status"], "pending")
        self.assertEqual(candidate["source"], "模型提取")
        self.assertFalse(candidate["confirmed"])
        # pending 不自动生效
        self.assertEqual(self.store.get_profile(self.profile.id).rank.value, 10000)
        version0 = self.store.get_profile(self.profile.id).version
        confirmed = self.memories.confirm(candidate["id"], "confirm")
        self.assertEqual(confirmed["status"], "active")
        self.assertTrue(confirmed["confirmed"])
        self.assertEqual(self.memories.get(old["id"])["status"], "superseded")
        self.assertEqual(self.memories.get(old["id"])["superseded_by"], candidate["id"])
        profile = self.store.get_profile(self.profile.id)
        self.assertEqual(profile.rank.value, 9000)
        self.assertEqual(profile.version, version0 + 1)
        events = self.memories.audit(candidate["id"])
        self.assertIn("confirm", [e["event"] for e in events])
        self.assertEqual(events[-1]["actor"], "用户")

    def test_reject_leaves_active_untouched(self):
        old = self.active("fact.rank")
        candidate = self.memories.add_pending(
            profile_id=self.profile.id, kind="fact", memory_key="fact.rank",
            label="位次", value={"value": 9000, "source": "对话录入", "confirmed": False},
            reason="候选")
        version0 = self.store.get_profile(self.profile.id).version
        rejected = self.memories.confirm(candidate["id"], "reject")
        self.assertEqual(rejected["status"], "deleted")
        self.assertEqual(self.memories.get(old["id"])["status"], "active")
        self.assertEqual(self.store.get_profile(self.profile.id).rank.value, 10000)
        self.assertEqual(self.store.get_profile(self.profile.id).version, version0)
        events = self.memories.audit(candidate["id"])
        self.assertEqual(events[-1]["event"], "reject")
        # 拒绝后无活跃残留
        actives = [m for m in self.memories.list_active(self.profile.id)
                   if m["memory_key"] == "fact.rank"]
        self.assertEqual(len(actives), 1)

    def test_confirm_requires_pending(self):
        slot = self.active("fact.score")
        with self.assertRaises(WorkflowError) as ctx:
            self.memories.confirm(slot["id"], "confirm")
        self.assertEqual(ctx.exception.status_code, 409)


class ProjectionTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.client = make_client(self.store, self.catalog)

    def test_dual_entry_consistency(self):
        # 入口一：档案 PUT → 记忆槽同步（取代链保留历史）
        old_slot = self.active("fact.score")
        response = self.client.put(f"/api/hebei/profiles/{self.profile.id}", json={
            "version": self.store.get_profile(self.profile.id).version,
            "patch": {"score": {"value": 620, "source": "对话录入", "confirmed": True}}})
        self.assertEqual(response.status_code, 200)
        new_slot = self.active("fact.score")
        self.assertNotEqual(new_slot["id"], old_slot["id"])
        self.assertEqual(new_slot["value"]["value"], 620)
        self.assertEqual(self.memories.get(old_slot["id"])["status"], "superseded")
        # 入口二：记忆 PUT → 档案投影 + 版本 bump
        version0 = response.json()["version"]
        response = self.client.put(f"/api/hebei/memories/{new_slot['id']}", json={
            "value": {"value": 640, "source": "考生确认", "confirmed": True}})
        self.assertEqual(response.status_code, 200)
        profile = self.client.get(f"/api/hebei/profiles/{self.profile.id}").json()
        self.assertEqual(profile["score"]["value"], 640)
        self.assertEqual(profile["version"], version0 + 1)

    def test_memory_edit_invalidates_old_review(self):
        plan, _ = recommend.generate_plan(
            self.catalog, self.store, self.profile, batch="本科批", target_count=3)
        report = review_mod.review_plan(self.catalog, self.store, self.profile, plan)
        self.assertEqual(report.profile_version, self.profile.version)
        slot = self.active("fact.score")
        self.memories.update(slot["id"], MemoryUpdate(
            value={"value": 650, "source": "考生确认", "confirmed": True}))
        profile = self.store.get_profile(self.profile.id)
        self.assertGreater(profile.version, report.profile_version)  # 旧审核绑定失效

    def test_profile_version_conflict_still_409(self):
        response = self.client.put(f"/api/hebei/profiles/{self.profile.id}", json={
            "version": 99, "patch": {"label": "改"}})
        self.assertEqual(response.status_code, 409)

    def test_chat_update_profile_syncs_memories(self):
        result = asyncio.run(conversation.handle_chat(
            self.store, self.catalog, profile_id=self.profile.id, plan_id=None,
            message="我考了628，位次12345", memory_service=self.memories))
        self.assertEqual(result.memory_trace["response_source"], "local")
        slot = self.active("fact.score")
        self.assertEqual(slot["value"]["value"], 628)
        self.assertEqual(slot["source"], "对话录入")


class AuditApiTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.client = make_client(self.store, self.catalog)

    def test_audit_endpoint_and_actors(self):
        created = self.client.post("/api/hebei/memories", json={
            "profile_id": self.profile.id, "kind": "note", "label": "笔记",
            "value": "目标院校：河北工业大学"})
        self.assertEqual(created.status_code, 201)
        memory_id = created.json()["memory"]["id"]
        self.client.put(f"/api/hebei/memories/{memory_id}", json={"value": "改：目标专业计算机"})
        self.client.delete(f"/api/hebei/memories/{memory_id}")
        events = self.client.get(f"/api/hebei/memories/{memory_id}/audit").json()["events"]
        self.assertEqual([e["event"] for e in events], ["create", "update", "delete"])
        self.assertTrue(all(e["actor"] == "用户" for e in events))
        self.assertTrue(all(e["created_at"] for e in events))

    def test_create_conflict_two_step(self):
        payload = {"profile_id": self.profile.id, "kind": "fact",
                   "memory_key": "fact.language", "label": "外语语种",
                   "value": {"value": "英语", "source": "考生确认", "confirmed": True}}
        self.assertEqual(self.client.post("/api/hebei/memories", json=payload).status_code, 201)
        conflict = self.client.post("/api/hebei/memories", json={
            **payload, "value": {"value": "日语", "source": "对话录入", "confirmed": True}})
        self.assertEqual(conflict.status_code, 409)
        body = conflict.json()
        self.assertTrue(body["needs_confirmation"])
        self.assertIn("编辑", body["detail"])
        self.assertIn("existing_memory_id", body)
        retried = self.client.post("/api/hebei/memories", json={
            **payload, "confirm": True,
            "value": {"value": "日语", "source": "对话录入", "confirmed": True}})
        self.assertEqual(retried.status_code, 201)
        self.assertEqual(self.store.get_profile(self.profile.id).language.value, "日语")

    def test_list_groups_and_pending_count(self):
        self.memories.add_pending(
            profile_id=self.profile.id, kind="preference",
            memory_key="preference.career", label="职业意向", value="医生", reason="想学医")
        body = self.client.get(
            f"/api/hebei/memories?profile_id={self.profile.id}").json()
        self.assertEqual(body["pending_count"], 1)
        self.assertEqual(body["groups"][0]["profile_id"], self.profile.id)
        self.assertEqual(body["groups"][0]["pending_count"], 1)
        statuses = {m["status"] for m in body["memories"]}
        self.assertIn("pending", statuses)
        self.assertNotIn("deleted", statuses)

    def test_settings_endpoints(self):
        self.assertEqual(self.client.get("/api/hebei/memories/settings").json(),
                         {"memory_learning_enabled": True})
        response = self.client.put("/api/hebei/memories/settings",
                                   json={"memory_learning_enabled": False})
        self.assertEqual(response.json(), {"memory_learning_enabled": False})
        self.assertEqual(self.client.get("/api/hebei/memories/settings").json(),
                         {"memory_learning_enabled": False})
        # 模型设置与记忆开关同库互不覆盖
        settings = SettingsService(self.store)
        settings.save(provider="openai-compat", base_url="https://api.example.com/v1",
                      model="m", api_key=None, enabled=False, send_minimal_context=True)
        self.assertFalse(self.client.get("/api/hebei/memories/settings").json()[
            "memory_learning_enabled"])


class SearchTests(MemoryCase):
    def test_fts_and_like_fallback(self):
        note = self.memories.create(MemoryCreate(
            profile_id=self.profile.id, kind="note", label="兴趣笔记",
            value="喜欢计算机与人工智能"))
        found = self.memories.list_memories(profile_id=self.profile.id, q="计算机")
        self.assertIn(note["id"], [m["id"] for m in found["memories"]])
        self.assertTrue(self.memories.fts)
        self.memories.fts = False  # 强制降级 LIKE
        found = self.memories.list_memories(profile_id=self.profile.id, q="计算机")
        self.assertIn(note["id"], [m["id"] for m in found["memories"]])
        found = self.memories.list_memories(profile_id=self.profile.id, q="不存在的词")
        self.assertEqual(found["memories"], [])


class LearningTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.add_provider()
        self.providers = prov_mod.ProviderService(self.store)
        self.settings = SettingsService(self.store)

    def extract(self, user_text="我想学医", reply_text="已记录。", model_id="deepseek/deepseek-chat"):
        return asyncio.run(learning.extract_candidates(
            self.store, self.memories, self.settings, self.providers,
            profile_id=self.profile.id, user_text=user_text, reply_text=reply_text,
            model_id=model_id))

    def test_candidates_stay_pending(self):
        candidates = [
            {"kind": "preference", "memory_key": "preference.interests",
             "label": "兴趣方向", "value": ["医学"], "reason": "用户说想学医"},
            {"kind": "fact", "memory_key": "fact.score",
             "label": "总分", "value": {"value": 620, "source": "对话录入", "confirmed": False},
             "reason": "用户提到分数"},
            {"kind": "note", "memory_key": None, "label": "备注",
             "value": "想学医", "reason": "明确志向"},
            {"kind": "note", "memory_key": None, "label": "无理由笔记",
             "value": "不应出现"},  # note 缺 reason → 跳过
        ]

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            return {"ok": True, "reply": json.dumps(candidates, ensure_ascii=False)}
        version0 = self.store.get_profile(self.profile.id).version
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            created = self.extract()
        self.assertEqual(len(created), 3)
        self.assertTrue(all(m["status"] == "pending" for m in created))
        self.assertTrue(all(m["source"] == "模型提取" for m in created))
        # 不自动生效：档案与活跃槽不变
        self.assertEqual(self.store.get_profile(self.profile.id).version, version0)
        self.assertEqual(self.store.get_profile(self.profile.id).preferences.interests, [])
        self.assertEqual(self.active("fact.score")["value"]["value"], 600)
        body = self.memories.list_memories(profile_id=self.profile.id)
        self.assertEqual(body["pending_count"], 3)
        for memory in created:
            events = self.memories.audit(memory["id"])
            self.assertEqual(events[0]["event"], "extract")
            self.assertEqual(events[0]["actor"], "模型")

    def test_dedupe_same_value_and_protected(self):
        self.memories.update(self.active("fact.score")["id"], MemoryUpdate(protected=True))
        candidates = [
            {"kind": "fact", "memory_key": "fact.score", "label": "总分",
             "value": {"value": 600, "source": "考生确认", "confirmed": True},
             "reason": "同键同值应跳过（且 protected）"},
            {"kind": "preference", "memory_key": "preference.interests",
             "label": "兴趣方向", "value": ["医学"], "reason": "第一次"},
            {"kind": "preference", "memory_key": "preference.interests",
             "label": "兴趣方向", "value": ["医学"], "reason": "重复候选应跳过"},
        ]

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            return {"ok": True, "reply": json.dumps(candidates, ensure_ascii=False)}
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            created = self.extract()
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["memory_key"], "preference.interests")

    def test_same_key_different_value_pending_replacement(self):
        candidates = [{"kind": "fact", "memory_key": "fact.rank", "label": "位次",
                       "value": {"value": 9500, "source": "对话录入", "confirmed": False},
                       "reason": "用户改口"}]

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            return {"ok": True, "reply": json.dumps(candidates, ensure_ascii=False)}
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            created = self.extract()
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0]["status"], "pending")
        self.assertEqual(self.active("fact.rank")["value"]["value"], 10000)  # 活跃不变
        self.memories.confirm(created[0]["id"], "confirm")
        self.assertEqual(self.store.get_profile(self.profile.id).rank.value, 9500)

    def test_switch_off_no_call(self):
        self.memories.save_settings(False)

        def boom(*args, **kwargs):
            raise AssertionError("开关关闭后不应有提取调用")
        with mock.patch.object(prov_mod, "chat_request", side_effect=boom):
            created = self.extract()
        self.assertEqual(created, [])

    def test_no_model_no_call(self):
        def boom(*args, **kwargs):
            raise AssertionError("未配置模型不应有提取调用")
        with mock.patch.object(prov_mod, "chat_request", side_effect=boom):
            created = self.extract(model_id="local")  # 旧版单模型未启用
        self.assertEqual(created, [])

    def test_failure_silent(self):
        with mock.patch.object(prov_mod, "chat_request",
                               return_value={"ok": False, "error": "接口返回 500。"}):
            self.assertEqual(self.extract(), [])
        with mock.patch.object(prov_mod, "chat_request",
                               side_effect=RuntimeError("网络异常")):
            self.assertEqual(self.extract(), [])
        with mock.patch.object(prov_mod, "chat_request",
                               return_value={"ok": True, "reply": "不是 JSON"}):
            self.assertEqual(self.extract(), [])

    def test_extraction_input_redacted(self):
        captured = {}

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            captured["messages"] = messages
            return {"ok": True, "reply": "[]"}
        sensitive = "身份证110101199003077758，考生号26130101100123，手机13812345678"
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            self.extract(user_text="我想学医。" + sensitive, reply_text="好的。" + sensitive)
        sent = json.dumps(captured["messages"], ensure_ascii=False)
        self.assertNotIn("110101199003077758", sent)
        self.assertNotIn("26130101100123", sent)
        self.assertNotIn("13812345678", sent)
        self.assertIn("已脱敏", sent)
        self.assertNotIn("sk-test", sent)  # 密钥不入上下文
        self.assertIn("现有活跃槽键", sent)


class ChatModelTests(MemoryCase):
    def setUp(self):
        super().setUp()
        self.add_provider()
        self.client = make_client(self.store, self.catalog)

    def test_chat_with_provider_model_and_trace(self):
        captured = []

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            captured.append({"model": model, "messages": messages})
            return {"ok": True, "reply": "[]"}
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            response = self.client.post("/api/hebei/chat", json={
                "profile_id": self.profile.id, "message": "你好，手机13812345678",
                "model_id": "deepseek/deepseek-chat"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["memory_trace"]["response_source"], "model")
        self.assertTrue(body["memory_trace"]["used_memory_ids"])
        self.assertEqual(captured[0]["model"], "deepseek-chat")
        context = json.dumps(captured[0]["messages"], ensure_ascii=False)
        self.assertNotIn("13812345678", context)
        self.assertNotIn("fact.rank", context)
        self.assertNotIn("fact.score", context)
        self.assertIn("记忆", context)  # 活跃记忆摘要注入

    def test_chat_memory_context_redacted(self):
        self.memories.create(MemoryCreate(
            profile_id=self.profile.id, kind="note", label="联系方式",
            value="手机号13812345678，身份证110101199003077758"))
        captured = []

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            captured.append(messages)
            return {"ok": True, "reply": "[]"}
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            self.client.post("/api/hebei/chat", json={
                "profile_id": self.profile.id, "message": "你好",
                "model_id": "deepseek/deepseek-chat"})
        self.assertTrue(captured)
        command_context = json.dumps(captured[0], ensure_ascii=False)
        self.assertIn("记忆", command_context)
        self.assertIn("已脱敏", command_context)
        for messages in captured:  # 命令解析与学习提取两次调用均不得携带敏感原文
            sent = json.dumps(messages, ensure_ascii=False)
            self.assertNotIn("13812345678", sent)
            self.assertNotIn("110101199003077758", sent)

    def test_chat_local_default_trace(self):
        response = self.client.post("/api/hebei/chat", json={
            "profile_id": self.profile.id, "message": "你好"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["memory_trace"],
                         {"used_memory_ids": [], "response_source": "local"})

    def test_chat_unknown_model_404(self):
        response = self.client.post("/api/hebei/chat", json={
            "profile_id": self.profile.id, "message": "你好",
            "model_id": "ghost/model"})
        self.assertEqual(response.status_code, 404)

    def test_chat_invalid_model_id_422(self):
        response = self.client.post("/api/hebei/chat", json={
            "profile_id": self.profile.id, "message": "你好",
            "model_id": "DeepSeek/Chat"})
        self.assertEqual(response.status_code, 422)

    def test_chat_model_failure_falls_back_local(self):
        with mock.patch.object(prov_mod, "chat_request",
                               return_value={"ok": False, "error": "接口返回 500。"}):
            response = self.client.post("/api/hebei/chat", json={
                "profile_id": self.profile.id, "message": "我考了628，位次12345",
                "model_id": "deepseek/deepseek-chat"})
        self.assertEqual(response.status_code, 200)
        body = response.json()
        self.assertEqual(body["memory_trace"]["response_source"], "local")
        self.assertIn("模型服务暂不可用", body["reply"])
        self.assertEqual(self.store.get_profile(self.profile.id).score.value, 628)


class RedactTests(unittest.TestCase):
    def test_patterns(self):
        text = ("身份证110101199003077758 考生号26130101100123 "
                "手机13812345678 位次12345 总分600")
        redacted = redact_sensitive(text)
        self.assertNotIn("110101199003077758", redacted)
        self.assertNotIn("26130101100123", redacted)
        self.assertNotIn("13812345678", redacted)
        self.assertIn("位次12345", redacted)  # 普通数字不误伤
        self.assertIn("总分600", redacted)
        self.assertEqual(redacted.count("[已脱敏]"), 3)


if __name__ == "__main__":
    unittest.main()
