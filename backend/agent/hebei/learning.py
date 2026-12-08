"""自动学习：模型回复后追加一次提取调用，候选记忆落「待核对」队列。

文档第六节：输入=脱敏后的本轮用户原话+助手回复摘要+现有活跃槽键列表；
输出 JSON 候选 [{kind,memory_key,label,value,reason}]。同键同值跳过、
protected 槽跳过、同键异值生成 pending 取代候选；本人确认后才生效。
提取失败静默降级（不影响主回复），日志不记密钥与敏感原文。
"""
import asyncio
import json
import re

from backend.agent.hebei import providers as providers_mod
from backend.agent.hebei.memories import MemoryService, redact_sensitive
from backend.agent.hebei.providers import ProviderService
from backend.agent.hebei.settings import SettingsService, load_key
from backend.agent.hebei.store import HebeiStore

_SYSTEM_PROMPT = (
    "你是河北高考志愿助手的记忆提取器。从本轮对话中提取值得长期记住的考生事实、"
    "偏好或笔记候选。只输出 JSON 数组，每项 "
    '{"kind":"fact|preference|note","memory_key":"槽键或null","label":"显示名",'
    '"value":值,"reason":"提取理由"}。'
    "memory_key 只能取现有活跃槽键，或以下约定槽键：fact.first_subject、fact.electives、"
    "fact.score、fact.rank、fact.language、fact.health、fact.qualifications、"
    "fact.subject_scores.<科目>、preference.hard.<序号>、preference.soft.<序号>、"
    "preference.tuition_cap、preference.tuition_basis、preference.risk_mix、"
    "preference.interests、preference.career。"
    "fact.score/fact.rank/fact.language/fact.subject_scores.* 的值为 "
    '{"value":...,"source":"对话录入","confirmed":false}；'
    "preference.hard/soft 的值为 {field,op,value,label} 约束对象。"
    "note 的 memory_key 为 null，value 为文本且必须给出 reason。"
    "值必须来自用户原话，不得编造；没有值得记的内容输出 []。只输出 JSON，不要解释。"
)


def _resolve_connection(settings_service: SettingsService,
                        provider_service: ProviderService | None,
                        model_id: str) -> tuple[str, str, str, str] | None:
    """返回 (base_url, protocol, model, key)；无可用连接返回 None。"""
    if model_id and model_id != "local":
        resolved = provider_service.resolve(model_id) if provider_service else None
        if resolved is None:
            return None
        record, key, model = resolved
        if not key:
            return None
        return record["base_url"], record["protocol"], model, key
    settings = settings_service.read()
    if settings.enabled and settings.has_key and settings.base_url and settings.model:
        return settings.base_url, "openai", settings.model, load_key()
    return None


async def extract_candidates(store: HebeiStore, memory_service: MemoryService,
                             settings_service: SettingsService,
                             provider_service: ProviderService | None, *,
                             profile_id: str, user_text: str, reply_text: str,
                             model_id: str = "local") -> list[dict]:
    """开关开启且配置了模型时提取候选；任何失败静默返回空列表。"""
    try:
        if not store.get_memory_settings().get("memory_learning_enabled", True):
            return []
        connection = _resolve_connection(settings_service, provider_service, model_id)
        if connection is None:
            return []
        base_url, protocol, model, key = connection
        active = memory_service.list_active(profile_id)
        payload = {
            "用户原话": redact_sensitive(user_text)[:1000],
            "助手回复摘要": redact_sensitive(reply_text)[:300],
            "现有活跃槽键": [m["memory_key"] for m in active if m["memory_key"]],
        }
        messages = [
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        response = await asyncio.to_thread(
            providers_mod.chat_request, base_url, protocol, model, key, messages, 45, 800)
        if not response.get("ok"):
            return []
        match = re.search(r"\[.*\]", response.get("reply", ""), re.S)
        if not match:
            return []
        try:
            raw = json.loads(match[0])
        except json.JSONDecodeError:
            return []
        if not isinstance(raw, list):
            return []
        created: list[dict] = []
        for item in raw[:20]:
            if not isinstance(item, dict):
                continue
            kind = item.get("kind")
            label = item.get("label")
            if kind not in ("fact", "preference", "note"):
                continue
            if not isinstance(label, str) or not label.strip() or "value" not in item:
                continue
            try:
                memory = memory_service.add_pending(
                    profile_id=profile_id, kind=kind, memory_key=item.get("memory_key"),
                    label=label.strip()[:120], value=item["value"],
                    reason=str(item.get("reason") or "")[:600])
            except Exception:
                continue  # 单条候选非法不影响其余候选
            if memory is not None:
                created.append(memory)
        return created
    except Exception:
        return []
