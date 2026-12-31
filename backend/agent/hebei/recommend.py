"""推荐引擎：先校验可填资格，再计算历史位次参考，分档排序生成有序方案。

口径（执行方案第四节）：
- 位次差比例 = (参考位次 - 考生位次) / 参考位次；
- 至少两个可比历史年度，取各年位次区间靠前端或已公布准确位次的中位数作参考；
- 冲 [-10%, 0)、稳 [0, 8%)、保 [8%, 20%)、垫 [20%, +∞)；
- 有可比年度参考位次比考生位次靠前时，保/垫降为稳并标出波动依据；
- 数据不足标注「参考不足」，可人工选入合格草稿；
- 默认混合比例 冲20% 稳35% 保30% 垫15%，按目标数量分配。
"""
import statistics
from typing import Any, Literal

from pydantic import BaseModel, Field

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    Constraint, Plan, PlanItem, PlanRecord, Profile, WorkflowError, now_iso,
)
from backend.agent.hebei.rules import (
    DEFAULT_MIX, ENABLED_NATURES, MAX_CHOICES, RULES_VERSION, TIERS,
    check_scope, elective_satisfied, rank_ratio, tier_of_ratio,
)
from backend.agent.hebei.store import HebeiStore

Eligibility = Literal["可填", "禁报", "待核验"]


class Reference(BaseModel):
    years: list[int] = Field(default_factory=list)
    per_year: list[dict[str, Any]] = Field(default_factory=list)
    reference_rank: int | None = None
    ratio: float | None = None
    tier: str | None = None
    volatility: str = ""
    basis: str = ""
    sufficient: bool = False
    source_ids: list[str] = Field(default_factory=list)


class Candidate(BaseModel):
    plan: PlanRecord
    eligibility: Eligibility
    hit_conditions: list[str] = Field(default_factory=list)
    blocked_reasons: list[str] = Field(default_factory=list)
    pending_reasons: list[str] = Field(default_factory=list)
    reference: Reference | None = None
    tier: str | None = None
    matched_soft: list[str] = Field(default_factory=list)
    soft_score: int = 0
    college_history: list[dict[str, Any]] = Field(default_factory=list)
    source_ids: list[str] = Field(default_factory=list)


def student_rank(catalog: HebeiCatalog, profile: Profile) -> tuple[int | None, str]:
    """考生位次：已确认位次优先；只有分数时用当年同科类分段表靠后端保守试算。"""
    if profile.rank is not None and profile.rank.confirmed:
        return int(profile.rank.value), "本人已确认位次"
    if profile.score is not None and profile.score.confirmed and profile.first_subject:
        derived = catalog.conservative_rank(
            profile.year, profile.first_subject, int(profile.score.value)
        )
        if derived is not None:
            return derived, "按当年分段表同分区间靠后端保守试算，可在档案中更正"
    if profile.rank is not None:
        return None, "位次待本人确认"
    return None, "缺少位次或可换算的分数"


