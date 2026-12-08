# -*- coding: utf-8 -*-
"""把 hebei_research 搜集成果组装为 backend/data/hebei_2026.json 回放快照。

用法：.venv\\Scripts\\python.exe scripts\\build_hebei_snapshot.py
来源文件缺项会进入 gaps，不编造数据。
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.agent.hebei.models import SnapshotBundle  # noqa: E402

RESEARCH = ROOT / "backend" / "data" / "hebei_research"
TARGET = ROOT / "backend" / "data" / "hebei_2026.json"

# 首期回放快照聚焦河北相关院校（省内+驻冀），省外院校历史与计划经导入器后续补齐。
LOCAL_KEYWORDS = (
    "河北", "石家庄", "燕山", "保定", "唐山", "秦皇岛", "廊坊", "衡水", "邢台", "邯郸",
    "张家口", "承德", "沧州", "华北", "防灾", "应急管理", "中国人民警察", "北京交通",
    "东北大学秦皇岛", "河北中医", "河北北方", "河北民族", "河北水利", "河北环境", "河北石油",
)


def is_local(college: str) -> bool:
    return any(keyword in college for keyword in LOCAL_KEYWORDS)


def load(path: Path):
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> None:
    sources: dict[str, dict] = {}
    segments: list[dict] = []
    history: list[dict] = []
    plans: list[dict] = []
    gaps: list[str] = []

    def add_source(source: dict) -> str:
        source = dict(source)
        sources[source["id"]] = source
        return source["id"]

    # 规则核对结果
    rules = load(RESEARCH / "segments" / "rules.json")
    if rules:
        for source in rules.get("sources", []):
            add_source(source)
        gaps.extend(f"规则核对：{item}" for item in rules.get("gaps", []))
    else:
        gaps.append("规则核对文件缺失（rules.json）。")

    # 分段表
    for path in sorted((RESEARCH / "segments").glob("segment_*.json")):
        data = load(path)
        if not data:
            continue
        source_id = add_source(data["source"])
        segments.append({
            "year": data["year"], "first_subject": data["first_subject"],
            "source_id": source_id,
            "rows": [row for row in data["rows"] if row.get("cumulative")],
            "coverage": data.get("coverage", {}),
        })
        gaps.extend(f"{path.name}：{item}" for item in data.get("gaps", []))
    if not segments:
        gaps.append("一分一档表缺失：分数无法换算位次区间。")

    # 投档统计
    for path in sorted((RESEARCH / "admissions").glob("toudang_*.json")):
        data = load(path)
        if not data:
            continue
        source_id = add_source(data["source"])
        skipped = 0
        outside = 0
        for record in data.get("records", []):
            if record.get("min_score") is None:
                skipped += 1
                continue
            if not is_local(record["college"]):
                outside += 1
                continue
            history.append({
                "year": data["year"], "first_subject": data["first_subject"],
                "batch": data["batch"], "round": data.get("round", "集中填报"),
                "level": data.get("level", "投档"),
                "granularity": data.get("granularity", "专业"),
                "college_code": record.get("college_code"),
                "college": record["college"],
                "major_code": record.get("major_code"),
                "major": record.get("major"),
                "min_score": record["min_score"],
                "rank": record.get("rank"),
                "source_id": source_id,
            })
        if skipped:
            gaps.append(f"{path.name}：{skipped} 条投档最低分为空（官方说明无合格生源），未入库。")
        if outside:
            gaps.append(f"{path.name}：{outside} 条省外院校记录未纳入首期回放（聚焦河北相关院校），可经导入器补齐。")
        gaps.extend(f"{path.name}：{item}" for item in data.get("gaps", []))
    if not history:
        gaps.append("历史投档统计缺失。")

    # 高校在冀计划样例（扁平 plans 或 universities 结构）：代号缺失时与同年官方投档统计联接。
    sample = load(RESEARCH / "admissions" / "plans_sample.json")
    code_index: dict[tuple, dict] = {}
    name_index: dict[tuple, list] = {}
    for path in sorted((RESEARCH / "admissions").glob("toudang_2026_*.json")):
        data = load(path) or {}
        for record in data.get("records", []):
            if record.get("college_code") and record.get("major_code") and record.get("major"):
                key = (record["college_code"], data["batch"], data["first_subject"],
                       record["major"].strip())
                code_index.setdefault(key, {"major_code": record["major_code"],
                                            "source_id": data["source"]["id"]})
                name_key = (record["college_code"], data["batch"], record["major"].strip())
                name_index.setdefault(name_key, []).append({
                    "first_subject": data["first_subject"], "major_code": record["major_code"],
                    "source_id": data["source"]["id"],
                })

    def nature_of(plan: dict) -> str:
        text = (plan.get("notes") or "") + (plan.get("major") or "")
        if "预科" in text:
            return "预科"
        if "专项" in text:
            return "专项"
        if "免费医学生" in text or "定向" in text:
            return "定向"
        return plan.get("plan_nature") or "普通"

    if sample:
        for source in sample.get("sources", []):
            add_source(source)
        entries = sample.get("plans")
        if entries is None:
            entries = []
            for university in sample.get("universities", []):
                for plan in university.get("plans", []):
                    entries.append({
                        **plan, "college_code": university["college_code"],
                        "college": university["college"],
                        "source_id": (university.get("source_ids") or [None])[0],
                    })
        for plan in entries:
            major = (plan.get("major") or "").strip()
            college_code = plan.get("college_code")
            major_code = plan.get("major_code")
            batch_raw = plan.get("batch") or ""
            if "提前" in batch_raw or "艺术" in batch_raw or "体育" in batch_raw or "对口" in batch_raw:
                gaps.append(f"{plan.get('college')}「{major}」属{batch_raw}，延后范围，未入库。")
                continue
            batch = "专科批" if ("专科" in batch_raw or "高职" in batch_raw) else "本科批"
            plan = {**plan, "batch": batch}
            notes = plan.get("notes") or ""
            status = plan.get("status") or "active"
            source_id = plan.get("source_id") or sample["sources"][0]["id"]
            if not major_code:
                joined = code_index.get((college_code, plan["batch"], plan["first_subject"], major))
                if joined:
                    major_code = joined["major_code"]
                    notes = (notes + f"；专业代号联接自2026官方投档统计（{joined['source_id']}）").strip("；")
                else:
                    gaps.append(f"{plan.get('college')}「{major}」（{plan['batch']}{plan['first_subject']}）"
                                "专业代号未取得，未入库，待省级计划册核验。")
                    continue
            elective_rule = plan.get("elective_rule")
            if not elective_rule:
                requirement = plan.get("subject_requirement")
                if isinstance(requirement, str) and requirement.strip():
                    names = [name for name in ("思想政治", "化学", "生物", "地理")
                             if name in requirement or (name == "思想政治" and "政治" in requirement)]
                    if "不限" in requirement or not names:
                        elective_rule = {"type": "无要求", "subjects": []}
                    elif "或" in requirement:
                        elective_rule = {"type": "满足任一", "subjects": names}
                    elif len(names) > 1:
                        elective_rule = {"type": "全部满足", "subjects": names}
                    else:
                        elective_rule = {"type": "单科", "subjects": names}
                else:
                    status = "pending"
                    notes = (notes + "；选科要求待核验").strip("；")
                    elective_rule = {"type": "无要求", "subjects": []}
            if plan.get("quota") is None:
                status = "pending"
                notes = (notes + "；计划数待核验").strip("；")
            plans.append({
                "plan_id": f"hb-{college_code}-{major_code}-{plan['batch']}-{plan['first_subject']}-{len(plans)}",
                "college_code": college_code, "major_code": major_code,
                "college": plan.get("college") or "待核验院校", "major": major,
                "batch": plan["batch"], "first_subject": plan["first_subject"],
                "elective_rule": elective_rule,
                "quota": plan.get("quota"),
                "duration": plan.get("duration") or "4年",
                "tuition": plan.get("tuition"),
                "campus": plan.get("campus") or "", "city": plan.get("city") or "",
                "province_of_college": plan.get("province_of_college") or "河北",
                "plan_nature": nature_of(plan),
                "restrictions": plan.get("restrictions") or [],
                "notes": notes, "source_id": source_id,
                "rounds": plan.get("rounds") or ["集中填报"],
                "status": status,
            })
        gaps.extend(f"计划样例：{item}" for item in sample.get("gaps", []))
    else:
        gaps.append("高校在冀计划样例缺失（plans_sample.json）：可填候选须待计划导入。")

    # 从 2026 官方投档统计派生计划骨架（代号/名称官方，计划数/学费/选科待核验）。
    derived = 0
    seen_keys = {(p["college_code"], p["major_code"], p["batch"], p["first_subject"]) for p in plans}
    for path in sorted((RESEARCH / "admissions").glob("toudang_2026_*.json")):
        data = load(path) or {}
        source_id = data["source"]["id"]
        for record in data.get("records", []):
            if not record.get("college_code") or not record.get("major_code"):
                continue
            if not is_local(record["college"]):
                continue
            key = (record["college_code"], record["major_code"], data["batch"], data["first_subject"])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            derived += 1
            plans.append({
                "plan_id": f"td-{record['college_code']}-{record['major_code']}-{data['batch']}-{data['first_subject']}",
                "college_code": record["college_code"], "major_code": record["major_code"],
                "college": record["college"], "major": record.get("major") or "",
                "batch": data["batch"], "first_subject": data["first_subject"],
                "elective_rule": {"type": "无要求", "subjects": []},
                "quota": None, "tuition": None,
                "city": "", "province_of_college": "",
                "notes": "派生自2026官方投档统计：代号与名称官方；计划数、学费、选科要求待省级计划册核验。",
                "source_id": source_id,
                "rounds": ["集中填报"], "status": "pending",
            })
    if derived:
        gaps.append(f"从投档统计派生 {derived} 条计划骨架（待核验区）：计划数/学费/选科要求须以省级计划册补齐后方可自动推荐。")

    # 征集公告与缺额计划：按同年投档统计联接科类与专业代号（唯一匹配才入库）。
    zhengji = load(RESEARCH / "admissions" / "zhengji_2026.json")
    if zhengji:
        for source in zhengji.get("sources", []):
            add_source(source)
        plan_map = {
            (p["college_code"], p["major_code"], p["batch"], p["first_subject"]): p
            for p in plans
        }
        imported = ambiguous = 0
        for announcement in zhengji.get("announcements", []):
            if not announcement.get("plans"):
                continue
            source_id = f"src-zj-{announcement['batch']}-{announcement['round']}"
            add_source({
                "id": source_id, "publisher": "河北省教育考试院",
                "title": f"2026年{announcement['batch']}{announcement['round']}征集志愿计划公告",
                "url": announcement["url"], "published": announcement.get("published"),
                "retrieved": "2026-12-08", "locator": "缺额计划附表（OCR转录，以原PDF为准）",
            })
            for entry in announcement["plans"]:
                name_key = (entry.get("college_code"), announcement["batch"],
                            (entry.get("major") or "").strip())
                matches = name_index.get(name_key, [])
                if len(matches) != 1:
                    ambiguous += 1
                    continue
                match = matches[0]
                key = (entry["college_code"], match["major_code"],
                       announcement["batch"], match["first_subject"])
                existing = plan_map.get(key)
                if existing:
                    if announcement["round"] not in existing["rounds"]:
                        existing["rounds"].append(announcement["round"])
                    existing["notes"] += f"；{announcement['round']}缺额{entry.get('quota')}（OCR转录）"
                else:
                    record = {
                        "plan_id": f"zj-{key[0]}-{key[1]}-{key[2]}-{key[3]}",
                        "college_code": key[0], "major_code": key[1],
                        "college": entry.get("college") or "", "major": entry.get("major") or "",
                        "batch": key[2], "first_subject": key[3],
                        "elective_rule": {"type": "无要求", "subjects": []},
                        "quota": entry.get("quota"), "tuition": None,
                        "notes": "征集缺额计划（OCR转录，以原PDF为准）；选科要求待核验。",
                        "source_id": source_id,
                        "rounds": [announcement["round"]], "status": "pending",
                    }
                    plans.append(record)
                    plan_map[key] = record
                imported += 1
        if imported:
            gaps.append(f"征集缺额计划入库 {imported} 条（唯一名称联接；待核验区）；{ambiguous} 条因科类/代号不唯一未入库。")
        gaps.extend(f"征集：{item}" for item in zhengji.get("gaps", []))

    bundle = {
        "year": 2026, "province": "河北",
        "label": "2026 河北回放快照（部分覆盖：投档统计全量，计划逐校补齐中）",
        "sources": sources, "plans": plans, "segments": segments,
        "history": history, "gaps": gaps,
    }
    validated = SnapshotBundle.model_validate(bundle)
    TARGET.write_text(validated.model_dump_json(indent=1), encoding="utf-8")
    print(f"written {TARGET}")
    print(f"sources={len(sources)} plans={len(plans)} segments={len(segments)} history={len(history)} gaps={len(gaps)}")


if __name__ == "__main__":
    main()
