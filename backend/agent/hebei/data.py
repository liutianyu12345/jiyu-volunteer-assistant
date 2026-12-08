"""河北招生数据目录：快照导入、校验、覆盖报告、分段表换算与历史投档查询。

快照以内容摘要判断是否更新；发布原子化，保留上一份可用快照。
每条数据保留发布机构、原文链接与定位信息，供界面回查。
"""
import hashlib
import json
import os
from pathlib import Path

from backend.agent.hebei.models import (
    HistoryRecord, PlanRecord, SegmentTable, SnapshotBundle, WorkflowError,
)
from backend.agent.hebei.rules import (
    PROVINCE, RULES_VERSION, check_scope, rank_band, rounds_of,
)
from backend.agent.hebei.store import HebeiStore

BUNDLE = Path(os.getenv(
    "ADMISSIONS_SNAPSHOT_PATH",
    str(Path(__file__).resolve().parents[2] / "data" / "hebei_2026.json"),
))


class HebeiCatalog:
    def __init__(self, store: HebeiStore):
        self.store = store
        self.bundle: SnapshotBundle | None = None
        self.digest: str = ""
        self.last_checked: str = ""
        self._index_bundle = None
        self._major_index: dict = {}
        self._college_index: dict = {}
        self._years: dict = {}

    def _ensure_index(self) -> None:
        if self._index_bundle is self.bundle:
            return
        self._major_index = {}
        self._college_index = {}
        self._name_index = {}
        self._college_name_index = {}
        self._years = {}
        bundle = self.bundle
        if bundle is not None:
            for record in bundle.history:
                if record.granularity == "专业" and record.college_code and record.major_code:
                    key = (record.batch, record.first_subject, record.round,
                           record.college_code, record.major_code)
                    self._major_index.setdefault(key, []).append(record)
                    name_key = (record.batch, record.first_subject, record.round,
                                record.college.strip(), (record.major or "").strip())
                    self._name_index.setdefault(name_key, []).append(record)
                    years_key = (record.batch, record.first_subject)
                    self._years.setdefault(years_key, set()).add(record.year)
                elif record.granularity == "院校" and record.college_code:
                    key = (record.batch, record.first_subject, record.round, record.college_code)
                    self._college_index.setdefault(key, []).append(record)
                    name_key = (record.batch, record.first_subject, record.round, record.college.strip())
                    self._college_name_index.setdefault(name_key, []).append(record)
        self._index_bundle = bundle

    def setup(self, path: Path | None = None) -> None:
        """启动检查更新：快照文件变化时导入；否则保留库内快照（含用户导入）。"""
        from backend.agent.hebei.models import now_iso
        path = path or BUNDLE
        current = self.store.current_snapshot()
        if path.is_file():
            contents = path.read_bytes()
            digest = hashlib.sha256(contents).hexdigest()
            if self.store.file_baseline() != digest:
                bundle = SnapshotBundle.model_validate_json(contents)
                self.store.install_snapshot(bundle, digest)
                self.store.set_file_baseline(digest)
                self.bundle, self.digest = bundle, digest
                self.last_checked = now_iso()
                return
        if current:
            self.bundle, self.digest = current

    def refresh(self, path: Path | None = None) -> dict:
        """手动刷新：重新读取快照文件，差异先校验再原子发布。"""
        before = self.digest
        self.setup(path)
        return {
            "changed": before != self.digest,
            "digest": self.digest,
            "last_checked": self.last_checked,
        }

    def require_bundle(self) -> SnapshotBundle:
        if self.bundle is None:
            raise WorkflowError("河北招生快照尚未导入，请先准备数据文件。", 503)
        return self.bundle

    # ---------- 覆盖与来源 ----------

    def coverage(self) -> dict:
        bundle = self.require_bundle()
        units = {}
        for batch in ("本科批", "专科批"):
            for subject in ("物理", "历史"):
                plans = [
                    plan for plan in bundle.plans
                    if plan.batch == batch and plan.first_subject == subject
                    and plan.status != "withdrawn"
                ]
                active = [plan for plan in plans if plan.status == "active"]
                history_years = sorted({
                    record.year for record in bundle.history
                    if record.batch == batch and record.first_subject == subject
                })
                segment = next(
                    (table for table in bundle.segments
                     if table.first_subject == subject and table.year == bundle.year),
                    None,
                )
                units[f"{batch}-{subject}"] = {
                    "plan_count": len(plans),
                    "active_count": len(active),
                    "pending_count": len(plans) - len(active),
                    "college_count": len({plan.college_code for plan in plans}),
                    "rounds": {
                        round_name: sum(1 for plan in plans if round_name in plan.rounds)
                        for round_name in rounds_of(batch)
                    },
                    "history_years": history_years,
                    "segment_year": segment.year if segment else None,
                    "segment_rows": len(segment.rows) if segment else 0,
                    "complete": False,  # 部分覆盖回放快照，完整覆盖须有省级当年计划可对照
                }
        return {
            "year": bundle.year,
            "province": bundle.province,
            "label": bundle.label,
            "digest": self.digest,
            "rules_version": RULES_VERSION,
            "last_checked": self.last_checked,
            "units": units,
            "gaps": bundle.gaps,
            "sources": [source.model_dump() for source in bundle.sources.values()],
        }

    def source(self, source_id: str) -> dict | None:
        bundle = self.require_bundle()
        source = bundle.sources.get(source_id)
        return source.model_dump() if source else None

    # ---------- 计划查询 ----------

    def plans_for(self, batch: str, first_subject: str, round_name: str = "集中填报",
                  include_pending: bool = False) -> list[PlanRecord]:
        check_scope(batch, round_name)
        bundle = self.require_bundle()
        return [
            plan for plan in bundle.plans
            if plan.batch == batch and plan.first_subject == first_subject
            and round_name in plan.rounds
            and (plan.status == "active" or (include_pending and plan.status == "pending"))
        ]

    def get_plan(self, plan_id: str) -> PlanRecord | None:
        bundle = self.require_bundle()
        return next((plan for plan in bundle.plans if plan.plan_id == plan_id), None)

    # ---------- 分段表换算 ----------

    def segment_table(self, year: int, first_subject: str) -> SegmentTable | None:
        bundle = self.require_bundle()
        return next(
            (table for table in bundle.segments
             if table.year == year and table.first_subject == first_subject),
            None,
        )

    def band_for_score(self, year: int, first_subject: str, score: int) -> dict | None:
        """同分位次区间：累计人数减同分人数加一 至 累计人数。"""
        table = self.segment_table(year, first_subject)
        if table is None:
            return None
        row = next((row for row in table.rows if row.score == score), None)
        if row is None:
            return None
        low, high = rank_band(row.cumulative, row.same_count)
        return {
            "year": year, "first_subject": first_subject, "score": score,
            "rank_low": low, "rank_high": high,
            "cumulative": row.cumulative, "same_count": row.same_count,
            "source_id": table.source_id,
        }

    def conservative_rank(self, year: int, first_subject: str, score: int) -> int | None:
        """只有分数时按靠后端保守试算。"""
        band = self.band_for_score(year, first_subject, score)
        return band["rank_high"] if band else None

    # ---------- 历史投档 ----------

    def history_for(self, plan: PlanRecord, round_name: str = "集中填报") -> list[HistoryRecord]:
        """同省、同科类、同批次、同类轮次且专业口径可比的记录。

        河北院校/专业代号逐年变化：先按当年代号匹配，再按院校+专业名称
        联接其他年度（映射依据写入参考条目）。院校级口径不参与分档。
        """
        self.require_bundle()
        self._ensure_index()
        key = (plan.batch, plan.first_subject, round_name, plan.college_code, plan.major_code)
        name_key = (plan.batch, plan.first_subject, round_name,
                    plan.college.strip(), plan.major.strip())
        merged: dict[tuple, HistoryRecord] = {}
        for record in self._major_index.get(key, []) + self._name_index.get(name_key, []):
            if record.year <= self.bundle.year:
                merged.setdefault(
                    (record.year, record.level, record.college_code, record.major_code), record
                )
        return sorted(merged.values(), key=lambda record: record.year)

    def college_history(self, plan: PlanRecord, round_name: str = "集中填报") -> list[HistoryRecord]:
        self.require_bundle()
        self._ensure_index()
        key = (plan.batch, plan.first_subject, round_name, plan.college_code)
        name_key = (plan.batch, plan.first_subject, round_name, plan.college.strip())
        merged: dict[tuple, HistoryRecord] = {}
        for record in self._college_index.get(key, []) + self._college_name_index.get(name_key, []):
            if record.year <= self.bundle.year:
                merged.setdefault((record.year, record.level, record.college_code), record)
        return sorted(merged.values(), key=lambda record: record.year)

    def reference_years(self, batch: str, first_subject: str) -> list[int]:
        self.require_bundle()
        self._ensure_index()
        return sorted(self._years.get((batch, first_subject), set()), reverse=True)[:3]