def check_eligibility(plan: PlanRecord, profile: Profile) -> Candidate:
    candidate = Candidate(plan=plan, eligibility="可填", source_ids=[plan.source_id])
    if plan.status == "withdrawn":
        candidate.eligibility = "禁报"
        candidate.blocked_reasons.append("该计划已撤回。")
        return candidate
    if plan.status == "pending":
        candidate.eligibility = "待核验"
        candidate.pending_reasons.append("计划关键字段待核验，暂不可填。")
    if plan.quota is None:
        if candidate.eligibility == "可填":
            candidate.eligibility = "待核验"
        candidate.pending_reasons.append("计划数缺失，待核验。")
    if plan.plan_nature not in ENABLED_NATURES:
        candidate.eligibility = "禁报"
        candidate.blocked_reasons.append(
            f"计划性质为「{plan.plan_nature}」，资格能力未启用；保留原文标记。"
        )
    if profile.first_subject and plan.first_subject != profile.first_subject:
        candidate.eligibility = "禁报"
        candidate.blocked_reasons.append("首选科目不符。")
    if len(profile.electives) == 2:
        if elective_satisfied(plan.elective_rule.type, list(plan.elective_rule.subjects),
                              list(profile.electives)):
            candidate.hit_conditions.append(
                "选科满足：" + (
                    "无再选要求" if plan.elective_rule.type == "无要求"
                    else plan.elective_rule.type + "（" + "、".join(plan.elective_rule.subjects) + "）"
                )
            )
        else:
            candidate.eligibility = "禁报"
            candidate.blocked_reasons.append(
                f"再选科目不符：要求{plan.elective_rule.type}"
                f"（{'、'.join(plan.elective_rule.subjects)}）。"
            )
    elif plan.elective_rule.type != "无要求":
        if candidate.eligibility == "可填":
            candidate.eligibility = "待核验"
        candidate.pending_reasons.append("档案再选科目未补齐，无法判定选科要求。")

    for restriction in plan.restrictions:
        if restriction.source_id:
            candidate.source_ids.append(restriction.source_id)
        if restriction.kind == "单科" and restriction.subject and restriction.min_score is not None:
            fact = profile.subject_scores.get(restriction.subject)
            if fact is None:
                if candidate.eligibility == "可填":
                    candidate.eligibility = "待核验"
                candidate.pending_reasons.append(
                    f"缺{restriction.subject}单科成绩，章程要求：{restriction.text}"
                )
            elif int(fact.value) < restriction.min_score:
                candidate.eligibility = "禁报"
                candidate.blocked_reasons.append(
                    f"{restriction.subject}单科 {fact.value} 低于要求 {restriction.min_score}。"
                )
            else:
                candidate.hit_conditions.append(f"{restriction.subject}单科达标")
        elif restriction.kind == "外语语种" and restriction.languages:
            if profile.language is None:
                if candidate.eligibility == "可填":
                    candidate.eligibility = "待核验"
                candidate.pending_reasons.append(f"缺外语语种信息：{restriction.text}")
            elif str(profile.language.value) not in restriction.languages:
                candidate.eligibility = "禁报"
                candidate.blocked_reasons.append(
                    f"外语语种「{profile.language.value}」不在允许范围（{'、'.join(restriction.languages)}）。"
                )
            else:
                candidate.hit_conditions.append("外语语种符合")
        elif restriction.kind == "体检" and restriction.blocked_health:
            conflicts = [item for item in profile.health if item in restriction.blocked_health]
            if conflicts:
                candidate.eligibility = "禁报"
                candidate.blocked_reasons.append(f"体检受限：{restriction.text}")
            elif not profile.health:
                if candidate.eligibility == "可填":
                    candidate.eligibility = "待核验"
                candidate.pending_reasons.append(f"缺体检结论：{restriction.text}")
            else:
                candidate.hit_conditions.append("体检结论无冲突")
        elif restriction.kind == "资格":
            if not profile.qualifications:
                if candidate.eligibility == "可填":
                    candidate.eligibility = "待核验"
                candidate.pending_reasons.append(f"资格待核验：{restriction.text}")
            else:
                candidate.hit_conditions.append("资格信息已录入，需对照原文复核")
        else:
            candidate.pending_reasons.append(f"限制条款需人工核对：{restriction.text}")
            if candidate.eligibility == "可填":
                candidate.eligibility = "待核验"
    return candidate


