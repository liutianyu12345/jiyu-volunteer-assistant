"""模型服务设置：OpenAI 兼容接口配置，API Key 写入 Windows 凭据存储。

界面仅显示掩码与状态；日志、导出和数据库普通字段排除密钥。
无可用模型时，对话回退到本地规则解析，基础能力不受影响。
"""
import asyncio
import json
import urllib.error
import urllib.request

import keyring

from backend.agent.hebei.models import ModelSettings, WorkflowError
from backend.agent.hebei.store import HebeiStore

KEYRING_SERVICE = "admissions-assistant-hebei"
KEYRING_USER = "model-api-key"


def mask_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return key[:4] + "****" + key[-4:]


def store_key(key: str) -> None:
    keyring.set_password(KEYRING_SERVICE, KEYRING_USER, key)


def load_key() -> str:
    try:
        return keyring.get_password(KEYRING_SERVICE, KEYRING_USER) or ""
    except Exception:
        return ""


def delete_key() -> None:
    try:
        keyring.delete_password(KEYRING_SERVICE, KEYRING_USER)
    except keyring.errors.PasswordDeleteError:
        pass
    except Exception:
        pass


class SettingsService:
    def __init__(self, store: HebeiStore):
        self.store = store

    def read(self) -> ModelSettings:
        settings = self.store.get_settings()
        key = load_key()
        settings.has_key = bool(key)
        settings.key_mask = mask_key(key)
        return settings

    def save(self, *, provider: str, base_url: str, model: str,
             api_key: str | None, enabled: bool, send_minimal_context: bool) -> ModelSettings:
        if enabled and (not base_url or not model):
            raise WorkflowError("启用模型前请填写接口地址和模型名。", 422)
        if base_url and not base_url.startswith(("http://", "https://")):
            raise WorkflowError("接口地址须以 http:// 或 https:// 开头。", 422)
        if api_key is not None:
            if api_key:
                store_key(api_key)
            else:
                delete_key()
        settings = self.store.get_settings()
        settings.provider = provider or "openai-compat"
        settings.base_url = base_url.rstrip("/")
        settings.model = model
        settings.enabled = enabled
        settings.send_minimal_context = send_minimal_context
        self.store.save_settings(settings)
        return self.read()

    def clear(self) -> ModelSettings:
        delete_key()
        settings = ModelSettings()
        self.store.save_settings(settings)
        return self.read()

    async def test(self) -> dict:
        settings = self.read()
        if not settings.base_url or not settings.model:
            raise WorkflowError("请先填写接口地址和模型名再测试。", 422)
        key = load_key()
        result = await asyncio.to_thread(
            _chat_request, settings.base_url, settings.model, key,
            [{"role": "user", "content": "连接测试：请回复「连接正常」。"}], 20,
        )
        settings.last_test = result
        self.store.save_settings(settings)
        return result


def _chat_request(base_url: str, model: str, key: str, messages: list[dict],
                  timeout: int = 60) -> dict:
    """只发送测试内容或已脱敏上下文；密钥不出现在返回与日志中。"""
    url = base_url.rstrip("/") + "/chat/completions"
    body = json.dumps({"model": model, "messages": messages, "temperature": 0.2}).encode()
    request = urllib.request.Request(url, data=body, method="POST", headers={
        "Content-Type": "application/json",
        **({"Authorization": "Bearer " + key} if key else {}),
    })
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        return {"ok": False, "error": f"接口返回 {error.code}。请检查地址、模型名与 Key。"}
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        return {"ok": False, "error": f"无法连接模型服务：{getattr(error, 'reason', error)}"}
    except (json.JSONDecodeError, UnicodeDecodeError):
        return {"ok": False, "error": "模型服务返回了无法解析的内容。"}
    try:
        text = payload["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError):
        return {"ok": False, "error": "模型服务返回格式不符合 OpenAI 兼容接口。"}
    return {"ok": True, "reply": text[:200]}
