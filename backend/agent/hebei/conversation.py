"""河北对话编排：自然语言 → 结构化命令（Pydantic 校验）→ 应用执行。

模型可用时由 OpenAI 兼容接口产出命令 JSON；不可用或出错时回退本地规则解析，
保留用户原话与当前草稿。涉及院校/专业/规则时由本地目录解析标识；
入参缺失或所指不清时返回待追问项，不擅自执行。
"""
import json
import re
import unicodedata
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, ValidationError

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    Constraint, Fact, Plan, PlanItem, Preferences, Profile, WorkflowError,
)
from backend.agent.hebei.planops import ChangeAction, diff_items, needs_confirmation
from backend.agent.hebei.rules import ELECTIVES, MAX_CHOICES, TIERS, elective_satisfied, rounds_of
from backend.agent.hebei.store import HebeiStore

Intent = Literal[
    "update_profile", "set_preferences", "query_candidates", "generate_plan",
    "edit_plan", "compare_plans", "review_plan", "restore_version",
    "copy_plan", "export", "start_fill", "help",
]


class Command(BaseModel):
    intent: Intent
    params: dict[str, Any] = Field(default_factory=dict)


SCORE_PATTERN = re.compile(
    r"(?:高考总成绩|高考总分|总成绩|总分|高考成绩|高考考了|我考了|考了)(?:为|是|[:：=\s])*([0-9]{2,3})(?![0-9.])"
)
RANK_PATTERN = re.compile(
    r"(?:全省位次|省内排名|全省排名|位次|排名|名次)(?:为|是|[:：=\s])*第?\s*([0-9]+(?:[,，][0-9]{3})*)(?![0-9.])"
)
RANK_WAN = re.compile(r"(?:位次|排名)(?:大约|大概|是|为|[:\s])*([0-9]{1,3}(?:\.[0-9]{1,4})?)\s*万")
INTEREST_ALIASES = {
    "编程": "计算机", "代码": "计算机", "软件": "计算机", "人工智能": "人工智能",
    "数据分析": "数据", "大数据": "数据", "医学": "医学", "护理": "护理",
    "画画": "设计", "设计": "设计", "写作": "汉语言", "文学": "汉语言",
    "机械": "机械", "电路": "电子", "机器人": "自动化",
}
HEBEI_CITIES = (
    "石家庄", "唐山", "秦皇岛", "邯郸", "邢台", "保定", "张家口", "承德", "沧州", "廊坊", "衡水",
)


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


FieldName = Literal["score", "rank"]


def score_values(text: str) -> dict[FieldName, set[int]]:
    text = normalize(text)
    values: dict[FieldName, set[int]] = {}
    for field, pattern, low, high in (
        ("score", SCORE_PATTERN, 0, 900), ("rank", RANK_PATTERN, 1, 9_999_999),
    ):
        matches = set()
        for match in pattern.findall(text):
            digits = match.replace(",", "").replace("，", "")
            if len(digits) <= len(str(high)) and low <= int(digits) <= high:
                matches.add(int(digits))
        values[field] = matches
    wan = RANK_WAN.search(text)
    if wan:
        rank = int(Decimal(wan[1]) * 10000)
        if 1 <= rank <= 9_999_999:
            values["rank"].add(rank)
    return values


def _batch_in(text: str) -> str | None:
    if re.search(r"本科", text):
        return "本科批"
    if re.search(r"专科|高职", text):
        return "专科批"
    return None


def _round_in(text: str) -> str:
    match = re.search(r"征集\s*([一二三1-3])", text)
    if match:
        index = {"一": 1, "二": 2, "三": 3}.get(match[1], match[1])
        return f"征集{index}"
    return "集中填报"


def _selected_round(text: str, batch: str, provided: str | None, previous: str | None) -> str:
    if "征集" in text:
        return _round_in(text)
    if "集中填报" in text:
        return "集中填报"
    if provided:
        return provided
    rounds = rounds_of(batch)
    return previous if previous in rounds else rounds[0]


def _count_in(text: str) -> int | None:
    match = re.search(r"([0-9]{1,3})\s*条", text)
    if match:
        return min(int(match[1]), MAX_CHOICES)
    if "九十六" in text:
        return 96
    return None