def compute_reference(catalog: HebeiCatalog, plan: PlanRecord, round_name: str,
                      rank: int | None) -> Reference:
    records = catalog.history_for(plan, round_name)
    reference = Reference(source_ids=[record.source_id for record in records])
    per_year: list[dict[str, Any]] = []
    values: list[int] = []
    for record in records:
        entry: dict[str, Any] = {
            "year": record.year, "level": record.level, "min_score": record.min_score,
            "source_id": record.source_id,
        }
        if record.college_code != plan.college_code or record.major_code != plan.major_code:
            entry["mapping"] = (
                f"跨年编号变更：{record.year} 年原始代号 {record.college_code}/{record.major_code}，"
                "按院校名称+专业名称联接（同批次同科类官方投档统计）。"
            )
        if record.rank is not None:
            entry["rank"] = record.rank
            entry["basis"] = "官方公布准确位次"
            values.append(record.rank)
        else:
            band = catalog.band_for_score(record.year, record.first_subject, record.min_score)
            if band is None:
                entry["basis"] = "缺少对应年份分段表，不参与分档"
            else:
                entry["rank_low"] = band["rank_low"]
                entry["rank_high"] = band["rank_high"]
                entry["basis"] = "投档最低分按同年同科类分段表换算，取区间靠前端"
                entry["rank_source_id"] = band["source_id"]
                reference.source_ids.append(band["source_id"])
                values.append(band["rank_low"])
        per_year.append(entry)
    reference.per_year = per_year
    reference.years = sorted({record.year for record in records})
    if not values or rank is None:
        reference.basis = "参考不足" if not values else "缺少考生位次，无法计算比例"
        return reference
    reference.reference_rank = int(statistics.median(values))
    reference.ratio = rank_ratio(reference.reference_rank, rank)
    reference.sufficient = len(values) >= 2
    if reference.sufficient:
        reference.tier = tier_of_ratio(reference.ratio)
        ahead_years = [entry["year"] for entry, value in zip(per_year, values) if value < rank]
        if ahead_years and reference.tier in ("保", "垫"):
            reference.volatility = (
                f"{'、'.join(str(year) for year in ahead_years)} 年参考位次比考生位次靠前，"
                "保/垫降为稳。"
            )
            reference.tier = "稳"
        reference.basis = (
            f"{len(values)} 个可比年度参考位次中位数 {reference.reference_rank:,}，"
            f"位次差比例 {reference.ratio:+.1%}。历史参考，非当年承诺。"
        )
    else:
        reference.basis = "仅一个可比年度，参考不足，可人工选入合格草稿。"
    return reference


def _soft_match(constraint: Constraint, plan: PlanRecord, profile: Profile) -> bool:
    values = constraint.value if isinstance(constraint.value, list) else [constraint.value]
    text_values = [str(value) for value in values]
    if constraint.field == "city":
        matched = plan.city in text_values or plan.province_of_college in text_values
    elif constraint.field == "college":
        matched = any(value in plan.college for value in text_values)
    elif constraint.field == "major_keyword":
        matched = any(value in plan.major for value in text_values)
    elif constraint.field == "tuition":
        if plan.tuition is None:
            return False
        cap = int(values[0])
        matched = plan.tuition <= cap if constraint.op == "lte" else plan.tuition >= cap
    elif constraint.field == "college_level":
        matched = any(value in plan.notes for value in text_values)
    elif constraint.field == "college_type":
        matched = any(value in plan.notes or value in plan.college for value in text_values)
    else:
        matched = False
    if constraint.op == "not_in":
        return not matched
    return matched


def score_soft(candidate: Candidate, profile: Profile) -> None:
    plan = candidate.plan
    prefs = profile.preferences
    matched: list[str] = []
    score = 0
    ordered = prefs.soft or [
        Constraint(field="major_keyword", value=list(prefs.interests), label="专业兴趣"),
        Constraint(field="city", value=[], label="地区"),
        Constraint(field="college", value=[], label="院校偏好"),
        Constraint(field="tuition", op="lte", value=prefs.tuition_cap or 0, label="费用"),
    ]
    for weight, constraint in enumerate(reversed(ordered), 1):
        if constraint.field == "major_keyword" and not constraint.value:
            if prefs.interests and any(
                interest in plan.major or interest in plan.notes for interest in prefs.interests
            ):
                matched.append("专业兴趣")
                score += weight * 3
            continue
        if constraint.field == "tuition" and not prefs.tuition_cap:
            continue
        if constraint.field in ("city", "college") and not constraint.value:
            continue
        if _soft_match(constraint, plan, profile):
            matched.append(constraint.label or constraint.field)
            score += weight * 3
    if prefs.career and prefs.career in plan.notes:
        matched.append("就业倾向")
        score += 2
    candidate.matched_soft = matched
    candidate.soft_score = score


