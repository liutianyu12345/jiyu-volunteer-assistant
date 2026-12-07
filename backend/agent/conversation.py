import re
import unicodedata
from dataclasses import asdict
from typing import Literal

from backend.agent.catalog import (
    CAREER_PREFERENCES, CAREER_TAGS, COLLEGES, INTEREST_WORDS, MAJORS,
)
from backend.agent.state import MAX_CHOICES, Choice, Draft, ScoreFact

FieldName = Literal["score", "rank"]
SCORE_PATTERN = re.compile(r"(?:高考总成绩|高考总分|总成绩|总分|高考成绩|高考考了|我考了)(?:为|是|[:：=\s])*([0-9]+)(?![0-9.])")
RANK_PATTERN = re.compile(r"(?:全省位次|省内排名|全省排名|位次|排名|名次)(?:为|是|[:：=\s])*第?\s*([0-9]+(?:[,，][0-9]{3})*)(?![0-9.])")
ORDER_MARKER = re.compile(r"第\s*([一二三四五1-5])\s*(?:条)?志愿")
ORDERS = {key: index for index, key in enumerate("一二三四五", 1)}
RECOMMEND = re.compile(r"推荐|选什么|报什么|没想好|不确定|不知道怎么选|热门|就业趋势|就业前景|就业发展")
INTEREST_PROMPT = "你喜欢哪些学科或活动？比如数学、编程、动手制作、画画、写作或与人沟通。"
CAREER_PROMPT = "你更倾向哪类工作？例如数据与软件、工程研发、医疗健康、创意表达或公共服务。也可以回复「都可以」。"
DEMO_INTEREST = {
    "M01": 74, "M02": 68, "M03": 49, "M04": 53,
    "M05": 45, "M06": 31, "M07": 58, "M08": 29,
}


def normalize(text: str) -> str:
    return unicodedata.normalize("NFKC", text).strip()


def score_values(text: str) -> dict[FieldName, set[int]]:
    text = normalize(text)
    values = {}
    for field, pattern, low, high in (
        ("score", SCORE_PATTERN, 0, 900), ("rank", RANK_PATTERN, 1, 9_999_999),
    ):
        matches = set()
        for match in pattern.findall(text):
            digits = match.replace(",", "")
            if len(digits) <= len(str(high)) and low <= int(digits) <= high:
                matches.add(int(digits))
        values[field] = matches
    return values


def record_scores(draft: Draft, values: dict[FieldName, set[int]],
                  source: Literal["photo", "conversation"]) -> list[str]:
    notes = []
    for field, label in (("score", "总分"), ("rank", "位次")):
        matches = values.get(field, set())
        if len(matches) > 1:
            notes.append(f"检测到多个可能的{label}，请手动确认。")
            continue
        if not matches:
            continue
        value = next(iter(matches))
        old = getattr(draft, field)
        if source == "photo" and old and old.confirmed:
            if old.value != value:
                notes.append(f"照片中的{label}与已确认值不同，请手动复核。")
            continue
        setattr(draft, field, ScoreFact(value=value, source=source, confirmed=source == "conversation"))
        notes.append(f"已识别{label} {value}，请核对。" if source == "photo" else f"已记录{label} {value}。")
    return notes


def _named_ids(text: str, aliases: dict[str, tuple[str, ...]]) -> list[str]:
    matches = []
    for item_id, names in aliases.items():
        for name in (item_id, *names):
            search = r"(?<![A-Za-z0-9])" + re.escape(name) + r"(?![A-Za-z0-9])" if name == item_id else re.escape(name)
            for match in re.finditer(search, text, re.IGNORECASE):
                matches.append((match.start(), match.end(), item_id))
    ids = []
    next_index = 0
    for start, end, item_id in sorted(matches, key=lambda hit: (hit[0], -hit[1])):
        if start >= next_index:
            if item_id not in ids:
                ids.append(item_id)
            next_index = end
    return ids


def _college_ids(text: str) -> list[str]:
    return _named_ids(text, {key: (item.name, item.alias) for key, item in COLLEGES.items()})


def _major_ids(text: str) -> list[str]:
    return _named_ids(text, {key: (item.name, *item.aliases) for key, item in MAJORS.items()})


def _is_short_selection(text: str, aliases: tuple[str, ...]) -> bool:
    clean = re.sub(r"[\s，,。！？?!：:「」]+", "", text)
    clean = re.sub(r"^(?:我想选|我想报|我选|我报|选择|专业选|院校选|就选|想学|填|选|选了|是|加上)", "", clean)
    clean = re.sub(r"(?:吧|就行|可以)$", "", clean)
    return clean.casefold() in {name.casefold() for name in aliases}


