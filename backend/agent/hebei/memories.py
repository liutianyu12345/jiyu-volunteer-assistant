"""考生记忆：类型化槽（fact/preference）+ 自由笔记（note），投影与档案双向一致。

参照 slothy（Mzys521/slothy，MIT）memory 子系统设计，自有实现：
唯一活跃槽（部分唯一索引）、protected 保护、取代链（superseded_by）、审计留痕、
FTS5 检索（不可用时降级 LIKE）。模型提取候选仅落 pending，本人确认后才生效。
记忆与笔记送模型前脱敏（身份证/考生号/手机号剔除）。
"""
import json
import re
import secrets
import shutil
import sqlite3
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from backend.agent.hebei.models import (
    Constraint, Fact, Profile, WorkflowError, now_iso,
)
from backend.agent.hebei.rules import DEFAULT_MIX
from backend.agent.hebei.store import HebeiStore

MemoryKind = Literal["fact", "preference", "note"]
MemorySource = Literal["考生确认", "OCR", "对话录入", "模型提取"]
MemoryStatus = Literal["active", "pending", "superseded", "deleted"]

# ---------- 脱敏与模型上下文 ----------

_ID_CARD = re.compile(r"(?<![0-9Xx])\d{17}[\dXx](?![0-9Xx])")
_CANDIDATE_NO = re.compile(r"(?<!\d)\d{14}(?!\d)")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")


def redact_sensitive(text: str) -> str:
    """剔除身份证/考生号/手机号模式；密钥 never 出现在记忆内容中。"""
    text = _ID_CARD.sub("[已脱敏]", text)
    text = _CANDIDATE_NO.sub("[已脱敏]", text)
    text = _PHONE.sub("[已脱敏]", text)
    return text


def context_summary(memories: list[dict], limit: int = 4000) -> tuple[str, list[str]]:
    """活跃记忆摘要（脱敏后）供模型上下文注入；返回 (摘要文本, 记忆 ID 列表)。"""
    lines: list[str] = []
    ids: list[str] = []
    for memory in memories:
        if memory["status"] != "active":
            continue
        value = memory["value"]
        value_text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        lines.append(redact_sensitive(
            f"{memory['label']}（{memory['memory_key'] or '笔记'}）：{value_text}"))
        ids.append(memory["id"])
    return "\n".join(lines)[:limit], ids


# ---------- 请求模型 ----------

class MemoryCreate(BaseModel):
    profile_id: str
    kind: MemoryKind
    memory_key: str | None = None
    label: str = Field(min_length=1, max_length=120)
    value: Any = None
    protected: bool = False
    source: MemorySource = "对话录入"
    confirmed: bool = True
    confirm: bool = False  # 同活跃槽冲突时，明确确认以新值取代（两步确认）


class MemoryUpdate(BaseModel):
    label: str | None = Field(default=None, min_length=1, max_length=120)
    value: Any = None
    protected: bool | None = None


# ---------- 槽键 ↔ 档案字段映射（文档 3.3） ----------

_TYPED_KEYS = {
    "fact.first_subject", "fact.electives", "fact.score", "fact.rank",
    "fact.language", "fact.health", "fact.qualifications",
    "preference.tuition_cap", "preference.tuition_basis", "preference.risk_mix",
    "preference.interests", "preference.career",
}
_FACT_SLOTS = {"fact.score", "fact.rank", "fact.language"}
_SLOT_LABELS = {
    "fact.first_subject": "首选科目", "fact.electives": "再选科目",
    "fact.score": "总分", "fact.rank": "位次", "fact.language": "外语语种",
    "fact.health": "体检结论", "fact.qualifications": "报考资格",
    "preference.tuition_cap": "学费上限", "preference.tuition_basis": "预算口径",
    "preference.risk_mix": "冲稳保比例", "preference.interests": "兴趣方向",
    "preference.career": "职业意向",
}


def _validate_key(kind: str, key: str | None) -> None:
    if kind == "note":
        if key is not None:
            raise WorkflowError("笔记不需要槽键（memory_key 应为空）。", 422)
        return
    if not key:
        raise WorkflowError("类型化记忆需要槽键。", 422)
    if key in _TYPED_KEYS:
        expected = "fact" if key.startswith("fact.") else "preference"
        if kind != expected:
            raise WorkflowError(f"槽键 {key} 属于 {expected} 维度。", 422)
        return
    if key.startswith("fact.subject_scores.") and key.split(".", 2)[2]:
        if kind != "fact":
            raise WorkflowError(f"槽键 {key} 属于 fact 维度。", 422)
        return
    match = re.fullmatch(r"preference\.(hard|soft)\.(\d{1,2})", key)
    if match and kind == "preference":
        return
    raise WorkflowError(f"未知槽键：{key}。", 422)


