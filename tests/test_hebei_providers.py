# -*- coding: utf-8 -*-
"""服务商连接测试：CRUD/密钥掩码/keyring 清理/discover/逐模型测活/catalog。

keyring 用内存后端隔离；真实 Windows 凭据以唯一 ID 往返测试并在测后删除。
网络请求全部以 monkeypatch(urlopen/chat_request) 模拟，不访问外网。
"""
import json
import tempfile
import unittest
import urllib.error
import uuid
from pathlib import Path
from unittest import mock

import keyring
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from pydantic import ValidationError

from backend.agent.hebei import providers as prov_mod
from backend.agent.hebei.api import build_hebei_router
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import WorkflowError
from backend.agent.hebei.providers import TEMPLATES, ProviderInput, ProviderService
from backend.agent.hebei.settings import SettingsService
from backend.agent.hebei.store import HebeiStore


class FakeKeyring:
    """内存 keyring 后端：测试隔离，不触碰真实凭据。"""

    def __init__(self):
        self.items = {}

    def set_password(self, service, user, value):
        self.items[(service, user)] = value

    def get_password(self, service, user):
        return self.items.get((service, user))

    def delete_password(self, service, user):
        if (service, user) not in self.items:
            raise keyring.errors.PasswordDeleteError()
        del self.items[(service, user)]


class FakeResponse:
    def __init__(self, payload: dict):
        self._body = json.dumps(payload).encode("utf-8")

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def make_client(store: HebeiStore) -> TestClient:
    app = FastAPI()

    @app.exception_handler(WorkflowError)
    async def workflow_error(request, error):
        return JSONResponse({"detail": str(error)}, status_code=error.status_code)

    app.include_router(build_hebei_router(
        store, HebeiCatalog(store), SettingsService(store), None))
    return TestClient(app)


class ProviderCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HebeiStore(str(Path(self.directory.name) / "test.sqlite"))
        self.store.setup()
        self.service = ProviderService(self.store)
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

    def make_input(self, **overrides) -> ProviderInput:
        data = {
            "name": "DeepSeek", "template": "deepseek",
            "base_url": "https://api.deepseek.com",
            "api_key": "sk-test-1234567890abcd",
            "models": [{"id": "deepseek-chat", "name": "DS Chat"}],
        }
        data.update(overrides)
        return ProviderInput.model_validate(data)