def _money_in(text: str) -> int | None:
    match = re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(万|千)?\s*(?:元|块)?", text)
    if not match:
        return None
    value = Decimal(match[1])
    if match[2] == "万":
        value *= 10000
    elif match[2] == "千":
        value *= 1000
    return int(value)


def resolve_plan(store: HebeiStore, profile_id: str, text: str,
                 current_plan_id: str | None) -> tuple[Plan | None, str | None]:
    """按名称/批次解析所指方案；所指不清返回待追问。"""
    plans = store.list_plans(profile_id)
    if not plans:
        return None, None
    named = [plan for plan in plans if plan.name and plan.name in text]
    if len(named) == 1:
        return named[0], None
    if len(named) > 1:
        return None, "你想操作哪一份方案？" + "、".join(plan.name for plan in named)
    batch = _batch_in(text)
    if batch:
        matched = [plan for plan in plans if plan.batch == batch]
        if len(matched) == 1:
            return matched[0], None
        if len(matched) > 1:
            return None, f"{batch}有多份方案：" + "、".join(plan.name for plan in matched) + "，你指哪一份？"
    if current_plan_id:
        current = next((plan for plan in plans if plan.id == current_plan_id), None)
        if current:
            return current, None
    if len(plans) == 1:
        return plans[0], None
    return None, "你想操作哪一份方案？" + "、".join(plan.name for plan in plans)


CN_NUM = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
          "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _normalize_money(text: str) -> str:
    """把「一万」「五千」等中文金额转成数字，便于统一解析。"""
    def replace(match: re.Match) -> str:
        word = match[1]
        if word == "十":
            value = 10
        elif word.startswith("十"):
            value = 10 + CN_NUM.get(word[1:], 0)
        elif word.endswith("十"):
            value = CN_NUM.get(word[0], 0) * 10
        else:
            value = CN_NUM.get(word, 0)
        return f"{value}{match[2]}"

    return re.sub(r"([一二两三四五六七八九十]{1,3})(万|千)", replace, text)


