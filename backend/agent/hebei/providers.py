"""多服务商模型连接：预设模板、CRUD、模型发现与逐模型测活。

参照 slothy（Mzys521/slothy，MIT）的 provider 管理设计，自有实现。
密钥不入库：keyring service=admissions-hebei-provider、user=<provider id>；
公开视图仅 has_api_key 与掩码。catalog 展开启用服务商为 "<pid>/<mid>" 供聊天选择。
"""
import asyncio
import json
import secrets
import time
import urllib.error
import urllib.request
from typing import Literal
from urllib.parse import urlsplit

import keyring
from pydantic import (
    BaseModel, ConfigDict, Field, SecretStr, field_validator, model_validator,
)

from backend.agent.hebei.models import WorkflowError, now_iso
from backend.agent.hebei.settings import mask_key
from backend.agent.hebei.store import HebeiStore

KEYRING_SERVICE = "admissions-hebei-provider"

Protocol = Literal["openai", "anthropic"]


def store_key(provider_id: str, key: str) -> None:
    keyring.set_password(KEYRING_SERVICE, provider_id, key)


def load_key(provider_id: str) -> str:
    try:
        return keyring.get_password(KEYRING_SERVICE, provider_id) or ""
    except Exception:
        return ""


def delete_key(provider_id: str) -> None:
    try:
        keyring.delete_password(KEYRING_SERVICE, provider_id)
    except keyring.errors.PasswordDeleteError:
        pass
    except Exception:
        pass


class ProviderTemplate(BaseModel):
    """一键建连预设。"""
    id: str
    name: str
    base_url: str
    protocol: Protocol = "openai"
    model_ids: list[str] = Field(default_factory=list)


TEMPLATES = [
    ProviderTemplate(id="deepseek", name="DeepSeek", base_url="https://api.deepseek.com",
                     model_ids=["deepseek-chat", "deepseek-reasoner"]),
    ProviderTemplate(id="openai", name="OpenAI", base_url="https://api.openai.com/v1",
                     model_ids=["gpt-4o", "gpt-4o-mini"]),
    ProviderTemplate(id="anthropic", name="Anthropic", base_url="https://api.anthropic.com",
                     protocol="anthropic",
                     model_ids=["claude-sonnet-4-5", "claude-3-5-haiku-latest"]),
    ProviderTemplate(id="kimi", name="Kimi", base_url="https://api.moonshot.cn/v1",
                     model_ids=["moonshot-v1-8k", "moonshot-v1-32k", "moonshot-v1-128k"]),
    ProviderTemplate(id="qwen", name="Qwen",
                     base_url="https://dashscope.aliyuncs.com/compatible-mode/v1",
                     model_ids=["qwen-plus", "qwen-turbo", "qwen-max"]),
    ProviderTemplate(id="mimo", name="MiMo", base_url="https://api.xiaomimimo.com/v1",
                     model_ids=["mimo-v2.6-flash", "mimo-v2.6-pro"]),
]

_TEMPLATE_IDS = {item.id for item in TEMPLATES}


class ProviderModel(BaseModel):
    """服务商下声明的单个模型条目。"""
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(min_length=1, max_length=128, pattern=r"^[^\s\x00-\x1f]+$")
    name: str | None = Field(default=None, min_length=1, max_length=128)
    context_window: int | None = Field(default=None, ge=1024, le=10_000_000)


