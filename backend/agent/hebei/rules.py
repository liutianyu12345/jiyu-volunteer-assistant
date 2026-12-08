"""河北规则包：批次、轮次、志愿上限、选科规则与分档阈值。

规则基线来自《2026 年河北省普通高考志愿填报须知》公开资料（见数据快照来源目录）。
上线时以目标考季的正式规则为准；本模块集中维护规则版本，供审核与推荐绑定。
"""
from typing import Literal

PROVINCE = "河北"
REPLAY_YEAR = 2026
RULES_VERSION = "hebei-2026.1"

FirstSubject = Literal["物理", "历史"]
Elective = Literal["思想政治", "地理", "化学", "生物"]
Batch = Literal["本科批", "专科批"]
FIRST_SUBJECTS: tuple[FirstSubject, ...] = ("物理", "历史")
ELECTIVES: tuple[Elective, ...] = ("思想政治", "地理", "化学", "生物")

# 每轮志愿上限与轮次配置。集中填报与征集各轮独立保存、独立提交。
BATCH_ROUNDS: dict[str, tuple[str, ...]] = {
    "本科批": ("集中填报", "征集1", "征集2"),
    "专科批": ("集中填报", "征集1", "征集2", "征集3"),
}
MAX_CHOICES = 96
CHOICE_UNIT = "专业(类)+学校"

ElectiveRuleType = Literal["无要求", "单科", "全部满足", "满足任一"]
ELECTIVE_RULE_TYPES: tuple[ElectiveRuleType, ...] = ("无要求", "单科", "全部满足", "满足任一")

# 分档阈值：位次差比例 = (参考位次 - 考生位次) / 参考位次。
# 研发默认阈值，回放校准后通过 rules_version 记录变更。
TIER_BOUNDS: tuple[tuple[str, float, float], ...] = (
    ("冲", -0.10, 0.0),
    ("稳", 0.0, 0.08),
    ("保", 0.08, 0.20),
    ("垫", 0.20, float("inf")),
)
TIERS: tuple[str, ...] = ("冲", "稳", "保", "垫")
DEFAULT_MIX: dict[str, float] = {"冲": 0.20, "稳": 0.35, "保": 0.30, "垫": 0.15}

# 带资格标记的计划性质：保留原文与标记，资格能力验证前不进入可填候选。
PLAN_NATURES = ("普通", "专项", "定向", "预科", "其他")
ENABLED_NATURES = ("普通",)


def rounds_of(batch: str) -> tuple[str, ...]:
    if batch not in BATCH_ROUNDS:
        raise ValueError(f"未知批次：{batch}")
    return BATCH_ROUNDS[batch]


def check_scope(batch: str, round_name: str) -> None:
    if round_name not in rounds_of(batch):
        raise ValueError(f"{batch}没有轮次「{round_name}」，可选：{'、'.join(rounds_of(batch))}")


def elective_satisfied(rule_type: str, required: list[str], student_electives: list[str]) -> bool:
    """按无要求、单科、全部满足、满足任一解析再选科目。"""
    chosen = set(student_electives)
    need = set(required)
    if rule_type == "无要求":
        return True
    if rule_type == "单科":
        return len(need) == 1 and need <= chosen
    if rule_type == "全部满足":
        return bool(need) and need <= chosen
    if rule_type == "满足任一":
        return bool(need & chosen)
    raise ValueError(f"未知选科规则类型：{rule_type}")


def rank_band(cumulative: int, same_count: int | None) -> tuple[int, int]:
    """同分位次区间：累计人数减同分人数加一 至 累计人数。"""
    if same_count is None or same_count < 1:
        return cumulative, cumulative
    return cumulative - same_count + 1, cumulative


def tier_of_ratio(ratio: float) -> str | None:
    for name, low, high in TIER_BOUNDS:
        if low <= ratio < high:
            return name
    return None  # 比冲档更远的选项可供探索，不自动归入默认档位


def rank_ratio(reference_rank: int, student_rank: int) -> float:
    return (reference_rank - student_rank) / reference_rank


def public_rules() -> dict:
    return {
        "province": PROVINCE,
        "replay_year": REPLAY_YEAR,
        "rules_version": RULES_VERSION,
        "choice_unit": CHOICE_UNIT,
        "max_choices": MAX_CHOICES,
        "first_subjects": list(FIRST_SUBJECTS),
        "electives": list(ELECTIVES),
        "elective_rule_types": list(ELECTIVE_RULE_TYPES),
        "batches": {
            batch: {"rounds": list(rounds), "max_choices": MAX_CHOICES}
            for batch, rounds in BATCH_ROUNDS.items()
        },
        "tiers": list(TIERS),
        "default_mix": DEFAULT_MIX,
        "tier_bounds": [
            {"tier": name, "low": low, "high": None if high == float("inf") else high}
            for name, low, high in TIER_BOUNDS
        ],
        "enabled_plan_natures": list(ENABLED_NATURES),
    }
