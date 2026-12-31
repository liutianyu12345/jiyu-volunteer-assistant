"""河北业务核心模型：来源、计划、分段表、投档记录、档案、方案、审核、浏览器任务。

所有代号一律字符串保存，保留前导零。方案编辑使用乐观版本号。
"""
from datetime import datetime, timezone
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.agent.hebei.rules import (
    DEFAULT_MIX, ELECTIVES, FIRST_SUBJECTS, MAX_CHOICES, TIERS,
    Batch, Elective, ElectiveRuleType, FirstSubject,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkflowError(Exception):
    def __init__(self, message: str, status_code: int = 409):
        super().__init__(message)
        self.status_code = status_code


# ---------- 来源与招生数据 ----------

class SourceRef(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=64)
    publisher: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=240)
    url: str = Field(min_length=1, max_length=600)
    published: str | None = None
    retrieved: str | None = None
    locator: str | None = Field(default=None, max_length=240)
    digest: str | None = None


class ElectiveRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: ElectiveRuleType = "无要求"
    subjects: list[Elective] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def check_subjects(self):
        if self.type == "无要求" and self.subjects:
            raise ValueError("无要求规则不应携带再选科目")
        if self.type != "无要求" and not self.subjects:
            raise ValueError("选科规则缺少科目")
        if self.type == "单科" and len(self.subjects) != 1:
            raise ValueError("单科规则只能有一门科目")
        if len(set(self.subjects)) != len(self.subjects):
            raise ValueError("选科规则科目重复")
        return self


class Restriction(BaseModel):
    """章程/计划中的限制条款：保留原文，机器可判字段可选。"""
    model_config = ConfigDict(extra="forbid")

    kind: Literal["单科", "外语语种", "体检", "资格", "其他"]
    text: str = Field(min_length=1, max_length=600)
    source_id: str | None = None
    subject: str | None = None          # 单科要求涉及的科目
    min_score: int | None = Field(default=None, ge=0, le=150)
    languages: list[str] | None = None  # 允许的外语语种
    blocked_health: list[str] | None = None  # 受限体检结论关键词


class PlanRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str = Field(min_length=1, max_length=64)
    college_code: str = Field(pattern=r"^\d{4}$")
    major_code: str = Field(pattern=r"^[0-9A-Z]{2}$")
    college: str = Field(min_length=1, max_length=80)
    major: str = Field(min_length=1, max_length=120)
    batch: Batch
    first_subject: FirstSubject
    elective_rule: ElectiveRule = Field(default_factory=ElectiveRule)
    quota: int | None = Field(default=None, gt=0, le=9999)
    duration: str = Field(default="4年", max_length=20)
    tuition: int | None = Field(default=None, ge=0, le=200000)  # 元/年
    campus: str = Field(default="", max_length=80)
    city: str = Field(default="", max_length=40)
    province_of_college: str = Field(default="", max_length=20)
    plan_nature: Literal["普通", "专项", "定向", "预科", "其他"] = "普通"
    restrictions: list[Restriction] = Field(default_factory=list)
    notes: str = Field(default="", max_length=600)
    source_id: str = Field(min_length=1)
    rounds: list[str] = Field(default_factory=lambda: ["集中填报"], min_length=1)
    status: Literal["active", "withdrawn", "pending"] = "active"

    @field_validator("rounds")
    @classmethod
    def check_rounds(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("轮次重复")
        return value


class SegmentRow(BaseModel):
    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=750)
    cumulative: int = Field(ge=1)
    same_count: int | None = Field(default=None, ge=0)


class SegmentTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2020, le=2100)
    first_subject: FirstSubject
    source_id: str
    rows: list[SegmentRow] = Field(min_length=1)
    coverage: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def check_rows(self):
        scores = [row.score for row in self.rows]
        if len(set(scores)) != len(scores):
            raise ValueError("分段表分数重复")
        return self


class HistoryRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2020, le=2100)
    first_subject: FirstSubject
    batch: Batch
    round: str = "集中填报"
    level: Literal["投档", "录取"]
    granularity: Literal["院校", "专业"]
    college_code: str | None = Field(default=None, pattern=r"^\d{4}$")
    college: str = Field(min_length=1, max_length=80)
    major_code: str | None = Field(default=None, pattern=r"^[0-9A-Z]{2}$")
    major: str | None = None
    min_score: int = Field(ge=0, le=750)
    rank: int | None = Field(default=None, ge=1)
    source_id: str
    rank_source_id: str | None = None