class ProviderInput(BaseModel):
    """服务商连接配置（校验后持久化；密钥仅入 keyring）。

    id 可省略：新建时由后端生成（预设→模板 ID，冲突加随机后缀）。
    api_key：None=复用已存密钥；""=清除密钥；非空=写入 keyring。
    """
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True,
                              hide_input_in_errors=True)

    id: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9-]{0,47}$")
    name: str = Field(min_length=1, max_length=80)
    template: str | None = None
    protocol: Protocol = "openai"
    base_url: str = Field(min_length=1, max_length=300)
    api_key: SecretStr | None = Field(default=None, repr=False, exclude=True)
    models: list[ProviderModel] = Field(default_factory=list, max_length=200)
    enabled: bool = True

    @field_validator("base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("接口地址须以 http:// 或 https:// 开头。")
        if parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError("接口地址不得携带账号、查询参数或片段。")
        return value.rstrip("/")

    @model_validator(mode="after")
    def validate_relations(self):
        if self.template and self.template not in _TEMPLATE_IDS:
            raise ValueError("未知的服务商预设模板。")
        if len({item.id for item in self.models}) != len(self.models):
            raise ValueError("同一服务商内模型 ID 必须唯一。")
        return self


class ProviderPublic(BaseModel):
    """不含凭据的公开视图。"""
    id: str
    name: str
    template: str | None
    protocol: Protocol
    base_url: str
    models: list[ProviderModel]
    enabled: bool
    has_api_key: bool
    key_mask: str


_COLUMNS = ("id, name, template, protocol, base_url, models_json, enabled, "
            "created_at, updated_at")


def _row_to_record(row) -> dict:
    return {
        "id": row[0], "name": row[1], "template": row[2], "protocol": row[3],
        "base_url": row[4], "models": json.loads(row[5]), "enabled": bool(row[6]),
        "created_at": row[7], "updated_at": row[8],
    }


class ProviderService:
    def __init__(self, store: HebeiStore):
        self.store = store

    # ---------- 内部 ----------

    def _row(self, provider_id: str) -> dict:
        with self.store.connection() as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_providers WHERE id = ?", (provider_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这个服务商连接。", 404)
        return _row_to_record(row)

    def _public(self, record: dict) -> dict:
        key = load_key(record["id"])
        view = ProviderPublic(
            id=record["id"], name=record["name"], template=record["template"],
            protocol=record["protocol"], base_url=record["base_url"],
            models=[ProviderModel.model_validate(item) for item in record["models"]],
            enabled=record["enabled"], has_api_key=bool(key), key_mask=mask_key(key),
        )
        return view.model_dump(mode="json")

    def _generate_id(self, data: ProviderInput) -> str:
        base = data.template or "custom"
        candidate = base
        with self.store.connection() as connection:
            while connection.execute(
                "SELECT 1 FROM hebei_providers WHERE id = ?", (candidate,)
            ).fetchone():
                candidate = f"{base}-{secrets.token_hex(3)}"
        return candidate

    # ---------- CRUD ----------

    def list_providers(self) -> dict:
        with self.store.connection() as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_providers ORDER BY rowid"
            ).fetchall()
        providers = [self._public(_row_to_record(row)) for row in rows]
        setup_required = not any(
            item["enabled"] and item["has_api_key"] and item["models"]
            for item in providers
        )
        return {
            "providers": providers,
            "templates": [item.model_dump(mode="json") for item in TEMPLATES],
            "setup_required": setup_required,
        }

    def create(self, data: ProviderInput) -> dict:
        provider_id = data.id or self._generate_id(data)
        with self.store.connection(write=True) as connection:
            if connection.execute(
                "SELECT 1 FROM hebei_providers WHERE id = ?", (provider_id,)
            ).fetchone():
                raise WorkflowError("服务商 ID 已存在，请更换。", 409)
            now = now_iso()
            connection.execute(
                "INSERT INTO hebei_providers (id, name, template, protocol, base_url, "
                "models_json, enabled, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (provider_id, data.name, data.template, data.protocol, data.base_url,
                 json.dumps([item.model_dump(mode="json") for item in data.models],
                            ensure_ascii=False),
                 int(data.enabled), now, now),
            )
        if data.api_key is not None and data.api_key.get_secret_value().strip():
            store_key(provider_id, data.api_key.get_secret_value().strip())
        return self._public(self._row(provider_id))

    def update(self, provider_id: str, data: ProviderInput) -> dict:
        if data.id is not None and data.id != provider_id:
            raise WorkflowError("路径与请求体的服务商 ID 不一致。", 422)
        self._row(provider_id)
        if data.api_key is not None:
            secret = data.api_key.get_secret_value().strip()
            if secret:
                store_key(provider_id, secret)
            else:
                delete_key(provider_id)
        with self.store.connection(write=True) as connection:
            connection.execute(
                "UPDATE hebei_providers SET name = ?, template = ?, protocol = ?, "
                "base_url = ?, models_json = ?, enabled = ?, updated_at = ? WHERE id = ?",
                (data.name, data.template, data.protocol, data.base_url,
                 json.dumps([item.model_dump(mode="json") for item in data.models],
                            ensure_ascii=False),
                 int(data.enabled), now_iso(), provider_id),
            )
        return self._public(self._row(provider_id))

    def delete(self, provider_id: str) -> dict:
        self._row(provider_id)
        with self.store.connection(write=True) as connection:
            connection.execute("DELETE FROM hebei_providers WHERE id = ?", (provider_id,))
        delete_key(provider_id)
        return {"deleted": True}

    # ---------- 发现与测活 ----------

    async def discover(self, provider_id: str) -> dict:
        record = self._row(provider_id)
        key = load_key(provider_id)
        if not key:
            raise WorkflowError("请先填写 API Key 再拉取模型列表。", 422)
        return await asyncio.to_thread(_discover_sync, record, key)

    async def test_models(self, provider_id: str, model_ids: list[str]) -> dict:
        record = self._row(provider_id)
        key = load_key(provider_id)
        if not key:
            raise WorkflowError("请先填写 API Key 再测试模型。", 422)
        available = [item["id"] for item in record["models"]]
        targets = list(model_ids) or available
        if not targets:
            raise WorkflowError("该服务商还没有模型条目，请先添加或拉取模型。", 422)
        unknown = [item for item in targets if item not in available]
        if unknown:
            raise WorkflowError("模型不存在：" + "、".join(unknown[:3]), 422)
        semaphore = asyncio.Semaphore(3)

        async def one(model_id: str) -> dict:
            async with semaphore:
                started = time.perf_counter()
                try:
                    response = await asyncio.wait_for(
                        asyncio.to_thread(
                            chat_request, record["base_url"], record["protocol"],
                            model_id, key,
                            [{"role": "user", "content": "连接测试：请回复 OK。"}],
                            30, 16,
                        ),
                        timeout=35,
                    )
                except asyncio.TimeoutError:
                    response = {"ok": False, "error": "测试超时（30 秒）。"}
                except Exception as error:
                    response = {"ok": False, "error": str(error)[:200]}
                elapsed = round((time.perf_counter() - started) * 1000)
                ok = bool(response.get("ok"))
                message = "模型响应正常。" if ok else response.get("error", "测试失败。")
                return {
                    "model_id": model_id, "id": model_id, "ok": ok,
                    "error": None if ok else message, "message": message,
                    "elapsed_ms": elapsed, "duration_ms": elapsed,
                }

        results = await asyncio.gather(*(one(model_id) for model_id in targets))
        return {"results": list(results)}

    # ---------- 目录与解析 ----------

    def catalog(self) -> list[dict]:
        items = [{
            "id": "local", "name": "本地规则", "provider_id": None,
            "provider_name": None, "protocol": None, "context_window": None,
        }]
        with self.store.connection() as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_providers WHERE enabled = 1 ORDER BY rowid"
            ).fetchall()
        for row in rows:
            record = _row_to_record(row)
            for model in record["models"]:
                items.append({
                    "id": f"{record['id']}/{model['id']}",
                    "name": model.get("name") or model["id"],
                    "provider_id": record["id"], "provider_name": record["name"],
                    "protocol": record["protocol"],
                    "context_window": model.get("context_window"),
                })
        return items

    def resolve(self, model_id: str) -> tuple[dict, str, str] | None:
        """解析 "<pid>/<mid>" → (记录, 密钥, 模型 ID)；不存在/禁用/无该模型返回 None。"""
        if "/" not in model_id:
            return None
        provider_id, mid = model_id.split("/", 1)
        with self.store.connection() as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_providers WHERE id = ? AND enabled = 1",
                (provider_id,),
            ).fetchone()
        if row is None:
            return None
        record = _row_to_record(row)
        if mid not in {item["id"] for item in record["models"]}:
            return None
        return record, load_key(provider_id), mid