def parse_message(text: str, profile: Profile, plan: Plan | None,
                  context_batch: str | None = None) -> tuple[list[Command], list[str]]:
    """本地规则解析：返回命令与待追问项。"""
    text = _normalize_money(text)
    commands: list[Command] = []
    questions: list[str] = []

    # 档案事实
    facts: dict[str, Any] = {}
    scores = set(SCORE_PATTERN.findall(text))
    if len(scores) == 1:
        facts["score"] = {"value": int(next(iter(scores))), "source": "对话录入", "confirmed": True}
    elif len(scores) > 1:
        questions.append("检测到多个可能的总分，请确认最终总分。")
    ranks = {int(value.replace(",", "").replace("，", "")) for value in RANK_PATTERN.findall(text)}
    wan = RANK_WAN.search(text)
    if wan:
        ranks.add(int(Decimal(wan[1]) * 10000))
    if len(ranks) == 1:
        facts["rank"] = {"value": next(iter(ranks)), "source": "对话录入", "confirmed": True}
    elif len(ranks) > 1:
        questions.append("检测到多个可能的位次，请确认最终位次。")
    if re.search(r"首选(?:科目)?(?:是|为|[:\s])?(物理|历史)|我是(物理|历史)|(物理|历史)类", text):
        match = re.search(r"(物理|历史)", text)
        facts["first_subject"] = match[1]
    electives = [
        name for name in ELECTIVES
        if name in text or (name == "思想政治" and "政治" in text)
    ]
    if electives and re.search(r"再选|选科|选了|我选", text):
        facts["electives"] = electives[:2]
    if facts:
        commands.append(Command(intent="update_profile", params={"patch": facts}))

    # 偏好：硬条件 vs 软偏好
    hard: list[dict] = []
    soft: list[dict] = []
    if re.search(r"只要河北|只留河北|必须河北|只报河北|不出省", text):
        hard.append({"field": "city", "op": "in", "value": ["河北", *HEBEI_CITIES], "label": "只要河北"})
    elif re.search(r"尽量留河北|优先河北|最好河北|倾向河北", text):
        soft.append({"field": "city", "op": "in", "value": ["河北", *HEBEI_CITIES], "label": "尽量留河北"})
    tuition_match = re.search(r"学费[^，。；]*?(?:低于|不超过|不高于|高于|以内|以下|控制在)?\s*([0-9]+(?:\.[0-9]+)?)\s*(万|千)?", text)
    if tuition_match and re.search(r"学费|预算", text):
        amount = _money_in(tuition_match[0])
        if amount:
            if re.search(r"每年|一年|学年|年学费", text):
                basis = "每年"
            elif re.search(r"总共|总预算|一共|四年", text):
                basis = "总预算"
            else:
                basis = None
                questions.append(f"学费上限 {amount:,} 元是按每年还是总预算？")
            if basis:
                cap = amount if basis == "每年" else amount // 4
                entry = {"field": "tuition", "op": "lte", "value": cap, "label": f"学费≤{cap}/年"}
                if re.search(r"剔除|去掉|排除|不要|高于.*剔除", text):
                    commands.append(Command(intent="edit_plan", params={
                        "actions": [{"op": "filter_remove", "field": "tuition", "threshold": cap}],
                    }))
                elif re.search(r"只要|必须|不超过|以内|以下|控制在|低于", text):
                    hard.append(entry)
                else:
                    soft.append(entry)
    interests = [
        canonical for word, canonical in INTEREST_ALIASES.items() if word in text
    ]
    if re.search(r"喜欢|感兴趣|想学", text) and interests:
        commands.append(Command(intent="set_preferences", params={"interests": interests}))
    if hard or soft:
        commands.append(Command(intent="set_preferences", params={"hard": hard, "soft": soft}))

    # 生成方案
    if re.search(r"生成|制定|做一份|来一份|帮我出", text) and re.search(r"方案|志愿", text):
        batches = []
        if re.search(r"分别.*本科.*专科|本科和专科|两份", text):
            batches = ["本科批", "专科批"]
        else:
            batch = _batch_in(text)
            if batch:
                batches = [batch]
            elif context_batch:
                batches = [context_batch]
            elif plan:
                batches = [plan.batch]
            else:
                questions.append("要生成哪个批次的方案？本科批还是专科批？")
        count = _count_in(text)
        include_pending = bool(re.search(r"含待核验|待核验条目|连同待核验", text))
        for batch in batches:
            params: dict[str, Any] = {
                "batch": batch,
                "round": _round_in(text) if re.search(r"征集", text) else None,
            }
            if count:
                params["target_count"] = count
            if include_pending:
                params["include_pending"] = True
            commands.append(Command(intent="generate_plan", params=params))

    # 编辑
    move = re.search(r"(?:把|将)?第?\s*([0-9]{1,3})\s*(?:条|位|个)?(?:志愿)?(?:移到|移动到|调到|放到|提到)\s*第?\s*([0-9]{1,3})\s*(?:位|条)", text)
    if move:
        commands.append(Command(intent="edit_plan", params={"move_position": [int(move[1]), int(move[2])]}))
    if re.search(r"剔除|去掉|删除|移除", text) and not tuition_match:
        keyword = re.search(r"(?:剔除|去掉|删除|移除)([^，。；]+)", text)
        commands.append(Command(intent="edit_plan", params={"remove_text": keyword[1] if keyword else text}))
    if re.search(r"复制.*(?:城市|地区)优先", text):
        commands.append(Command(intent="copy_plan", params={"sort_by": "city", "name": "城市优先版"}))
    elif re.search(r"复制.*专业优先", text):
        commands.append(Command(intent="copy_plan", params={"sort_by": "tier", "name": "专业优先版"}))
    elif re.search(r"复制", text) and re.search(r"方案|版本", text):
        commands.append(Command(intent="copy_plan", params={}))
    if re.search(r"按(?:档位|冲稳保|梯度)重排|整批重排", text):
        commands.append(Command(intent="edit_plan", params={"actions": [{"op": "sort", "by": "tier"}]}))

    # 审核 / 对比 / 恢复 / 导出 / 代填
    if re.search(r"审核|审查|检查一下", text) and re.search(r"方案|志愿", text):
        commands.append(Command(intent="review_plan", params={}))
    if re.search(r"对比|比较", text) and re.search(r"方案|版本|版", text):
        commands.append(Command(intent="compare_plans", params={"text": text}))
    if re.search(r"恢复|回退|还原", text) and re.search(r"版本|昨天|之前|上一版", text):
        commands.append(Command(intent="restore_version", params={"text": text}))
    if re.search(r"导出|保存成|保存为|生成.*(?:Excel|excel|PDF|pdf|表格)", text) or re.search(r"Excel|excel|PDF|pdf", text):
        formats = []
        if re.search(r"Excel|excel|xlsx|表格", text):
            formats.append("xlsx")
        if re.search(r"PDF|pdf", text):
            formats.append("pdf")
        commands.append(Command(intent="export", params={"format": formats or ["xlsx", "pdf"]}))
    if re.search(r"模拟填报|开始填报|填到官网|代填|预填", text):
        commands.append(Command(intent="start_fill", params={"text": text}))
    if re.search(r"查.*候选|有哪些学校|能报哪些|筛选|查询", text) and not commands:
        commands.append(Command(intent="query_candidates", params={"batch": _batch_in(text)}))
    return commands, questions