def _update_preferences(draft: Draft, text: str) -> bool:
    matched = False
    for segment in re.split(r"[，,。；;、\n]|但是|不过|而是", text):
        for tag, words in INTEREST_WORDS.items():
            matching = [word for word in words if word in segment]
            if not matching:
                continue
            word = min(matching, key=segment.index)
            preceding = segment[:segment.index(word)]
            if re.search(r"不(?:太)?喜欢|不想(?:学|做)?|不考虑|不擅长|讨厌|排除|避免", preceding):
                draft.interests.discard(tag)
                draft.excluded_interests.add(tag)
            else:
                draft.excluded_interests.discard(tag)
                draft.interests.add(tag)
            matched = True

    if draft.expecting == "career" or re.search(r"就业|工作|职业|行业", text):
        if re.search(r"都可以|都行|不限|没有要求", text):
            draft.career = ""
            matched = True
        else:
            for career, words in CAREER_PREFERENCES.items():
                if career in text or any(word in text for word in words):
                    draft.career = career
                    matched = True
                    break

    for college in COLLEGES.values():
        if college.city in text:
            draft.city = college.city
            matched = True
            break
    if "不限城市" in text or (draft.expecting == "city" and "不限" in text):
        draft.city = ""
        matched = True
    return matched


def recommendations(draft: Draft) -> list[dict]:
    ranks = []
    career_tags = CAREER_TAGS.get(draft.career, set())
    for major_id, major in MAJORS.items():
        tags = set(major.tags)
        if tags & draft.excluded_interests:
            continue
        schools = [
            {"college_id": college_id, "name": college.name, "city": college.city}
            for college_id, college in COLLEGES.items()
            if major_id in college.majors and (not draft.city or draft.city == college.city)
        ]
        if not schools:
            continue
        matched = sorted(tags & draft.interests)
        career_match = bool(tags & career_tags)
        weight = len(matched) * 3 + int(career_match) * 2
        if (draft.interests or career_tags) and not weight:
            continue
        if not weight and not draft.popular:
            continue
        reasons = []
        if matched:
            reasons.append("匹配对" + "、".join(matched) + "的兴趣")
        if career_match:
            reasons.append("契合「" + draft.career + "」的工作偏好")
        if draft.city:
            reasons.append("模拟目录中有" + draft.city + "的志愿")
        if not reasons:
            reasons.append("在虚构咨询样本中的关注量靠前")
        item = {
            "major_id": major_id, **asdict(major), "schools": schools, "reason": "，".join(reasons),
            "trend": {
                "value": DEMO_INTEREST[major_id],
                "source": "虚构咨询样本",
                "period": "2026 模拟填报季",
            } if draft.popular else None,
        }
        ranks.append((weight, DEMO_INTEREST[major_id] if draft.popular else 0, major_id, item))
    return [item for _, _, _, item in sorted(ranks, key=lambda row: (-row[0], -row[1], row[2]))[:3]]


def _add_choice(draft: Draft, school: str, major: str, order: int | None) -> str:
    college = COLLEGES[school]
    if major not in college.majors:
        draft.pending_college, draft.pending_major, draft.expecting = school, None, "major"
        draft.pending_order = order
        options = "、".join(MAJORS[key].name for key in college.majors)
        return f"{college.name}在模拟目录中有这些专业：{options}。你想选哪一个？"
    choice = Choice(college_id=school, major_id=major)
    if choice in draft.choices:
        return f"草稿中已有{college.name}的{MAJORS[major].name}。可在志愿表里调整顺序。"
    if len(draft.choices) >= MAX_CHOICES:
        return f"模拟表单最多 {MAX_CHOICES} 条志愿。请先在志愿表里移除一条。"
    if order is not None and order > len(draft.choices) + 1:
        return f"请先补齐排在第 {order} 志愿之前的条目。"
    index = len(draft.choices) if order is None else order - 1
    draft.choices.insert(index, choice)
    draft.invalidate_review()
    draft.pending_college = draft.pending_major = None
    draft.pending_order = draft.expecting = None
    return f"已将{college.name} · {MAJORS[major].name}加入第 {index + 1} 志愿。"