def _coerce_value(key: str | None, value: Any) -> Any:
    """Fact 槽允许标量简写；统一为 {value,source,confirmed} 结构。"""
    if key in _FACT_SLOTS or (key or "").startswith("fact.subject_scores."):
        if isinstance(value, dict):
            return {"value": value.get("value"),
                    "source": value.get("source", "对话录入"),
                    "confirmed": value.get("confirmed", True)}
        return {"value": value, "source": "对话录入", "confirmed": True}
    return value


def _apply_slot(profile: Profile, key: str, value: Any) -> None:
    """把单个槽值写入档案投影字段；value=None 表示清除该字段。"""
    prefs = profile.preferences
    if key == "fact.first_subject":
        profile.first_subject = value
    elif key == "fact.electives":
        profile.electives = list(value or [])
    elif key in _FACT_SLOTS:
        setattr(profile, key.split(".", 1)[1],
                Fact.model_validate(value) if value is not None else None)
    elif key.startswith("fact.subject_scores."):
        subject = key.split(".", 2)[2]
        if value is None:
            profile.subject_scores.pop(subject, None)
        else:
            profile.subject_scores[subject] = Fact.model_validate(value)
    elif key == "fact.health":
        profile.health = list(value or [])
    elif key == "fact.qualifications":
        profile.qualifications = list(value or [])
    elif key.startswith("preference.hard.") or key.startswith("preference.soft."):
        items = prefs.hard if ".hard." in key else prefs.soft
        index = int(key.rsplit(".", 1)[1])
        if value is None:
            if index < len(items):
                items.pop(index)
        else:
            constraint = Constraint.model_validate(value)
            if index < len(items):
                items[index] = constraint
            elif index == len(items):
                items.append(constraint)
            else:
                raise WorkflowError(
                    f"槽序号 {index} 超出当前条目数（{len(items)}），请按顺序添加。", 422)
    elif key == "preference.tuition_cap":
        prefs.tuition_cap = value
    elif key == "preference.tuition_basis":
        prefs.tuition_basis = value
    elif key == "preference.risk_mix":
        prefs.risk_mix = dict(value) if value is not None else dict(DEFAULT_MIX)
    elif key == "preference.interests":
        prefs.interests = list(value or [])
    elif key == "preference.career":
        prefs.career = value or ""
    else:
        raise WorkflowError(f"未知槽键：{key}。", 422)


def _desired_slots(profile: Profile) -> list[dict]:
    """档案 → 期望活跃槽（迁移与档案同步共用；保留 Fact 的来源与确认状态）。"""
    slots: list[dict] = []

    def add(key: str, kind: str, label: str, value: Any,
            source: str = "考生确认", confirmed: bool = True) -> None:
        slots.append({"memory_key": key, "kind": kind, "label": label,
                      "value": value, "source": source, "confirmed": confirmed})

    if profile.first_subject is not None:
        add("fact.first_subject", "fact", _SLOT_LABELS["fact.first_subject"],
            profile.first_subject)
    if profile.electives:
        add("fact.electives", "fact", _SLOT_LABELS["fact.electives"], list(profile.electives))
    for field in ("score", "rank", "language"):
        fact = getattr(profile, field)
        if fact is not None:
            add(f"fact.{field}", "fact", _SLOT_LABELS[f"fact.{field}"],
                fact.model_dump(mode="json"), source=fact.source, confirmed=fact.confirmed)
    for subject, fact in profile.subject_scores.items():
        add(f"fact.subject_scores.{subject}", "fact", f"{subject}成绩",
            fact.model_dump(mode="json"), source=fact.source, confirmed=fact.confirmed)
    if profile.health:
        add("fact.health", "fact", _SLOT_LABELS["fact.health"], list(profile.health))
    if profile.qualifications:
        add("fact.qualifications", "fact", _SLOT_LABELS["fact.qualifications"],
            list(profile.qualifications))
    prefs = profile.preferences
    for index, constraint in enumerate(prefs.hard):
        add(f"preference.hard.{index}", "preference",
            constraint.label or f"硬条件{index + 1}", constraint.model_dump(mode="json"))
    for index, constraint in enumerate(prefs.soft):
        add(f"preference.soft.{index}", "preference",
            constraint.label or f"软偏好{index + 1}", constraint.model_dump(mode="json"))
    if prefs.tuition_cap is not None:
        add("preference.tuition_cap", "preference",
            _SLOT_LABELS["preference.tuition_cap"], prefs.tuition_cap)
    if prefs.tuition_basis is not None:
        add("preference.tuition_basis", "preference",
            _SLOT_LABELS["preference.tuition_basis"], prefs.tuition_basis)
    add("preference.risk_mix", "preference", _SLOT_LABELS["preference.risk_mix"],
        dict(prefs.risk_mix))
    add("preference.interests", "preference", _SLOT_LABELS["preference.interests"],
        list(prefs.interests))
    add("preference.career", "preference", _SLOT_LABELS["preference.career"], prefs.career)
    return slots