class ChatResult(BaseModel):
    reply: str
    profile: dict | None = None
    plan: dict | None = None
    plans: list[dict] | None = None
    review: dict | None = None
    task: dict | None = None
    export_preview: dict | None = None
    candidates: dict | None = None
    scope: dict[str, str] | None = None
    pending_questions: list[str] = Field(default_factory=list)
    change_preview: dict | None = None
    executed: list[str] = Field(default_factory=list)
    evidence: list[str] = Field(default_factory=list)
    memory_trace: dict = Field(default_factory=lambda: {
        "used_memory_ids": [], "response_source": "local",
    })


def _fact(value: Any, source: str = "对话录入") -> Fact:
    return Fact(value=value["value"] if isinstance(value, dict) else value,
                source=source, confirmed=False)


async def handle_chat(store: HebeiStore, catalog: HebeiCatalog, *, profile_id: str,
                      plan_id: str | None, message: str,
                      llm_runner=None, context_batch: str | None = None,
                      context_round: str | None = None,
                      memory_service=None) -> ChatResult:
    from backend.agent.hebei import recommend, review as review_mod
    from backend.agent.hebei.memories import MemoryService
    from backend.agent.hebei.planops import apply_changes, checked_changes, restore_version

    if memory_service is None:
        memory_service = MemoryService(store)
    text = normalize(message)
    profile = store.get_profile(profile_id)
    plan = store.get_plan(plan_id) if plan_id else None
    result = ChatResult(reply="")
    notes: list[str] = []

    commands, questions = parse_message(text, profile, plan, context_batch)
    llm_used = False
    if llm_runner is not None:
        try:
            llm_commands = await llm_runner(text, profile, plan)
            if llm_commands is not None:
                llm_used = True
            if llm_commands:
                commands, questions = llm_commands, questions
        except Exception:
            notes.append("模型服务暂不可用，已按本地规则理解你的原话。")
    result.memory_trace = {
        "used_memory_ids": list(getattr(llm_runner, "memory_ids", []) or []) if llm_used else [],
        "response_source": "model" if llm_used else "local",
    }

    if not commands and not questions:
        result.reply = (
            "可以告诉我：总分和位次、首选与再选科目；「生成本科批方案 96 条」；"
            "「把第 3 条移到第 8 位」「剔除年学费高于 1 万的选项」；"
            "「审核这份方案」「对比两份方案」「恢复上一版」「导出 Excel 和 PDF」；"
            "或「用这份方案开始模拟填报」。"
        )
        result.pending_questions = []
        return result

    # 所指方案解析（编辑/审核/导出/代填类命令需要）
    needs_plan = any(command.intent in (
        "edit_plan", "review_plan", "restore_version", "copy_plan", "export", "start_fill",
    ) for command in commands)
    if needs_plan:
        resolved, question = resolve_plan(store, profile_id, text, plan_id)
        if question:
            questions.append(question)
        elif resolved:
            plan = resolved

    for command in commands:
        intent, params = command.intent, command.params
        if intent == "update_profile":
            patch = params.get("patch", {})

            def apply_profile(current: Profile) -> None:
                for key, value in patch.items():
                    if key in ("score", "rank", "language"):
                        setattr(current, key, _fact(value))
                    elif key == "electives":
                        current.electives = value
                    elif key == "subject_scores":
                        current.subject_scores = {k: _fact(v) for k, v in value.items()}
                    else:
                        setattr(current, key, value)

            profile = store.edit_profile(profile_id, profile.version, apply_profile,
                                         after=memory_service.sync_from_profile)
            notes.append("已记录对话信息，请到考生档案核对并确认成绩和位次。")
        elif intent == "set_preferences":
            def apply_prefs(current: Profile) -> None:
                if "interests" in params:
                    current.preferences.interests = list(dict.fromkeys(
                        current.preferences.interests + params["interests"]
                    ))[:12]
                if "hard" in params:
                    current.preferences.hard = [Constraint(**item) for item in params["hard"]]
                if "soft" in params:
                    current.preferences.soft = [Constraint(**item) for item in params["soft"]]
            profile = store.edit_profile(profile_id, profile.version, apply_prefs,
                                         after=memory_service.sync_from_profile)
            labels = [item.get("label", "") for item in params.get("hard", []) + params.get("soft", [])]
            notes.append("已记录偏好：" + "、".join(filter(None, labels)) + "。" if labels else "已记录兴趣方向。")
        elif intent == "generate_plan":
            batch = params.get("batch") or context_batch or (plan.batch if plan else None)
            if not batch:
                questions.append("要生成哪个批次的方案？")
                continue
            try:
                new_plan, report = recommend.generate_plan(
                    catalog, store, profile, batch=batch,
                    round_name=_selected_round(text, batch, params.get("round"), context_round),
                    name=params.get("name", ""), target_count=params.get("target_count", 96),
                    mix=params.get("mix") if re.search(r"比例|%|％", text) else None, include_pending=bool(re.search(r"含待核验|待核验条目|连同待核验", text)),
                )
            except WorkflowError as exc:
                notes.append(str(exc))
                continue
            plan = new_plan
            result.scope = {"batch": new_plan.batch, "round": new_plan.round}
            result.plan = new_plan.model_dump(mode="json")
            summary = f"已生成「{new_plan.name}」版本 1，共 {report['generated']} 条。"
            if report["shortage"]:
                summary += " 候选不足：" + "、".join(
                    f"{tier}缺{count}条" for tier, count in report["shortage"].items()
                ) + "。可修改偏好或保留较短方案。"
                if report["main_limits"]:
                    summary += " 主要限制：" + "；".join(report["main_limits"]) + "。"
            notes.append(summary)
            result.evidence.append(
                f"系统计算：快照 {report['snapshot_id'][:8]} · 规则 {report['rules_version']} · "
                f"档位分布 {report['tier_counts']}"
            )
        elif intent == "edit_plan":
            if plan is None:
                questions.append("请先生成或选择一份方案。")
                continue
            actions = [ChangeAction(**item) for item in params.get("actions", [])]
            if "move_position" in params and plan:
                source, target = params["move_position"]
                version = plan.version()
                if 1 <= source <= len(version.items):
                    actions.append(ChangeAction(op="move", plan_id=version.items[source - 1].plan_id, position=target))
                else:
                    questions.append(f"方案只有 {len(version.items)} 条，没有第 {source} 条。")
            if "remove_text" in params:
                questions.append("请明确要移除的条目（序号或院校专业代号），批量删除会先展示变更预览。")
            if not actions:
                continue
            version = plan.version()
            new_items, summary = checked_changes(catalog, profile, plan, actions)
            if any(a.op in ("remove","move","insert","sort","filter_remove") for a in actions) or needs_confirmation(actions):
                result.change_preview = {
                    "plan_id": plan.id, "expected_version": plan.current_version,
                    "profile_version": profile.version, "snapshot_id": catalog.digest,
                    "actions": [action.model_dump() for action in actions],
                    "diff": diff_items(version.items, new_items), "summary": summary,
                }
                notes.append(f"变更预览：{summary}。请确认后执行。")
            else:
                def apply_edit(current: Plan) -> None:
                    current.append_version(new_items, summary, profile.version, catalog.digest,
                                           current.versions[-1].rules_version)
                plan = store.edit_plan(plan.id, plan.current_version, apply_edit)
                result.plan = plan.model_dump(mode="json")
                notes.append(f"已更新方案：{summary}（版本 {plan.current_version}）。")
        elif intent == "copy_plan":
            if plan is None:
                questions.append("请先选择要复制的方案。")
                continue
            import secrets
            version = plan.version()
            items = [item.model_copy(deep=True) for item in version.items]
            sort_by = params.get("sort_by")
            if sort_by:
                actions = [ChangeAction(op="sort", by=sort_by)]
                items, _ = apply_changes(catalog, items, actions)
            copied = Plan(
                id=secrets.token_urlsafe(16), profile_id=profile.id,
                name=params.get("name") or f"{plan.name}副本", batch=plan.batch,
                round=plan.round, year=plan.year, first_subject=plan.first_subject,
            )
            copied.append_version(items, f"复制自 {plan.name} 版本 {version.version}",
                                  profile.version, catalog.digest, version.rules_version)
            store.save_new_plan(copied)
            result.plans = [p.model_dump(mode="json") for p in store.list_plans(profile_id)]
            notes.append(f"已复制为「{copied.name}」。")
        elif intent == "review_plan":
            if plan is None:
                questions.append("请先选择要审核的方案。")
                continue
            report = review_mod.review_plan(catalog, store, profile, plan)
            result.review = report.model_dump(mode="json")
            notes.append(
                f"审核完成：阻断 {report.count('阻断')} · 待核验 {report.count('待核验')} · "
                f"风险 {report.count('风险')} · 通过 {report.count('通过')}。"
            )
        elif intent == "compare_plans":
            plans = store.list_plans(profile_id)
            named = [p for p in plans if p.name in params.get("text", text)]
            if len(named) >= 2:
                a, b = named[0], named[1]
                result.change_preview = {
                    "compare": True,
                    "diff": diff_items(a.version().items, b.version().items),
                    "a_name": a.name, "b_name": b.name,
                }
                notes.append(f"已对比「{a.name}」与「{b.name}」。")
            else:
                questions.append("要对比哪两份方案？" + "、".join(p.name for p in plans))
        elif intent == "restore_version":
            if plan is None:
                questions.append("请先选择方案。")
                continue
            match = re.search(r"版本\s*([0-9]+)", params.get("text", text))
            if match:
                target = int(match[1])
            elif re.search(r"昨天|上一版|之前", params.get("text", text)) and len(plan.versions) >= 2:
                target = plan.versions[-2].version
            else:
                questions.append("要恢复哪个版本？现有：" + "、".join(str(v.version) for v in plan.versions))
                continue
            items, summary = restore_version(plan, target)
            result.change_preview = {
                "plan_id": plan.id, "expected_version": plan.current_version,
                "profile_version": profile.version, "snapshot_id": catalog.digest,
                "restore": target,
                "diff": diff_items(plan.version().items, items), "summary": summary,
            }
            notes.append(f"恢复预览：{summary} 恢复会创建新版本，请确认。")
        elif intent == "export":
            if plan is None:
                questions.append("请先选择要导出的方案。")
                continue
            from backend.agent.hebei import export as export_mod
            formats = params.get("format", ["xlsx", "pdf"])
            previews = []
            for fmt in formats:
                previews.append(export_mod.preview_export(store, catalog, plan, format=fmt))
            result.export_preview = previews[0] if len(previews) == 1 else {"previews": previews}
            notes.append("导出请求已生成，请在保存对话框中选择路径并确认。")
        elif intent == "start_fill":
            if plan is None:
                questions.append("请先选择要填报的方案。")
                continue
            report = review_mod.review_plan(catalog, store, profile, plan)
            result.review = report.model_dump(mode="json")
            if report.blocked:
                notes.append("方案存在阻断项，请先处理后再发起填报。")
            else:
                result.task = {"plan_id": plan.id, "plan_version": plan.current_version,
                               "review_id": report.review_id, "mode": "内置模拟",
                               "ready_to_create": True}
                notes.append("审核无阻断。请在浏览器工作台授权后开始模拟填报；正式站由考生本人提交。")
        elif intent == "query_candidates":
            batch = params.get("batch") or context_batch or (plan.batch if plan else "本科批")
            round_name = _selected_round(text, batch, params.get("round"), context_round)
            candidates = recommend.build_candidates(catalog, profile, batch, round_name)
            result.scope = {"batch": batch, "round": round_name}
            result.candidates = {
                "total": len(candidates),
                "items": [candidate.model_dump(mode="json") for candidate in candidates[:8]],
            }
            notes.append(f"{batch}可查候选 {len(candidates)} 条（含待核验），界面可查看完整列表。")

    result.profile = profile.model_dump(mode="json")
    if plan is not None and result.plan is None:
        result.plan = plan.model_dump(mode="json")
    result.pending_questions = questions
    result.executed = [command.intent for command in commands]
    result.reply = "\n".join(notes + ([f"待确认：{q}" for q in questions]))
    return result