def apply_hard(candidate: Candidate, profile: Profile) -> bool:
    """硬条件不满足则剔除；关键字段缺失时保留并转待核验。"""
    plan = candidate.plan
    for constraint in profile.preferences.hard:
        if constraint.field == "tuition":
            if plan.tuition is None:
                if candidate.eligibility == "可填":
                    candidate.eligibility = "待核验"
                candidate.pending_reasons.append("学费未知，无法核对学费硬条件。")
                continue
            cap = int(constraint.value)
            if constraint.op == "lte" and plan.tuition > cap:
                return False
            if constraint.op == "gte" and plan.tuition < cap:
                return False
        elif not _soft_match(constraint, plan, profile):
            return False
    return True


def build_candidates(catalog: HebeiCatalog, profile: Profile, batch: str,
                     round_name: str = "集中填报") -> list[Candidate]:
    check_scope(batch, round_name)
    if profile.first_subject is None:
        raise WorkflowError("请先在档案中确认首选科目（物理/历史）。", 422)
    rank, rank_basis = student_rank(catalog, profile)
    candidates = []
    for plan in catalog.plans_for(batch, profile.first_subject, round_name, include_pending=True):
        candidate = check_eligibility(plan, profile)
        candidate.reference = compute_reference(catalog, plan, round_name, rank)
        candidate.tier = candidate.reference.tier if candidate.eligibility == "可填" else None
        candidate.reference.basis = (candidate.reference.basis + "；" + rank_basis).strip("；")
        for record in catalog.college_history(plan, round_name):
            candidate.college_history.append({
                "year": record.year, "min_score": record.min_score, "rank": record.rank,
                "level": record.level, "source_id": record.source_id,
                "note": "院校级口径，不参与专业分档",
            })
        if apply_hard(candidate, profile):
            score_soft(candidate, profile)
            candidates.append(candidate)
    candidates.sort(key=lambda item: (
        -item.soft_score,
        item.reference.ratio is None if item.reference else True,
        abs(item.reference.ratio) if item.reference and item.reference.ratio is not None else 0,
        item.plan.plan_id,
    ))
    return candidates


def _allocate(candidates: list[Candidate], target: int, mix: dict[str, float],
              include_pending: bool = False) -> tuple[list[Candidate], dict]:
    allowed = ("可填", "待核验") if include_pending else ("可填",)
    usable = [
        item for item in candidates
        if item.eligibility in allowed and item.reference and item.reference.tier in TIERS
    ]
    quotas = {tier: int(target * mix[tier]) for tier in TIERS}
    remainder = target - sum(quotas.values())
    for tier in sorted(TIERS, key=lambda name: -mix[name]):
        if remainder <= 0:
            break
        quotas[tier] += 1
        remainder -= 1
    picked: list[Candidate] = []
    shortage: dict[str, int] = {}
    for tier in TIERS:
        pool = [
            item for item in usable
            if item.reference and item.reference.tier == tier and item not in picked
        ]
        chosen = pool[:quotas[tier]]
        picked.extend(chosen)
        if len(chosen) < quotas[tier]:
            shortage[tier] = quotas[tier] - len(chosen)
    return picked, shortage