def _discover_sync(record: dict, key: str) -> dict:
    base = record["base_url"].rstrip("/")
    suffix = "/models" if base.endswith("/v1") else "/v1/models"
    headers = (
        {"x-api-key": key, "anthropic-version": "2023-06-01"}
        if record["protocol"] == "anthropic"
        else {"Authorization": "Bearer " + key}
    )
    request = urllib.request.Request(base + suffix, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise WorkflowError(
                f"服务商拒绝了该 API Key（{error.code}），请检查密钥后重试。", 502)
        raise WorkflowError(f"拉取模型失败：接口返回 {error.code}。", 502)
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise WorkflowError(f"无法连接模型服务：{getattr(error, 'reason', error)}", 502)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise WorkflowError("模型服务返回了无法解析的内容。", 502)
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, list):
        raise WorkflowError("模型列表格式不符合约定（缺少 data 数组）。", 502)
    discovered: dict[str, dict] = {}
    for item in data[:200]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            continue
        try:
            model = ProviderModel(
                id=item["id"],
                name=item.get("display_name") or item.get("name") or item["id"],
            )
        except ValueError:
            continue
        discovered.setdefault(model.id, model.model_dump(mode="json"))
    return {"models": list(discovered.values())}


def chat_request(base_url: str, protocol: str, model: str, key: str,
                 messages: list[dict], timeout: int = 60,
                 max_tokens: int | None = None) -> dict:
    """OpenAI 兼容或 Anthropic 协议的最小聊天请求；密钥不出现在返回与日志中。"""
    base = base_url.rstrip("/")
    if protocol == "anthropic":
        url = base + "/v1/messages"
        system = "\n".join(item["content"] for item in messages if item["role"] == "system")
        chat = [{"role": item["role"], "content": item["content"]}
                for item in messages if item["role"] != "system"]
        body: dict = {"model": model, "max_tokens": max_tokens or 1024, "messages": chat}
        if system:
            body["system"] = system
        headers = {
            "Content-Type": "application/json", "anthropic-version": "2023-06-01",
            **({"x-api-key": key} if key else {}),
        }
    else:
        url = base + ("/chat/completions" if base.endswith("/v1") else "/v1/chat/completions")
        body = {"model": model, "messages": messages, "temperature": 0.2}
        if max_tokens:
            body["max_tokens"] = max_tokens
        headers = {
            "Content-Type": "application/json",
            **({"Authorization": "Bearer " + key} if key else {}),
        }
    request = urllib.request.Request(
        url, data=json.dumps(body).encode(), method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            return {"ok": False,
                    "error": f"服务商拒绝了该 API Key（{error.code}），请检查密钥。"}
        return {"ok": False, "error": f"接口返回 {error.code}。请检查地址、模型名与 Key。"}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"ok": False, "error": f"无法连接模型服务：{getattr(error, 'reason', error)}"}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"ok": False, "error": "模型服务返回了无法解析的内容。"}
    try:
        if protocol == "anthropic":
            text = "".join(block.get("text", "") for block in payload["content"]
                           if isinstance(block, dict) and block.get("type") == "text")
        else:
            text = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return {"ok": False, "error": "模型服务返回格式不符合接口约定。"}
    if not isinstance(text, str) or not text.strip():
        return {"ok": False, "error": "模型返回了空响应。"}
    return {"ok": True, "reply": text}