def build_llm_runner(settings_service, provider_service=None, model_id: str = "local",
                     memory_service=None):
    """模型可用时返回命令解析协程；否则 None（回退规则解析）。

    model_id != "local" 时走指定服务商连接（providers.resolve）；
    活跃记忆摘要与笔记脱敏后注入上下文，memory_ids 供 memory_trace 使用。
    """
    from backend.agent.hebei import providers as providers_mod
    from backend.agent.hebei.memories import context_summary, redact_sensitive
    from backend.agent.hebei.settings import _chat_request, load_key

    if model_id != "local":
        resolved = provider_service.resolve(model_id) if provider_service is not None else None
        if resolved is None:
            raise WorkflowError("模型连接不存在或已禁用，请重新选择。", 404)
        record, key, model = resolved
        base_url, protocol = record["base_url"], record["protocol"]
        send_minimal = True
        use_provider = True
    else:
        settings = settings_service.read()
        if not settings.enabled or not settings.has_key or not settings.base_url:
            return None
        key = load_key()
        base_url, protocol, model = settings.base_url, "openai", settings.model
        send_minimal = settings.send_minimal_context
        use_provider = False

    async def run(text: str, profile: Profile, plan: Plan | None) -> list[Command] | None:
        import asyncio
        context = {
            "档案": {
                "科类": profile.first_subject, "再选": profile.electives,
                "总分": profile.score.value if profile.score else None,
                "位次": profile.rank.value if profile.rank else None,
            },
            "当前方案": {"批次": plan.batch, "轮次": plan.round, "条数": len(plan.version().items)} if plan else None,
            "可用意图": list(Intent.__args__),
        }
        if send_minimal:
            context["档案"].pop("总分")
            context["档案"].pop("位次")
        else:
            context["档案"]["偏好"] = profile.preferences.model_dump()
        memory_ids: list[str] = []
        if memory_service is not None:
            memories = memory_service.list_active(profile.id)
            if send_minimal:
                memories = [m for m in memories if m.get("memory_key") not in ("fact.score", "fact.rank")]
            summary, memory_ids = context_summary(memories)
            if summary:
                context["记忆"] = summary
        run.memory_ids = memory_ids
        messages = [
            {"role": "system", "content": (
                "你是河北高考志愿助手的命令解析器。把用户原话解析为 JSON 数组，每项 "
                '{"intent": "...", "params": {...}}。intent 取可用意图之一；'
                "无法确定时输出 []。只输出 JSON，不要解释。不得编造院校代号。"
            )},
            {"role": "user", "content": json.dumps(
                {"上下文": context, "用户原话": redact_sensitive(text)}, ensure_ascii=False
            )},
        ]
        if use_provider:
            response = await asyncio.to_thread(
                providers_mod.chat_request, base_url, protocol, model, key, messages)
        else:
            response = await asyncio.to_thread(_chat_request, settings.base_url, settings.model, key, messages)
        if not response.get("ok"):
            raise WorkflowError(response.get("error", "模型调用失败"), 502)
        reply = response.get("reply", "")
        match = re.search(r"\[.*\]", reply, re.S)
        if not match:
            return None
        try:
            raw = json.loads(match[0])
            return [Command.model_validate(item) for item in raw]
        except (json.JSONDecodeError, ValidationError):
            return None

    run.memory_ids = []
    return run