def _norm(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True)


# ---------- 检索（FTS5 可选，降级 LIKE） ----------

def ensure_fts(store: HebeiStore) -> bool:
    try:
        with store.connection(write=True) as connection:
            connection.execute(
                "CREATE VIRTUAL TABLE IF NOT EXISTS hebei_memory_search "
                "USING fts5(memory_id UNINDEXED, profile_id UNINDEXED, terms, "
                "tokenize='unicode61')")
        return True
    except sqlite3.OperationalError:
        return False


def _search_terms(text: str) -> list[str]:
    """ASCII 词 + 中文单字/双字切分，供 FTS5 unicode61 匹配。"""
    terms: list[str] = []
    for token in re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]+", text):
        if token.isascii():
            terms.append(token.lower())
        else:
            terms.extend(token)
            terms.extend(token[i:i + 2] for i in range(len(token) - 1))
    return list(dict.fromkeys(terms))[:512]


def _memory_text(memory: dict) -> str:
    value = memory["value"]
    value_text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return " ".join([memory["label"], memory["memory_key"] or "", value_text])


def _reindex(connection: sqlite3.Connection, memory: dict) -> None:
    try:
        connection.execute(
            "DELETE FROM hebei_memory_search WHERE memory_id = ?", (memory["id"],))
        if memory["status"] in ("active", "pending"):
            terms = _search_terms(_memory_text(memory))
            if terms:
                connection.execute(
                    "INSERT INTO hebei_memory_search (memory_id, profile_id, terms) "
                    "VALUES (?, ?, ?)",
                    (memory["id"], memory["profile_id"], " ".join(terms)))
    except sqlite3.OperationalError:
        pass  # FTS5 不可用：检索降级 LIKE


def _remove_index(connection: sqlite3.Connection, memory_id: str) -> None:
    try:
        connection.execute(
            "DELETE FROM hebei_memory_search WHERE memory_id = ?", (memory_id,))
    except sqlite3.OperationalError:
        pass


# ---------- 迁移（文档 3.3：一次性种子槽，保留来源与确认状态） ----------

def migrate_from_profiles(store: HebeiStore) -> int:
    flags = store.get_memory_settings()
    if flags.get("memory_migrated"):
        return 0
    with store.connection() as connection:
        count = connection.execute("SELECT COUNT(*) FROM hebei_memories").fetchone()[0]
        profiles = [
            Profile.model_validate_json(row[0])
            for row in connection.execute("SELECT payload FROM hebei_profiles ORDER BY rowid")
        ]
    if count or not profiles:
        return 0
    source = Path(store.path)
    if source.is_file():
        backup = source.with_name(source.name + ".pre-memory.bak")
        if not backup.exists():
            shutil.copy2(source, backup)  # 迁移前备份，可回滚
    seeded = 0
    with store.connection(write=True) as connection:
        if connection.execute("SELECT COUNT(*) FROM hebei_memories").fetchone()[0]:
            return 0  # 并发迁移已完成
        for profile in profiles:
            for slot in _desired_slots(profile):
                memory = _new_memory(
                    profile_id=profile.id, kind=slot["kind"],
                    memory_key=slot["memory_key"], label=slot["label"],
                    value=slot["value"], source=slot["source"],
                    confirmed=slot["confirmed"], status="active",
                )
                _insert(connection, memory)
                _audit(connection, profile.id, memory["id"], "migrate", "系统",
                       "档案迁移种子槽")
                seeded += 1
    store.save_memory_settings({"memory_migrated": True})
    return seeded


# ---------- 行与审计辅助 ----------