class TemplateTests(unittest.TestCase):
    def test_presets(self):
        by_id = {item.id: item for item in TEMPLATES}
        self.assertEqual(set(by_id), {"deepseek", "openai", "anthropic", "kimi", "qwen", "mimo"})
        self.assertEqual(by_id["deepseek"].base_url, "https://api.deepseek.com")
        self.assertEqual(by_id["openai"].base_url, "https://api.openai.com/v1")
        self.assertEqual(by_id["anthropic"].base_url, "https://api.anthropic.com")
        self.assertEqual(by_id["anthropic"].protocol, "anthropic")
        self.assertEqual(by_id["kimi"].base_url, "https://api.moonshot.cn/v1")
        self.assertEqual(by_id["qwen"].base_url,
                         "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.assertEqual(by_id["mimo"].base_url, "https://api.xiaomimimo.com/v1")


class ValidationTests(unittest.TestCase):
    def test_id_pattern(self):
        for bad in ("DeepSeek", "1abc", "-abc", "a" * 49, "ab_cd", ""):
            with self.assertRaises(ValidationError, msg=bad):
                ProviderInput(id=bad, name="x", base_url="https://example.com")
        ok = ProviderInput(id="my-provider-2", name="x", base_url="https://example.com")
        self.assertEqual(ok.id, "my-provider-2")

    def test_base_url_rejects_userinfo_query_fragment(self):
        for bad in ("https://user:pass@example.com/v1", "https://example.com/v1?key=1",
                    "https://example.com/v1#frag", "ftp://example.com", "example.com"):
            with self.assertRaises(ValidationError, msg=bad):
                ProviderInput(name="x", base_url=bad)

    def test_models_unique_and_limit(self):
        with self.assertRaises(ValidationError):
            ProviderInput(name="x", base_url="https://example.com",
                          models=[{"id": "m"}, {"id": "m"}])
        with self.assertRaises(ValidationError):
            ProviderInput(name="x", base_url="https://example.com",
                          models=[{"id": f"m{i}"} for i in range(201)])

    def test_unknown_template_rejected(self):
        with self.assertRaises(ValidationError):
            ProviderInput(name="x", base_url="https://example.com", template="ghost")

    def test_api_key_secret_not_in_public_dump(self):
        data = ProviderInput(name="x", base_url="https://example.com",
                             api_key="sk-super-secret-value")
        dumped = data.model_dump()
        self.assertNotIn("api_key", dumped)
        self.assertNotIn("sk-super-secret-value", json.dumps(dumped))


class CrudTests(ProviderCase):
    def test_create_mask_and_storage(self):
        public = self.service.create(self.make_input())
        self.assertEqual(public["id"], "deepseek")
        self.assertTrue(public["has_api_key"])
        self.assertEqual(public["key_mask"], "sk-t****abcd")
        self.assertNotIn("api_key", public)
        self.assertEqual(self.keyring.items,
                         {("admissions-hebei-provider", "deepseek"): "sk-test-1234567890abcd"})
        with self.store.connection() as connection:
            row = connection.execute(
                "SELECT models_json FROM hebei_providers WHERE id = 'deepseek'").fetchone()
        self.assertNotIn("sk-test", row[0])
        self.assertEqual(json.loads(row[0])[0]["id"], "deepseek-chat")

    def test_generated_id_when_omitted(self):
        first = self.service.create(self.make_input(id=None))
        self.assertEqual(first["id"], "deepseek")
        second = self.service.create(self.make_input(id=None, name="DeepSeek 二号"))
        self.assertNotEqual(second["id"], "deepseek")
        self.assertRegex(second["id"], r"^deepseek-[a-z0-9]+$")
        custom = self.service.create(ProviderInput(
            name="自定义", base_url="https://example.com/v1", api_key="sk-custom-key-123"))
        self.assertEqual(custom["id"], "custom")
        custom2 = self.service.create(ProviderInput(
            name="自定义二号", base_url="https://example.com/v1"))
        self.assertRegex(custom2["id"], r"^custom-[a-z0-9]+$")

    def test_duplicate_create_conflict(self):
        self.service.create(self.make_input(id="deepseek"))
        with self.assertRaises(WorkflowError) as ctx:
            self.service.create(self.make_input(id="deepseek"))
        self.assertEqual(ctx.exception.status_code, 409)

    def test_update_reuses_and_clears_key(self):
        self.service.create(self.make_input())
        updated = self.service.update("deepseek", self.make_input(
            api_key=None, name="DeepSeek 改名"))
        self.assertTrue(updated["has_api_key"])  # None=复用已存密钥
        self.assertEqual(updated["name"], "DeepSeek 改名")
        cleared = self.service.update("deepseek", self.make_input(api_key=""))
        self.assertFalse(cleared["has_api_key"])  # ""=清除密钥
        self.assertEqual(self.keyring.items, {})

    def test_update_id_mismatch(self):
        self.service.create(self.make_input())
        with self.assertRaises(WorkflowError) as ctx:
            self.service.update("deepseek", self.make_input(id="other"))
        self.assertEqual(ctx.exception.status_code, 422)

    def test_delete_cleans_keyring(self):
        self.service.create(self.make_input())
        self.assertEqual(self.service.delete("deepseek"), {"deleted": True})
        self.assertEqual(self.keyring.items, {})
        self.assertEqual(self.service.list_providers()["providers"], [])
        with self.assertRaises(WorkflowError) as ctx:
            self.service.delete("deepseek")
        self.assertEqual(ctx.exception.status_code, 404)

    def test_list_setup_required(self):
        empty = self.service.list_providers()
        self.assertTrue(empty["setup_required"])
        self.assertEqual(len(empty["templates"]), 6)
        self.service.create(self.make_input())
        self.assertFalse(self.service.list_providers()["setup_required"])
        self.service.update("deepseek", self.make_input(enabled=False))
        self.assertTrue(self.service.list_providers()["setup_required"])


class RealKeyringTests(unittest.TestCase):
    """真实 Windows 凭据存储往返：唯一 ID，测后删除。"""

    def test_roundtrip_and_cleanup(self):
        provider_id = "test-hebei-" + uuid.uuid4().hex[:8]
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        store = HebeiStore(str(Path(directory.name) / "real.sqlite"))
        store.setup()
        service = ProviderService(store)
        secret = "sk-real-roundtrip-" + uuid.uuid4().hex
        try:
            public = service.create(ProviderInput(
                id=provider_id, name="临时测试", base_url="https://example.com/v1",
                api_key=secret))
            self.assertTrue(public["has_api_key"])
            self.assertEqual(
                keyring.get_password("admissions-hebei-provider", provider_id), secret)
            service.delete(provider_id)
            self.assertIsNone(
                keyring.get_password("admissions-hebei-provider", provider_id))
        finally:
            try:
                keyring.delete_password("admissions-hebei-provider", provider_id)
            except Exception:
                pass


class DiscoverTests(ProviderCase):
    def setUp(self):
        super().setUp()
        self.service.create(self.make_input())

    def test_401_friendly_error(self):
        def raise_401(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=raise_401):
            import asyncio
            with self.assertRaises(WorkflowError) as ctx:
                asyncio.run(self.service.discover("deepseek"))
        self.assertEqual(ctx.exception.status_code, 502)
        self.assertIn("401", str(ctx.exception))
        self.assertIn("API Key", str(ctx.exception))

    def test_403_friendly_error(self):
        def raise_403(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 403, "Forbidden", {}, None)
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=raise_403):
            import asyncio
            with self.assertRaises(WorkflowError) as ctx:
                asyncio.run(self.service.discover("deepseek"))
        self.assertIn("403", str(ctx.exception))

    def test_suffix_and_headers(self):
        captured = {}

        def fake_urlopen(request, timeout=None):
            captured["url"] = request.full_url
            captured["headers"] = {k.lower(): v for k, v in request.header_items()}
            return FakeResponse({"data": [{"id": "m1"}, {"id": "m1"}, {"id": "m2"}]})

        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            import asyncio
            result = asyncio.run(self.service.discover("deepseek"))
        # base 不以 /v1 结尾 → +/v1/models；重复 ID 去重
        self.assertEqual(captured["url"], "https://api.deepseek.com/v1/models")
        self.assertEqual(captured["headers"].get("authorization"), "Bearer sk-test-1234567890abcd")
        self.assertEqual([m["id"] for m in result["models"]], ["m1", "m2"])

        self.service.create(self.make_input(
            id="anthropic", template="anthropic", protocol="anthropic",
            base_url="https://api.anthropic.com", name="Anthropic"))
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            import asyncio
            asyncio.run(self.service.discover("anthropic"))
        self.assertEqual(captured["url"], "https://api.anthropic.com/v1/models")
        self.assertEqual(captured["headers"].get("x-api-key"), "sk-test-1234567890abcd")
        self.assertEqual(captured["headers"].get("anthropic-version"), "2023-06-01")

        self.service.create(self.make_input(
            id="kimi", template="kimi", base_url="https://api.moonshot.cn/v1", name="Kimi"))
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            import asyncio
            asyncio.run(self.service.discover("kimi"))
        self.assertEqual(captured["url"], "https://api.moonshot.cn/v1/models")

    def test_cap_200(self):
        def fake_urlopen(request, timeout=None):
            return FakeResponse({"data": [{"id": f"m{i}"} for i in range(300)]})
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=fake_urlopen):
            import asyncio
            result = asyncio.run(self.service.discover("deepseek"))
        self.assertEqual(len(result["models"]), 200)

    def test_requires_key(self):
        self.service.update("deepseek", self.make_input(api_key=""))
        import asyncio
        with self.assertRaises(WorkflowError) as ctx:
            asyncio.run(self.service.discover("deepseek"))
        self.assertEqual(ctx.exception.status_code, 422)


