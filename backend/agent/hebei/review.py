"""独立审核引擎：阻断 / 待核验 / 风险 / 通过。

审核报告绑定考生档案版本、方案版本、招生快照与规则版本；
修改任一影响资格或顺序的内容后须重新审核，旧审核由绑定校验失效。
"""
import secrets

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    Plan, Profile, ReviewItem, ReviewReport,
)
from backend.agent.hebei.recommend import check_eligibility, compute_reference, student_rank
from backend.agent.hebei.rules import MAX_CHOICES, RULES_VERSION, TIERS, check_scope
from backend.agent.hebei.store import HebeiStore


def reason_code(check, evidence):
    if check == "关键条件缺证据":
        if evidence.startswith("计划关键字段待核验"):
            return "plan_fields"
        if evidence.startswith("计划数缺失"):
            return "quota_missing"
        return None
    if check in ("单年大幅变动", "跨年波动", "专业类分流", "历史参考不足"):
        return {"单年大幅变动": "annual_change", "跨年波动": "volatility",
                "专业类分流": "major_split", "历史参考不足": "history_missing"}[check]
    return None


def review_status(plan, profile, catalog, report):
    if not plan.version().items:
        return "空方案"
    if report is None:
        return "未审核"
    if report.plan_id != plan.id or report.plan_version != plan.current_version:
        return "方案或版本已变化"
    if report.profile_version != profile.version:
        return f"档案已从第 {report.profile_version} 版更新到第 {profile.version} 版"
    if report.snapshot_id != catalog.digest:
        return "数据快照已变化"
    if report.rules_version != RULES_VERSION:
        return "规则版本已变化"
    if report.blocked:
        return "含阻断"
    if report.pending:
        return "待核验"
    return "已审核"