_COLUMNS = ("id, profile_id, kind, memory_key, label, value_json, source, confirmed, "
            "protected, status, superseded_by, created_at, updated_at")


def _row_to_memory(row) -> dict:
    return {
        "id": row[0], "profile_id": row[1], "kind": row[2], "memory_key": row[3],
        "label": row[4], "value": json.loads(row[5]), "source": row[6],
        "confirmed": bool(row[7]), "protected": bool(row[8]), "status": row[9],
        "superseded_by": row[10], "created_at": row[11], "updated_at": row[12],
    }


def _new_memory(*, profile_id: str, kind: str, memory_key: str | None, label: str,
                value: Any, source: str, confirmed: bool, status: str,
                protected: bool = False) -> dict:
    now = now_iso()
    return {
        "id": secrets.token_urlsafe(12), "profile_id": profile_id, "kind": kind,
        "memory_key": memory_key, "label": label, "value": value, "source": source,
        "confirmed": confirmed, "protected": protected, "status": status,
        "superseded_by": None, "created_at": now, "updated_at": now,
    }


def _insert(connection: sqlite3.Connection, memory: dict) -> None:
    connection.execute(
        "INSERT INTO hebei_memories (id, profile_id, kind, memory_key, label, value_json, "
        "source, confirmed, protected, status, superseded_by, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (memory["id"], memory["profile_id"], memory["kind"], memory["memory_key"],
         memory["label"], json.dumps(memory["value"], ensure_ascii=False),
         memory["source"], int(memory["confirmed"]), int(memory["protected"]),
         memory["status"], memory["superseded_by"], memory["created_at"],
         memory["updated_at"]))
    _reindex(connection, memory)


def _audit(connection: sqlite3.Connection, profile_id: str, memory_id: str,
           event: str, actor: str, reason: str = "") -> None:
    connection.execute(
        "INSERT INTO hebei_memory_audit (profile_id, memory_id, event, actor, reason, "
        "created_at) VALUES (?,?,?,?,?,?)",
        (profile_id, memory_id, event, actor, reason[:600], now_iso()))


def _load_profile(connection: sqlite3.Connection, profile_id: str) -> Profile:
    row = connection.execute(
        "SELECT payload FROM hebei_profiles WHERE id = ?", (profile_id,)).fetchone()
    if row is None:
        raise WorkflowError("找不到这个考生档案。", 404)
    return Profile.model_validate_json(row[0])


def _save_profile(connection: sqlite3.Connection, profile: Profile) -> None:
    connection.execute(
        "UPDATE hebei_profiles SET payload = ? WHERE id = ?",
        (profile.model_dump_json(), profile.id))


def _active_slot(connection: sqlite3.Connection, profile_id: str,
                 key: str) -> dict | None:
    row = connection.execute(
        f"SELECT {_COLUMNS} FROM hebei_memories "
        "WHERE profile_id = ? AND memory_key = ? AND status = 'active'",
        (profile_id, key)).fetchone()
    return _row_to_memory(row) if row else None


def _validate_slot_value(profile: Profile, key: str, value: Any) -> None:
    candidate = profile.model_copy(deep=True)
    _apply_slot(candidate, key, value)
    try:
        Profile.model_validate(candidate.model_dump())
    except ValidationError as error:
        raise WorkflowError(f"槽值不符合档案约束：{error.errors()[0]['msg']}", 422)


def _bump_projection(connection: sqlite3.Connection, profile: Profile,
                     key: str, value: Any) -> Profile:
    """应用槽值到档案并 bump 版本（旧审核按现有绑定失效）。"""
    _apply_slot(profile, key, value)
    try:
        validated = Profile.model_validate(profile.model_dump())
    except ValidationError as error:
        raise WorkflowError(f"槽值不符合档案约束：{error.errors()[0]['msg']}", 422)
    validated.bump()
    _save_profile(connection, validated)
    return validated


def _reindex_siblings(connection: sqlite3.Connection, profile_id: str,
                      prefix: str, removed_index: int) -> None:
    """删除 hard/soft 条目后，更高序号的活跃槽键顺延，保持键与投影一致。"""
    rows = connection.execute(
        "SELECT id, memory_key FROM hebei_memories "
        "WHERE profile_id = ? AND status = 'active' AND memory_key LIKE ? "
        "ORDER BY memory_key",
        (profile_id, prefix + ".%")).fetchall()
    for memory_id, key in rows:
        index = int(key.rsplit(".", 1)[1])
        if index > removed_index:
            new_key = f"{prefix}.{index - 1}"
            connection.execute(
                "UPDATE hebei_memories SET memory_key = ?, updated_at = ? WHERE id = ?",
                (new_key, now_iso(), memory_id))
            _audit(connection, profile_id, memory_id, "reindex", "系统",
                   f"槽序号顺延：{key} → {new_key}")


