"""招生计划导入器：Excel / CSV / JSON → 校验 → 差异预览 → 版本发布。

PDF 须先经 OCR 与人工复核转为表格再导入（执行方案第三节）。
导入保留发布机构、原文链接与定位信息；代号一律按文本读取，保留前导零。
"""
import csv
import hashlib
import io
import json
from pathlib import Path

from openpyxl import load_workbook
from pydantic import ValidationError

from backend.agent.hebei.models import PlanRecord, SnapshotBundle, SourceRef, WorkflowError

# 计划表列名映射（兼容常见官方表头）。
COLUMN_MAP = {
    "院校代号": "college_code", "院校代码": "college_code",
    "专业代号": "major_code", "专业代码": "major_code",
    "院校名称": "college", "院校": "college", "学校名称": "college",
    "专业名称": "major", "专业": "major",
    "批次": "batch", "科类": "first_subject", "科目组合": "first_subject",
    "计划数": "quota", "招生人数": "quota", "计划人数": "quota",
    "学费": "tuition", "学制": "duration", "校区": "campus", "城市": "city",
    "选科要求": "subject_requirement", "再选要求": "subject_requirement",
    "备注": "notes", "计划性质": "plan_nature", "轮次": "rounds",
}
ELECTIVE_NAMES = ("思想政治", "化学", "生物", "地理")