def _handle_choices(draft: Draft, text: str) -> list[str]:
    notes = []
    sections = ORDER_MARKER.split(text)
    order = draft.pending_order
    for index, section in enumerate(sections):
        if index % 2:
            order = ORDERS[section] if section in ORDERS else int(section)
            continue
        for segment in re.split(r"[，,；;\n]+", section):
            schools, majors = _college_ids(segment), _major_ids(segment)
            if re.search(r"不选|不报|不加|删掉|移除|改成|替换|调到|往前|往后", segment) and (schools or majors):
                notes.append("可在志愿表里移除、替换或调整条目。")
                continue
            if not schools and not majors:
                continue
            if len(schools) > 1 or len(majors) > 1 or re.search(r"或者|还是|或是|二选一", segment):
                notes.append("请明确这条志愿要选的院校和专业，多个志愿可以分行输入。")
                continue
            if re.search(r"了解|怎么样|考虑一下|哪个好|比较一下|能不能报", segment):
                notes.append("如果决定加入草稿，请回复要选的模拟院校和专业。")
                continue
            school = schools[0] if schools else draft.pending_college
            major = majors[0] if majors else draft.pending_major
            if not schools and school and majors:
                item = MAJORS[majors[0]]
                if not _is_short_selection(segment, (majors[0], item.name, *item.aliases)):
                    notes.append(f"你是想报{COLLEGES[school].name}的{item.name}吗？请写明院校和专业。")
                    continue
            if not majors and major and schools:
                item = COLLEGES[schools[0]]
                if not _is_short_selection(segment, (schools[0], item.name, item.alias)):
                    notes.append(f"你是想报{item.name}的{MAJORS[major].name}吗？请写明院校和专业。")
                    continue
            if school and major:
                notes.append(_add_choice(draft, school, major, order))
                order = None
            elif school:
                draft.pending_college, draft.pending_major, draft.expecting = school, None, "major"
                draft.pending_order = order
                options = "、".join(MAJORS[key].name for key in COLLEGES[school].majors)
                notes.append(f"{COLLEGES[school].name}的模拟目录里有{options}。你想选哪一个？")
            else:
                draft.pending_college, draft.pending_major, draft.expecting = None, major, "school"
                draft.pending_order = order
                options = "、".join(college.name for college in COLLEGES.values() if major in college.majors)
                notes.append(f"哪些院校？模拟目录中开设{MAJORS[major].name}的有{options}。")
    return notes


def converse(draft: Draft, message: str) -> tuple[str, list[dict]]:
    text = normalize(message)
    notes = record_scores(draft, score_values(text), "conversation")
    wants_advice = bool(RECOMMEND.search(text))
    school_mentioned = bool(_college_ids(text))
    preference_turn = (
        wants_advice or draft.expecting in ("interest", "career", "city")
        or re.search(r"喜欢|感兴趣|想从事|以后想|不想学|就业|工作|职业|行业", text)
    )
    picked_major = draft.expecting == "city" and bool(_major_ids(text)) and not re.search(
        r"喜欢|兴趣|不想|不考虑|就业|工作", text
    )
    if wants_advice or (
        not school_mentioned and preference_turn and not picked_major
        and draft.expecting not in ("major", "school")
    ):
        previous = draft.expecting
        draft.pending_college = draft.pending_major = None
        draft.pending_order = None
        draft.popular = draft.popular or bool(re.search(r"热门|就业趋势|就业前景|就业发展|关注", text))
        recognized = _update_preferences(draft, text)
        if not draft.interests and not draft.career and not draft.popular:
            draft.expecting = "interest"
            return "\n".join([*notes, INTEREST_PROMPT]), []
        if previous != "career" and not draft.career and not draft.popular and previous != "city":
            draft.expecting = "career"
            return "\n".join([*notes, CAREER_PROMPT]), []
        if previous == "career" and not recognized:
            return "\n".join([*notes, CAREER_PROMPT]), []
        if previous == "city" and not recognized and not wants_advice:
            if notes:
                return "\n".join(notes), recommendations(draft)
            cities = "、".join(college.city for college in COLLEGES.values())
            return f"模拟目录支持{cities}。可以选一个城市、回复「不限城市」，或在志愿表中选择院校。", recommendations(draft)
        items = recommendations(draft)
        draft.expecting = "city"
        if not items:
            return "\n".join([*notes, "模拟目录里暂时没有符合这些偏好的专业。可以调整兴趣或回复「不限城市」。"]), []
        return "\n".join([*notes, "下面是可以进一步了解的方向。可选择其中的模拟院校加入草稿，也可以告诉我偏好的城市。"]), items

    choice_notes = _handle_choices(draft, text)
    if choice_notes or notes:
        return "\n".join([*notes, *choice_notes]), []
    if draft.expecting == "major":
        return "我没匹配到该院校的专业。请用模拟目录里的专业名称，或在志愿表里选择。", []
    if draft.expecting == "school":
        return "我没匹配到院校。请用模拟目录里的院校名称，或在志愿表里选择。", []
    return "可以输入「星澜理工 计算机」、用「总分 628，位次 12345」补成绩，或告诉我你感兴趣的方向。", []