class MemoryService:
    def __init__(self, store: HebeiStore):
        self.store = store
        with store.connection() as connection:
            self.fts = connection.execute(
                "SELECT 1 FROM sqlite_master WHERE name = 'hebei_memory_search'"
            ).fetchone() is not None

    # ---------- 查询 ----------

    def get(self, memory_id: str) -> dict:
        with self.store.connection() as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_memories WHERE id = ?", (memory_id,)
            ).fetchone()
        if row is None:
            raise WorkflowError("找不到这条记忆。", 404)
        return _row_to_memory(row)

    def list_active(self, profile_id: str) -> list[dict]:
        with self.store.connection() as connection:
            rows = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_memories "
                "WHERE profile_id = ? AND status = 'active' "
                "ORDER BY kind, memory_key, rowid", (profile_id,)).fetchall()
        return [_row_to_memory(row) for row in rows]

    def list_memories(self, profile_id: str | None = None, q: str = "") -> dict:
        with self.store.connection() as connection:
            if profile_id:
                rows = connection.execute(
                    f"SELECT {_COLUMNS} FROM hebei_memories "
                    "WHERE status != 'deleted' AND profile_id = ? "
                    "ORDER BY kind, memory_key, rowid", (profile_id,)).fetchall()
            else:
                rows = connection.execute(
                    f"SELECT {_COLUMNS} FROM hebei_memories "
                    "WHERE status != 'deleted' ORDER BY kind, memory_key, rowid"
                ).fetchall()
            memories = [_row_to_memory(row) for row in rows]
            if q.strip():
                memories = self._filter_search(connection, memories, q.strip(), profile_id)
            labels = {
                row[0]: row[1] for row in connection.execute(
                    "SELECT id, json_extract(payload, '$.label') FROM hebei_profiles")
            }
        groups: dict[str, dict] = {}
        if profile_id:
            groups[profile_id] = {"profile_id": profile_id,
                                  "label": labels.get(profile_id, ""),
                                  "memories": [], "pending_count": 0}
        for memory in memories:
            group = groups.setdefault(memory["profile_id"], {
                "profile_id": memory["profile_id"],
                "label": labels.get(memory["profile_id"], ""),
                "memories": [], "pending_count": 0,
            })
            group["memories"].append(memory)
            if memory["status"] == "pending":
                group["pending_count"] += 1
        return {
            "memories": memories,
            "groups": list(groups.values()),
            "pending_count": sum(1 for m in memories if m["status"] == "pending"),
        }

    def _filter_search(self, connection: sqlite3.Connection, memories: list[dict],
                       q: str, profile_id: str | None) -> list[dict]:
        if self.fts:
            terms = _search_terms(q)[:32]
            if terms:
                expression = " OR ".join('"' + t.replace('"', '""') + '"' for t in terms)
                try:
                    if profile_id:
                        rows = connection.execute(
                            "SELECT memory_id FROM hebei_memory_search "
                            "WHERE memory_search MATCH ? AND profile_id = ?",
                            (expression, profile_id)).fetchall()
                    else:
                        rows = connection.execute(
                            "SELECT memory_id FROM hebei_memory_search "
                            "WHERE memory_search MATCH ?", (expression,)).fetchall()
                    matched = {row[0] for row in rows}
                    return [m for m in memories if m["id"] in matched]
                except sqlite3.OperationalError:
                    pass
        needle = q.casefold()
        return [m for m in memories if needle in _memory_text(m).casefold()]

    def audit(self, memory_id: str) -> list[dict]:
        with self.store.connection() as connection:
            if not connection.execute(
                "SELECT 1 FROM hebei_memories WHERE id = ?", (memory_id,)
            ).fetchone():
                raise WorkflowError("找不到这条记忆。", 404)
            rows = connection.execute(
                "SELECT id, profile_id, memory_id, event, actor, reason, created_at "
                "FROM hebei_memory_audit WHERE memory_id = ? ORDER BY id",
                (memory_id,)).fetchall()
        return [
            {"id": row[0], "profile_id": row[1], "memory_id": row[2], "event": row[3],
             "actor": row[4], "reason": row[5], "created_at": row[6]}
            for row in rows
        ]

    # ---------- 设置 ----------

    def settings(self) -> dict:
        flags = self.store.get_memory_settings()
        return {"memory_learning_enabled": bool(flags.get("memory_learning_enabled", True))}

    def save_settings(self, memory_learning_enabled: bool) -> dict:
        self.store.save_memory_settings(
            {"memory_learning_enabled": memory_learning_enabled})
        return self.settings()

    # ---------- 新建 ----------

    def create(self, data: MemoryCreate, *, actor: str = "用户") -> dict:
        _validate_key(data.kind, data.memory_key)
        if data.kind == "note":
            if not isinstance(data.value, str) or not data.value.strip():
                raise WorkflowError("笔记内容须为非空文本。", 422)
            if len(data.value) > 4000:
                raise WorkflowError("笔记内容不能超过 4000 字。", 422)
        value = _coerce_value(data.memory_key, data.value)
        with self.store.connection(write=True) as connection:
            profile = _load_profile(connection, data.profile_id)
            if data.kind != "note":
                _validate_slot_value(profile, data.memory_key, value)
                old = _active_slot(connection, data.profile_id, data.memory_key)
                if old is not None and not data.confirm:
                    error = WorkflowError(
                        "该槽已有活跃记忆，请编辑现有槽；如确认以新值取代，请携 confirm=true 重试。",
                        409)
                    error.needs_confirmation = True
                    error.summary = f"「{old['label']}」的当前值将被新值取代（历史保留）。"
                    error.existing_memory_id = old["id"]
                    raise error
                memory = _new_memory(
                    profile_id=data.profile_id, kind=data.kind,
                    memory_key=data.memory_key, label=data.label, value=value,
                    source=data.source, confirmed=data.confirmed, status="active",
                    protected=data.protected)
                if old is not None:
                    connection.execute(
                        "UPDATE hebei_memories SET status = 'superseded', "
                        "superseded_by = ?, updated_at = ? WHERE id = ?",
                        (memory["id"], now_iso(), old["id"]))
                    _audit(connection, data.profile_id, old["id"], "superseded",
                           actor, "新建取代")
                _insert(connection, memory)
                _audit(connection, data.profile_id, memory["id"], "create", actor,
                       "新建记忆")
                _bump_projection(connection, profile, data.memory_key, value)
            else:
                memory = _new_memory(
                    profile_id=data.profile_id, kind="note", memory_key=None,
                    label=data.label, value=data.value, source=data.source,
                    confirmed=data.confirmed, status="active", protected=data.protected)
                _insert(connection, memory)
                _audit(connection, data.profile_id, memory["id"], "create", actor,
                       "新建笔记")
        return memory

    # ---------- 编辑 ----------

    def update(self, memory_id: str, data: MemoryUpdate, *, actor: str = "用户") -> dict:
        fields = data.model_fields_set
        with self.store.connection(write=True) as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这条记忆。", 404)
            memory = _row_to_memory(row)
            if memory["status"] == "deleted":
                raise WorkflowError("这条记忆已删除。", 404)
            if memory["status"] == "superseded":
                raise WorkflowError("该记忆已被取代，请编辑当前活跃版本。", 409)
            label = data.label if "label" in fields and data.label is not None else memory["label"]
            protected = (data.protected if "protected" in fields and data.protected is not None
                         else memory["protected"])
            if "value" in fields and data.value is None:
                raise WorkflowError("值不能为空；如需清除请删除该记忆。", 422)
            value = (_coerce_value(memory["memory_key"], data.value)
                     if "value" in fields else memory["value"])
            value_changed = "value" in fields and _norm(value) != _norm(memory["value"])
            if not (value_changed or label != memory["label"] or protected != memory["protected"]):
                return memory
            profile = _load_profile(connection, memory["profile_id"])
            if memory["kind"] != "note":
                _validate_slot_value(profile, memory["memory_key"], value)
            if memory["kind"] == "note" or memory["status"] == "pending" or not value_changed:
                # note 原地编辑；pending 原地编辑；类型化槽仅改 label/protected 原地编辑
                connection.execute(
                    "UPDATE hebei_memories SET label = ?, value_json = ?, protected = ?, "
                    "updated_at = ? WHERE id = ?",
                    (label, json.dumps(value, ensure_ascii=False), int(protected),
                     now_iso(), memory_id))
                event = ("update" if value_changed or label != memory["label"]
                         else ("protect" if protected else "unprotect"))
                _audit(connection, memory["profile_id"], memory_id, event, actor,
                       "编辑记忆")
                memory.update(label=label, value=value, protected=protected,
                              updated_at=now_iso())
                _reindex(connection, memory)
                if memory["kind"] != "note" and memory["status"] == "active":
                    _bump_projection(connection, profile, memory["memory_key"], value)
                return memory
            # 类型化活跃槽改值 → 取代链：旧 superseded + superseded_by，新 active
            replacement = _new_memory(
                profile_id=memory["profile_id"], kind=memory["kind"],
                memory_key=memory["memory_key"], label=label, value=value,
                source=memory["source"], confirmed=True if actor == "用户" else memory["confirmed"],
                status="active", protected=protected)
            connection.execute(
                "UPDATE hebei_memories SET status = 'superseded', superseded_by = ?, "
                "updated_at = ? WHERE id = ?",
                (replacement["id"], now_iso(), memory_id))
            _insert(connection, replacement)
            _audit(connection, memory["profile_id"], memory_id, "superseded", actor,
                   "编辑取代：新值生效")
            _audit(connection, memory["profile_id"], replacement["id"], "create", actor,
                   "编辑取代")
            _bump_projection(connection, profile, memory["memory_key"], value)
            return replacement

    # ---------- 删除 ----------

    def delete(self, memory_id: str, *, actor: str = "用户", reason: str = "") -> dict:
        with self.store.connection(write=True) as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这条记忆。", 404)
            memory = _row_to_memory(row)
            if memory["status"] == "deleted":
                raise WorkflowError("这条记忆已删除。", 409)
            connection.execute(
                "UPDATE hebei_memories SET status = 'deleted', updated_at = ? WHERE id = ?",
                (now_iso(), memory_id))
            _audit(connection, memory["profile_id"], memory_id, "delete", actor,
                   reason or "删除记忆")
            _remove_index(connection, memory_id)
            if memory["status"] == "active" and memory["kind"] != "note":
                profile = _load_profile(connection, memory["profile_id"])
                _bump_projection(connection, profile, memory["memory_key"], None)
                key = memory["memory_key"]
                if key.startswith("preference.hard.") or key.startswith("preference.soft."):
                    prefix, _, index = key.rpartition(".")
                    _reindex_siblings(connection, memory["profile_id"], prefix, int(index))
            memory["status"] = "deleted"
        return memory

    # ---------- 待核对：确认 / 拒绝 ----------

    def confirm(self, memory_id: str, action: str = "confirm", *,
                actor: str = "用户", reason: str = "") -> dict:
        if action not in ("confirm", "reject"):
            raise WorkflowError("action 须为 confirm 或 reject。", 422)
        with self.store.connection(write=True) as connection:
            row = connection.execute(
                f"SELECT {_COLUMNS} FROM hebei_memories WHERE id = ?", (memory_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这条记忆。", 404)
            memory = _row_to_memory(row)
            if memory["status"] != "pending":
                raise WorkflowError("只有待核对记忆可以确认或拒绝。", 409)
            if action == "reject":
                connection.execute(
                    "UPDATE hebei_memories SET status = 'deleted', updated_at = ? "
                    "WHERE id = ?", (now_iso(), memory_id))
                _audit(connection, memory["profile_id"], memory_id, "reject", actor,
                       reason or "本人拒绝候选")
                _remove_index(connection, memory_id)
                memory["status"] = "deleted"
                return memory
            profile = _load_profile(connection, memory["profile_id"])
            if memory["kind"] != "note":
                old = _active_slot(connection, memory["profile_id"], memory["memory_key"])
                if old is not None:
                    connection.execute(
                        "UPDATE hebei_memories SET status = 'superseded', "
                        "superseded_by = ?, updated_at = ? WHERE id = ?",
                        (memory_id, now_iso(), old["id"]))
                    _audit(connection, memory["profile_id"], old["id"], "superseded",
                           actor, "待核对确认取代")
                connection.execute(
                    "UPDATE hebei_memories SET status = 'active', confirmed = 1, "
                    "updated_at = ? WHERE id = ?", (now_iso(), memory_id))
                _audit(connection, memory["profile_id"], memory_id, "confirm", actor,
                       reason or "本人确认生效")
                _bump_projection(connection, profile, memory["memory_key"], memory["value"])
            else:
                connection.execute(
                    "UPDATE hebei_memories SET status = 'active', confirmed = 1, "
                    "updated_at = ? WHERE id = ?", (now_iso(), memory_id))
                _audit(connection, memory["profile_id"], memory_id, "confirm", actor,
                       reason or "本人确认生效")
            memory.update(status="active", confirmed=True, updated_at=now_iso())
            _reindex(connection, memory)
        return memory

    # ---------- 自动学习候选（仅落 pending，不自动生效） ----------

    def add_pending(self, *, profile_id: str, kind: str, memory_key: str | None,
                    label: str, value: Any, reason: str, actor: str = "模型") -> dict | None:
        _validate_key(kind, memory_key)
        value = _coerce_value(memory_key, value)
        with self.store.connection(write=True) as connection:
            profile = _load_profile(connection, profile_id)
            if kind != "note":
                _validate_slot_value(profile, memory_key, value)
                old = _active_slot(connection, profile_id, memory_key)
                if old is not None:
                    if old["protected"]:
                        return None  # protected 槽不被自动学习覆盖
                    if _norm(old["value"]) == _norm(value):
                        return None  # 同键同值去重
                if connection.execute(
                    "SELECT 1 FROM hebei_memories WHERE profile_id = ? AND memory_key = ? "
                    "AND status = 'pending' AND value_json = ?",
                    (profile_id, memory_key, json.dumps(value, ensure_ascii=False))
                ).fetchone():
                    return None  # 已有相同待核对候选
            else:
                if not reason or not reason.strip():
                    return None  # note 候选需 reason
                if not isinstance(value, str) or not value.strip():
                    return None
                if connection.execute(
                    "SELECT 1 FROM hebei_memories WHERE profile_id = ? AND kind = 'note' "
                    "AND status IN ('active', 'pending') AND value_json = ?",
                    (profile_id, json.dumps(value, ensure_ascii=False))
                ).fetchone():
                    return None
            memory = _new_memory(
                profile_id=profile_id, kind=kind, memory_key=memory_key, label=label,
                value=value, source="模型提取", confirmed=False, status="pending")
            _insert(connection, memory)
            _audit(connection, profile_id, memory["id"], "extract", actor, reason)
        return memory

    # ---------- 档案 → 记忆投影同步（档案 PUT / 对话录入共用） ----------

    def sync_from_profile(self, profile: Profile,
                          connection: sqlite3.Connection) -> None:
        """在调用方写事务内把活跃槽与档案对齐；不额外 bump（调用方已 bump）。"""
        rows = connection.execute(
            f"SELECT {_COLUMNS} FROM hebei_memories "
            "WHERE profile_id = ? AND status = 'active' AND memory_key IS NOT NULL",
            (profile.id,)).fetchall()
        existing = {row[3]: _row_to_memory(row) for row in rows}
        desired = _desired_slots(profile)
        desired_keys = set()
        for slot in desired:
            key = slot["memory_key"]
            desired_keys.add(key)
            old = existing.get(key)
            if old is None:
                memory = _new_memory(
                    profile_id=profile.id, kind=slot["kind"], memory_key=key,
                    label=slot["label"], value=slot["value"], source=slot["source"],
                    confirmed=slot["confirmed"], status="active")
                _insert(connection, memory)
                _audit(connection, profile.id, memory["id"], "create", "系统",
                       "档案同步")
            elif (_norm(old["value"]) != _norm(slot["value"])
                  or old["label"] != slot["label"] or old["source"] != slot["source"]
                  or old["confirmed"] != slot["confirmed"]):
                replacement = _new_memory(
                    profile_id=profile.id, kind=slot["kind"], memory_key=key,
                    label=slot["label"], value=slot["value"], source=slot["source"],
                    confirmed=slot["confirmed"], status="active",
                    protected=old["protected"])
                connection.execute(
                    "UPDATE hebei_memories SET status = 'superseded', superseded_by = ?, "
                    "updated_at = ? WHERE id = ?",
                    (replacement["id"], now_iso(), old["id"]))
                _insert(connection, replacement)
                _audit(connection, profile.id, old["id"], "superseded", "系统",
                       "档案同步取代")
                _audit(connection, profile.id, replacement["id"], "create", "系统",
                       "档案同步")
        for key, old in existing.items():
            if key not in desired_keys:
                connection.execute(
                    "UPDATE hebei_memories SET status = 'deleted', updated_at = ? "
                    "WHERE id = ?", (now_iso(), old["id"]))
                _audit(connection, profile.id, old["id"], "delete", "系统",
                       "档案字段已清空")
                _remove_index(connection, old["id"])