def generate_plan(catalog: HebeiCatalog, store: HebeiStore, profile: Profile, *,
                  batch: str, round_name: str = "集中填报", name: str = "",
                  target_count: int = 96, mix: dict[str, float] | None = None,
                  locked: list[PlanItem] | None = None,
                  include_pending: bool = False, preview: bool = False) -> tuple[Plan, dict]:
    import secrets
    check_scope(batch, round_name)
    if not 1 <= target_count <= MAX_CHOICES:
        raise WorkflowError(f"目标条数须在 1–{MAX_CHOICES} 之间。", 422)
    if profile.first_subject is None:
        raise WorkflowError("请先在档案中确认首选科目。", 422)
    from .models import Preferences
    if mix is not None:
        try:
            mix = Preferences(risk_mix=mix).risk_mix
        except ValueError as exc:
            raise WorkflowError("冲、稳、保、垫比例须完整、非负且合计为 100%。", 422) from exc
    else:
        mix = dict(profile.preferences.risk_mix or DEFAULT_MIX)
    candidates = build_candidates(catalog, profile, batch, round_name)
    picked, shortage = _allocate(candidates, target_count, mix, include_pending)
    locked = locked or []
    locked_ids = {item.plan_id for item in locked}
    items = [item for item in locked]
    for candidate in picked:
        if candidate.plan.plan_id in locked_ids:
            continue
        plan = candidate.plan
        reason = "；".join(candidate.hit_conditions + candidate.matched_soft) or "符合可填条件"
        if candidate.eligibility == "待核验":
            reason += "；待核验条目（人工选入，补齐证据前不得正式代填）"
        items.append(PlanItem(
            plan_id=plan.plan_id, college_code=plan.college_code, major_code=plan.major_code,
            tier=candidate.reference.tier if candidate.reference else None,
            reason=reason,
            reference=candidate.reference.model_dump() if candidate.reference else None,
            source_ids=list(dict.fromkeys(candidate.source_ids)),
        ))
    items.sort(key=lambda item: (
        -next((c.soft_score for c in picked if c.plan.plan_id == item.plan_id), 0),
        item.plan_id,
    ))
    # 锁定条目保持原有相对顺序与位置。
    if locked:
        merged = [item for item in items if item.plan_id not in locked_ids]
        for original in locked:
            position = min(
                (index for index, item in enumerate(locked) if item.plan_id == original.plan_id),
                default=0,
            )
            merged.insert(min(position, len(merged)), original)
        items = merged
    items = items[:MAX_CHOICES]
    snapshot_id = catalog.digest
    plan = Plan(
        id=secrets.token_urlsafe(16), profile_id=profile.id,
        name=name or f"{batch}{round_name}方案", batch=batch, round=round_name,
        year=profile.year, first_subject=profile.first_subject,
    )
    summary = f"生成 {len(items)} 条志愿"
    if shortage:
        summary += "；缺额：" + "、".join(f"{tier}缺{count}条" for tier, count in shortage.items())
    plan.append_version(items, summary, profile.version, snapshot_id, RULES_VERSION)
    report = {
        "profile_version": profile.version,
        "target": target_count, "generated": len(items), "shortage": shortage,
        "mix": mix, "include_pending": include_pending,
        "tier_counts": {tier: sum(1 for item in items if item.tier == tier) for tier in TIERS},
        "insufficient_reference": sum(
            1 for item in candidates
            if item.eligibility == "可填" and item.reference and not item.reference.sufficient
        ),
        "pending_candidates": sum(1 for item in candidates if item.eligibility == "待核验"),
        "main_limits": _main_limits(candidates, shortage),
        "snapshot_id": snapshot_id, "rules_version": RULES_VERSION,
    }
    if not preview:
        if not items:
            limits = "；".join(report["main_limits"]) or "参考资料不足或筛选条件过严"
            raise WorkflowError(f"暂无可推荐志愿。{limits}。请查看候选或预览含待核验条目的讨论稿。", 422)
        store.save_new_plan(plan)
    return plan, report


def _main_limits(candidates: list[Candidate], shortage: dict) -> list[str]:
    if not shortage:
        return []
    reasons: dict[str, int] = {}
    for candidate in candidates:
        for reason in candidate.blocked_reasons + candidate.pending_reasons:
            key = reason.split("：")[0][:40]
            reasons[key] = reasons.get(key, 0) + 1
    top = sorted(reasons.items(), key=lambda pair: -pair[1])[:3]
    return [f"{reason}（{count} 条）" for reason, count in top]