def review_plan(catalog: HebeiCatalog, store: HebeiStore, profile: Profile,
                plan: Plan, version_number: int | None = None) -> ReviewReport:
    version = plan.version(version_number)
    items: list[ReviewItem] = []

    def add(check: str, severity: str, evidence: str, suggestion: str = "",
            row: int | None = None, rule_source: str = "") -> None:
        items.append(ReviewItem(
            reason_code=reason_code(check, evidence),
            check=check, row=row, severity=severity, evidence=evidence,
            suggestion=suggestion, rule_source=rule_source or RULES_VERSION,
        ))

    if not version.items:
        from .models import WorkflowError
        raise WorkflowError("方案没有志愿，请先补充条目再审核。", 422)
    # 1. 批次、代码与序号
    try:
        check_scope(plan.batch, plan.round)
        add("批次与轮次", "通过", f"{plan.batch} · {plan.round}，每轮上限 {MAX_CHOICES} 条。")
    except ValueError as error:
        add("批次与轮次", "阻断", str(error))
    if len(version.items) > MAX_CHOICES:
        add("志愿上限", "阻断", f"当前 {len(version.items)} 条，超过当年上限 {MAX_CHOICES} 条。",
            f"移除第 {MAX_CHOICES + 1} 条及以后的条目。")
    seen: dict[tuple[str, str], int] = {}
    for index, item in enumerate(version.items, 1):
        record = catalog.get_plan(item.plan_id)
        if record is None or record.college_code != item.college_code or record.major_code != item.major_code:
            add("代号存在", "阻断",
                f"院校代号 {item.college_code} / 专业代号 {item.major_code} 不在当前快照的"
                f"{plan.batch}{plan.first_subject}计划中。",
                "核对当年计划册代号，或移除该条。", row=index)
            continue
        if record.batch != plan.batch or record.first_subject != plan.first_subject:
            add("批次匹配", "阻断", "该计划不属于当前批次或科类。", row=index)
        if plan.round not in record.rounds:
            add("轮次匹配", "阻断", f"该计划未出现在{plan.round}，征集须使用该轮缺额计划。", row=index)
        if record.status == "withdrawn":
            add("计划有效", "阻断", "计划已撤回。", "移除或替换该条。", row=index)
        key = (item.college_code, item.major_code)
        if key in seen:
            add("重复项", "阻断", f"与第 {seen[key]} 条重复。", "移除重复条目。", row=index)
        else:
            seen[key] = index
    if version.items and len(version.items) <= MAX_CHOICES:
        add("序号连续", "通过", f"1–{len(version.items)} 顺序连续，无缺号。")

    # 2. 计划与章程条件（逐条资格复核）
    rank, rank_basis = student_rank(catalog, profile)
    for index, item in enumerate(version.items, 1):
        record = catalog.get_plan(item.plan_id)
        if record is None:
            continue
        candidate = check_eligibility(record, profile)
        for reason in candidate.blocked_reasons:
            add("硬规则冲突", "阻断", reason, "移除该条或补齐资格后重新审核。", row=index,
                rule_source="、".join(candidate.source_ids))
        for reason in candidate.pending_reasons:
            add("关键条件缺证据", "待核验", reason, "请核对招生来源并重新审核，正式填报由本人完成。",
                row=index, rule_source="、".join(candidate.source_ids))
        reference = compute_reference(catalog, record, plan.round, rank)
        if candidate.eligibility == "可填" and not reference.sufficient:
            add("历史参考不足", "风险", reference.basis,
                "建议补充可比年度数据或人工阅知后继续。", row=index)
        if reference.volatility:
            add("跨年波动", "风险", reference.volatility, "关注位次波动，谨慎排序。", row=index)
        if len(reference.per_year) >= 2:
            values = [
                entry.get("rank") or entry.get("rank_low")
                for entry in reference.per_year
                if entry.get("rank") or entry.get("rank_low")
            ]
            if values and max(values) > min(values) * 1.5:
                add("单年大幅变动", "风险",
                    f"可比年度位次区间 {min(values):,}–{max(values):,}，波动较大。",
                    "核对计划数变化与大小年因素。", row=index)
        if "类" in record.major and "分流" not in record.notes:
            add("专业类分流", "风险", f"「{record.major}」为专业类，分流说明未确定。",
                "向院校核实专业类组成与分流规则。", row=index)

    # 3. 结构与参考风险
    tier_counts = {tier: sum(1 for item in version.items if item.tier == tier) for tier in TIERS}
    total = len(version.items)
    if total:
        for tier, count in tier_counts.items():
            if count / total > 0.6:
                add("梯度集中", "风险", f"{tier}档 {count}/{total} 条，梯度过度集中。",
                    "调整档位比例，分散风险。")
        if tier_counts["保"] + tier_counts["垫"] == 0:
            add("缺少保底", "风险", "方案中没有保/垫档条目。", "补充保底志愿。")
        if total < 10:
            add("候选偏少", "风险", f"仅 {total} 条志愿，容错空间小。",
                "可放宽偏好或增加目标条数。")
    if profile.rank is None or not profile.rank.confirmed:
        add("位次确认", "待核验", f"考生位次未本人确认（{rank_basis}）。",
            "在档案中核对并确认位次。")

    # 4. 快照与版本绑定
    if version.snapshot_id != catalog.digest:
        add("数据快照更新", "待核验",
            "方案生成时的快照与当前快照不一致，受影响条目须重新匹配。",
            "重新生成或逐条核对后重新审核。")
    if version.profile_version != profile.version:
        add("档案版本更新", "风险", "档案在方案生成后已修改，资格结论以本次审核为准。")

    report = ReviewReport(
        review_id=secrets.token_urlsafe(16), plan_id=plan.id, plan_version=version.version,
        profile_version=profile.version, snapshot_id=catalog.digest, rules_version=RULES_VERSION,
        items=items,
    )
    store.save_review(report)
    return report


def review_current(store: HebeiStore, plan: Plan) -> ReviewReport | None:
    """取绑定当前版本的最近审核；绑定不一致视为失效。"""
    report = store.latest_review(plan.id, plan.current_version)
    if report is None:
        return None
    if report.rules_version != RULES_VERSION:
        return None
    return report