class TestModelsTests(ProviderCase):
    def setUp(self):
        super().setUp()
        self.service.create(self.make_input(models=[
            {"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]))

    def test_partial_success_preserved(self):
        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            if model == "deepseek-chat":
                return {"ok": True, "reply": "OK"}
            return {"ok": False, "error": "接口返回 404。"}
        import asyncio
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            result = asyncio.run(self.service.test_models(
                "deepseek", ["deepseek-chat", "deepseek-reasoner"]))
        results = {item["model_id"]: item for item in result["results"]}
        self.assertTrue(results["deepseek-chat"]["ok"])
        self.assertFalse(results["deepseek-reasoner"]["ok"])
        self.assertIn("404", results["deepseek-reasoner"]["error"])
        for item in result["results"]:
            self.assertGreaterEqual(item["duration_ms"], 0)
            self.assertEqual(item["duration_ms"], item["elapsed_ms"])
            self.assertEqual(item["id"], item["model_id"])

    def test_unknown_model_rejected(self):
        import asyncio
        with self.assertRaises(WorkflowError) as ctx:
            asyncio.run(self.service.test_models("deepseek", ["ghost-model"]))
        self.assertEqual(ctx.exception.status_code, 422)

    def test_requires_key(self):
        self.service.update("deepseek", self.make_input(api_key=""))
        import asyncio
        with self.assertRaises(WorkflowError) as ctx:
            asyncio.run(self.service.test_models("deepseek", []))
        self.assertEqual(ctx.exception.status_code, 422)


class CatalogTests(ProviderCase):
    def test_catalog_expansion_and_local_first(self):
        self.service.create(self.make_input(models=[
            {"id": "deepseek-chat", "name": "DS Chat"}, {"id": "deepseek-reasoner"}]))
        self.service.create(self.make_input(
            id="kimi", template="kimi", base_url="https://api.moonshot.cn/v1",
            name="Kimi", models=[{"id": "moonshot-v1-8k"}], enabled=False))
        catalog = self.service.catalog()
        self.assertEqual(catalog[0]["id"], "local")
        self.assertIsNone(catalog[0]["provider_id"])
        ids = [item["id"] for item in catalog]
        self.assertIn("deepseek/deepseek-chat", ids)
        self.assertIn("deepseek/deepseek-reasoner", ids)
        self.assertNotIn("kimi/moonshot-v1-8k", ids)  # 禁用服务商不展开
        entry = next(item for item in catalog if item["id"] == "deepseek/deepseek-chat")
        self.assertEqual(entry["name"], "DS Chat")
        self.assertEqual(entry["provider_id"], "deepseek")
        self.assertEqual(entry["provider_name"], "DeepSeek")

    def test_resolve(self):
        self.service.create(self.make_input())
        record, key, model = self.service.resolve("deepseek/deepseek-chat")
        self.assertEqual(model, "deepseek-chat")
        self.assertEqual(key, "sk-test-1234567890abcd")
        self.assertIsNone(self.service.resolve("deepseek/ghost"))
        self.assertIsNone(self.service.resolve("ghost/deepseek-chat"))
        self.assertIsNone(self.service.resolve("local"))
        self.service.update("deepseek", self.make_input(enabled=False))
        self.assertIsNone(self.service.resolve("deepseek/deepseek-chat"))


class ProviderApiTests(ProviderCase):
    def setUp(self):
        super().setUp()
        self.client = make_client(self.store)

    def test_crud_endpoints(self):
        response = self.client.post("/api/hebei/providers", json={
            "name": "DeepSeek", "template": "deepseek",
            "base_url": "https://api.deepseek.com", "api_key": "sk-test-1234567890abcd",
            "models": [{"id": "deepseek-chat"}]})
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.json()["id"], "deepseek")
        self.assertEqual(response.json()["key_mask"], "sk-t****abcd")
        listed = self.client.get("/api/hebei/providers").json()
        self.assertEqual(len(listed["providers"]), 1)
        self.assertEqual(len(listed["templates"]), 6)
        self.assertFalse(listed["setup_required"])
        updated = self.client.put("/api/hebei/providers/deepseek", json={
            "name": "DeepSeek 改", "template": "deepseek",
            "base_url": "https://api.deepseek.com",
            "models": [{"id": "deepseek-chat"}, {"id": "deepseek-reasoner"}]})
        self.assertEqual(updated.status_code, 200)
        self.assertTrue(updated.json()["has_api_key"])  # 未传 api_key=复用
        catalog = self.client.get("/api/hebei/models").json()["models"]
        self.assertEqual([item["id"] for item in catalog],
                         ["local", "deepseek/deepseek-chat", "deepseek/deepseek-reasoner"])
        deleted = self.client.delete("/api/hebei/providers/deepseek")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.keyring.items, {})
        self.assertEqual(self.client.get("/api/hebei/providers/deepseek").status_code, 405)
        self.assertEqual(
            self.client.delete("/api/hebei/providers/deepseek").status_code, 404)

    def test_invalid_input_422(self):
        response = self.client.post("/api/hebei/providers", json={
            "name": "x", "base_url": "https://user:pass@example.com"})
        self.assertEqual(response.status_code, 422)

    def test_discover_endpoint_401(self):
        self.client.post("/api/hebei/providers", json={
            "name": "DeepSeek", "template": "deepseek",
            "base_url": "https://api.deepseek.com", "api_key": "sk-test-1234567890abcd",
            "models": [{"id": "deepseek-chat"}]})

        def raise_401(request, timeout=None):
            raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)
        with mock.patch.object(prov_mod.urllib.request, "urlopen", side_effect=raise_401):
            response = self.client.post("/api/hebei/providers/deepseek/discover")
        self.assertEqual(response.status_code, 502)
        self.assertIn("401", response.json()["detail"])

    def test_test_endpoint_partial(self):
        self.client.post("/api/hebei/providers", json={
            "name": "DeepSeek", "template": "deepseek",
            "base_url": "https://api.deepseek.com", "api_key": "sk-test-1234567890abcd",
            "models": [{"id": "deepseek-chat"}, {"id": "bad-model"}]})

        def fake_chat(base_url, protocol, model, key, messages, timeout=60, max_tokens=None):
            if model == "deepseek-chat":
                return {"ok": True, "reply": "OK"}
            return {"ok": False, "error": "接口返回 404。"}
        with mock.patch.object(prov_mod, "chat_request", side_effect=fake_chat):
            response = self.client.post("/api/hebei/providers/deepseek/test",
                                        json={"model_ids": ["deepseek-chat", "bad-model"]})
        self.assertEqual(response.status_code, 200)
        results = response.json()["results"]
        self.assertEqual([item["ok"] for item in results], [True, False])
        self.assertTrue(all("duration_ms" in item for item in results))


if __name__ == "__main__":
    unittest.main()