class SnapshotBundle(BaseModel):
    """导入用的完整快照包。"""
    model_config = ConfigDict(extra="forbid")

    year: int = Field(ge=2020, le=2100)
    province: Literal["河北"] = "河北"
    label: str = Field(default="", max_length=120)
    sources: dict[str, SourceRef]
    plans: list[PlanRecord] = Field(default_factory=list)
    segments: list[SegmentTable] = Field(default_factory=list)
    history: list[HistoryRecord] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_links(self):
        ids = set(self.sources)
        for plan in self.plans:
            if plan.source_id not in ids:
                raise ValueError(f"计划 {plan.plan_id} 缺少来源 {plan.source_id}")
            for restriction in plan.restrictions:
                if restriction.source_id and restriction.source_id not in ids:
                    raise ValueError(f"计划 {plan.plan_id} 限制条款缺少来源")
        for table in self.segments:
            if table.source_id not in ids:
                raise ValueError("分段表缺少来源")
        for record in self.history:
            if record.source_id not in ids or (
                record.rank_source_id and record.rank_source_id not in ids
            ):
                raise ValueError("投档记录缺少来源")
        keys = [(p.college_code, p.major_code, p.batch, p.first_subject) for p in self.plans]
        if len(set(keys)) != len(keys):
            raise ValueError("计划代号重复（同批次同科类）")
        return self


# ---------- 考生档案 ----------

FactSource = Literal["考生确认", "OCR", "对话录入"]


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    value: int | str
    source: FactSource
    confirmed: bool = False


class Constraint(BaseModel):
    """硬条件或软偏好条目。field 取值见推荐引擎。"""
    model_config = ConfigDict(extra="forbid")

    field: Literal["city", "college", "major_keyword", "tuition", "college_level", "college_type", "risk"]
    op: Literal["in", "not_in", "lte", "gte", "contains"] = "in"
    value: list[str] | int | str
    label: str = Field(default="", max_length=120)


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hard: list[Constraint] = Field(default_factory=list)
    soft: list[Constraint] = Field(default_factory=list)  # 顺序即优先级
    tuition_cap: int | None = Field(default=None, ge=0, le=2000000)
    tuition_basis: Literal["每年", "总预算"] | None = None
    risk_mix: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_MIX))
    interests: list[str] = Field(default_factory=list, max_length=12)
    career: str = Field(default="", max_length=60)

    @field_validator("risk_mix")
    @classmethod
    def check_mix(cls, value):
        if set(value) != set(TIERS):
            raise ValueError("风险档位必须为 冲/稳/保/垫")
        if any(not 0 <= v <= 1 for v in value.values()) or abs(sum(value.values()) - 1) > 0.001:
            raise ValueError("风险比例必须非负且合计为 1")
        return value


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    label: str = Field(min_length=1, max_length=40)
    version: int = 0
    year: int = 2026
    province: Literal["河北"] = "河北"
    first_subject: FirstSubject | None = None
    electives: list[Elective] = Field(default_factory=list, max_length=2)
    score: Fact | None = None
    rank: Fact | None = None
    subject_scores: dict[str, Fact] = Field(default_factory=dict)
    language: Fact | None = None
    health: list[str] = Field(default_factory=list, max_length=20)
    qualifications: list[str] = Field(default_factory=list, max_length=20)
    preferences: Preferences = Field(default_factory=Preferences)
    created_at: str = Field(default_factory=now_iso)

    @field_validator("electives")
    @classmethod
    def check_electives(cls, value):
        if len(set(value)) != len(value):
            raise ValueError("再选科目重复")
        return value

    def bump(self) -> None:
        self.version += 1


# ---------- 方案与版本 ----------

class PlanItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plan_id: str
    college_code: str = Field(pattern=r"^\d{4}$")
    major_code: str = Field(pattern=r"^[0-9A-Z]{2}$")
    locked: bool = False
    priority: Literal["优先", "普通", "备选"] = "普通"
    tier: str | None = None
    reason: str = Field(default="", max_length=600)
    reference: dict[str, Any] | None = None
    source_ids: list[str] = Field(default_factory=list)


class PlanVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: int = Field(ge=1)
    items: list[PlanItem] = Field(default_factory=list, max_length=MAX_CHOICES)
    change_summary: str = Field(default="", max_length=600)
    profile_version: int = 0
    snapshot_id: str = ""
    rules_version: str = ""
    created_at: str = Field(default_factory=now_iso)


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    profile_id: str
    name: str = Field(min_length=1, max_length=60)
    batch: Batch
    round: str = "集中填报"
    year: int = 2026
    first_subject: FirstSubject
    current_version: int = 1
    versions: list[PlanVersion] = Field(default_factory=list)
    created_at: str = Field(default_factory=now_iso)

    def version(self, number: int | None = None) -> PlanVersion:
        target = self.current_version if number is None else number
        for item in self.versions:
            if item.version == target:
                return item
        raise WorkflowError(f"找不到方案版本 {target}。", 404)

    def append_version(self, items: list[PlanItem], summary: str, profile_version: int,
                       snapshot_id: str, rules_version: str) -> PlanVersion:
        if len(items) > MAX_CHOICES:
            raise WorkflowError(f"每轮最多 {MAX_CHOICES} 条志愿，当前 {len(items)} 条。", 422)
        version = PlanVersion(
            version=self.current_version + 1 if self.versions else 1,
            items=items, change_summary=summary, profile_version=profile_version,
            snapshot_id=snapshot_id, rules_version=rules_version,
        )
        self.versions.append(version)
        self.current_version = version.version
        return version


# ---------- 审核 ----------

Severity = Literal["阻断", "待核验", "风险", "通过"]


class ReviewItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason_code: str | None = None
    check: str = Field(max_length=80)
    row: int | None = None
    severity: Severity
    rule_source: str = Field(default="", max_length=240)
    evidence: str = Field(default="", max_length=800)
    suggestion: str = Field(default="", max_length=400)


class ReviewReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review_id: str
    plan_id: str
    plan_version: int
    profile_version: int
    snapshot_id: str
    rules_version: str
    created_at: str = Field(default_factory=now_iso)
    items: list[ReviewItem] = Field(default_factory=list)

    def count(self, severity: str) -> int:
        return sum(1 for item in self.items if item.severity == severity)

    @property
    def blocked(self) -> bool:
        return self.count("阻断") > 0

    @property
    def pending(self) -> bool:
        return self.count("待核验") > 0

    @property
    def usable_for_mock(self) -> bool:
        return not self.blocked

    @property
    def usable_for_official(self) -> bool:
        return not self.blocked and not self.pending


# ---------- 浏览器任务 ----------

TaskMode = Literal["内置模拟", "第三方演练", "河北正式"]
TaskState = Literal[
    "待授权", "等待本人登录", "定位并核实", "填写", "回读",
    "待本人提交", "结果待核实", "已核实", "已暂停", "已停止",
]


class RowReadback(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order: int
    expected_college: str | None = None
    expected_major: str | None = None
    actual_college: str | None = None
    actual_major: str | None = None
    matches: bool = False
    site_feedback: str = ""


class TaskReceipt(BaseModel):
    model_config = ConfigDict(extra="forbid")

    number: str
    submitted_at: str
    rows: list[RowReadback]
    plan_version: int


class BrowserTask(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    profile_id: str
    plan_id: str
    plan_version: int
    review_id: str
    mode: TaskMode = "内置模拟"
    target_url: str = ""
    state: TaskState = "待授权"
    pause_reason: str = ""
    filled: int = 0
    total: int = 0
    current_row: int | None = None
    rows: list[RowReadback] = Field(default_factory=list)
    receipt: TaskReceipt | None = None
    authorized_version: int | None = None
    approval_hash: str | None = None
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)


# ---------- 导出与设置 ----------

class ExportRecord(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    plan_id: str
    plan_version: int
    format: Literal["xlsx", "pdf"]
    anonymized: bool = True
    discussion_draft: bool = False
    binding: dict[str, Any] | None = None
    hide_scores: bool = True
    path: str = ""
    created_at: str = Field(default_factory=now_iso)


class ModelSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(default="openai-compat", max_length=40)
    base_url: str = Field(default="", max_length=300)
    model: str = Field(default="", max_length=120)
    enabled: bool = False
    send_minimal_context: bool = True
    has_key: bool = False
    key_mask: str = ""
    last_test: dict[str, Any] | None = None