def _text(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def _code(value, width: int) -> str:
    text = _text(value)
    if not text:
        return ""
    if text.isdigit():
        return text.zfill(width)
    return text.upper()


def _elective_rule(text: str) -> dict:
    text = _text(text)
    if not text or "不限" in text or "无要求" in text:
        return {"type": "无要求", "subjects": []}
    names = [
        name for name in ELECTIVE_NAMES
        if name in text or (name == "思想政治" and "政治" in text)
    ]
    if not names:
        return {"type": "无要求", "subjects": []}
    if "或" in text or "任一" in text:
        return {"type": "满足任一", "subjects": names}
    if len(names) > 1:
        return {"type": "全部满足", "subjects": names}
    return {"type": "单科", "subjects": names}


def parse_plan_rows(rows: list[dict], source_id: str) -> tuple[list[PlanRecord], list[str]]:
    plans: list[PlanRecord] = []
    problems: list[str] = []
    for index, row in enumerate(rows, 1):
        mapped: dict = {}
        for key, value in row.items():
            field = COLUMN_MAP.get(_text(key))
            if field:
                mapped[field] = value
        college_code = _code(mapped.get("college_code"), 4)
        major_code = _code(mapped.get("major_code"), 2)
        if not college_code or not major_code:
            problems.append(f"第 {index} 行缺少院校/专业代号，进入待核验。")
        batch = _text(mapped.get("batch")) or "本科批"
        if "专科" in batch or "高职" in batch:
            batch = "专科批"
        elif "本科" in batch:
            batch = "本科批"
        subject = _text(mapped.get("first_subject"))
        if "物理" in subject:
            subject = "物理"
        elif "历史" in subject:
            subject = "历史"
        quota_text = _text(mapped.get("quota"))
        quota = int(quota_text) if quota_text.isdigit() else None
        tuition_text = _text(mapped.get("tuition")).replace("元", "").replace("/年", "")
        tuition = int(tuition_text) if tuition_text.isdigit() else None
        rounds_text = _text(mapped.get("rounds"))
        rounds = [part.strip() for part in rounds_text.split(",") if part.strip()] if rounds_text else ["集中填报"]
        status = "active"
        notes = _text(mapped.get("notes"))
        if quota is None or not college_code or not major_code or not subject:
            status = "pending"
            notes = (notes + "；关键字段缺失，待核验").strip("；")
        try:
            plans.append(PlanRecord.model_validate({
                "plan_id": f"imp-{college_code or 'XXXX'}-{major_code or 'XX'}-{batch}-{subject}-{index}",
                "college_code": college_code or "0000",
                "major_code": major_code or "00",
                "college": _text(mapped.get("college")) or "待核验院校",
                "major": _text(mapped.get("major")) or "待核验专业",
                "batch": batch, "first_subject": subject or "物理",
                "elective_rule": _elective_rule(mapped.get("subject_requirement")),
                "quota": quota, "tuition": tuition,
                "duration": _text(mapped.get("duration")) or "4年",
                "campus": _text(mapped.get("campus")), "city": _text(mapped.get("city")),
                "plan_nature": _text(mapped.get("plan_nature")) or "普通",
                "notes": notes, "source_id": source_id,
                "rounds": rounds, "status": status,
            }))
        except ValidationError as error:
            problems.append(f"第 {index} 行校验失败：{error.errors()[0]['msg']}")
    return plans, problems


def parse_upload(filename: str, data: bytes) -> tuple[list[dict], str]:
    """返回计划行列表与格式说明。JSON 完整快照走 parse_bundle。"""
    suffix = Path(filename).suffix.lower()
    if suffix == ".csv":
        text = data.decode("utf-8-sig")
        rows = list(csv.DictReader(io.StringIO(text)))
        return rows, "CSV"
    if suffix in (".xlsx", ".xlsm"):
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = workbook.active
        iterator = sheet.iter_rows(values_only=True)
        header = next(iterator, None)
        if header is None:
            raise WorkflowError("Excel 没有表头行。", 422)
        rows = [
            {_text(key): value for key, value in zip(header, values) if key}
            for values in iterator if any(value is not None for value in values)
        ]
        workbook.close()
        return rows, "Excel"
    if suffix == ".pdf":
        raise WorkflowError("PDF 计划表请先经 OCR 与人工复核，转为 Excel/CSV 后导入。", 415)
    raise WorkflowError("支持 Excel(.xlsx)、CSV 或 JSON 快照文件。", 415)


def parse_bundle(data: bytes) -> SnapshotBundle:
    try:
        return SnapshotBundle.model_validate_json(data)
    except ValidationError as error:
        raise WorkflowError(f"快照 JSON 校验失败：{error.errors()[0]['msg']}", 422) from error


def diff_bundles(old: SnapshotBundle | None, new: SnapshotBundle) -> dict:
    def key(plan: PlanRecord) -> tuple:
        return (plan.college_code, plan.major_code, plan.batch, plan.first_subject)

    old_map = {key(plan): plan for plan in old.plans} if old else {}
    new_map = {key(plan): plan for plan in new.plans}
    added = [k for k in new_map if k not in old_map]
    removed = [k for k in old_map if k not in new_map]
    changed = [
        k for k in new_map
        if k in old_map and old_map[k].model_dump() != new_map[k].model_dump()
    ]
    counts: dict[str, int] = {}
    for plan in new.plans:
        unit = f"{plan.batch}-{plan.first_subject}"
        counts[unit] = counts.get(unit, 0) + 1
    return {
        "added": len(added), "removed": len(removed), "changed": len(changed),
        "added_keys": ["·".join(k) for k in added[:20]],
        "removed_keys": ["·".join(k) for k in removed[:20]],
        "counts": counts,
        "history_records": len(new.history), "segment_tables": len(new.segments),
    }


def merge_plans(current: SnapshotBundle | None, plans: list[PlanRecord],
                source: SourceRef, year: int = 2026) -> SnapshotBundle:
    """把导入的计划并入当前快照（按代号键覆盖），保留历史与分段表。"""
    base = current.model_copy(deep=True) if current else SnapshotBundle(
        year=year, province="河北", label="导入快照", sources={}, plans=[],
    )
    base.sources[source.id] = source
    merged = { (p.college_code, p.major_code, p.batch, p.first_subject): p for p in base.plans }
    for plan in plans:
        merged[(plan.college_code, plan.major_code, plan.batch, plan.first_subject)] = plan
    base.plans = list(merged.values())
    base.label = f"{base.label}（含导入 {len(plans)} 条）" if base.label else "导入快照"
    return base


def bundle_digest(bundle: SnapshotBundle) -> str:
    return hashlib.sha256(bundle.model_dump_json().encode()).hexdigest()
