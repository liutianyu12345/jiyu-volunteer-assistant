from backend.agent.hebei.models import PlanItem, WorkflowError
# -*- coding: utf-8 -*-
"""河北核心引擎测试：规则、快照、推荐分档、审核、方案编辑与对话解析。"""
import tempfile
import unittest
from pathlib import Path

from backend.agent.hebei import conversation, planops, recommend, review
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    Fact, Plan, PlanItem, Profile, ReviewReport, SnapshotBundle, WorkflowError,
)
from backend.agent.hebei.rules import (
    MAX_CHOICES, elective_satisfied, rank_band, tier_of_ratio,
)
from backend.agent.hebei.store import HebeiStore


def make_bundle(plan_count=6, history_ranks=None):
    """合成快照：院校 0001..，专业 01..40，2025/2026 两年专业级投档。

    默认按 index%4 循环构造 冲/稳/保/垫 四档参考位次（学生位次 10000）。
    """
    sources = {
        "src-plan": {"id": "src-plan", "publisher": "测试考试院", "title": "测试计划",
                     "url": "https://example.com/plan", "locator": "表1"},
        "src-seg": {"id": "src-seg", "publisher": "测试考试院", "title": "测试分段表",
                    "url": "https://example.com/seg", "locator": "表2"},
        "src-td": {"id": "src-td", "publisher": "测试考试院", "title": "测试投档",
                   "url": "https://example.com/td", "locator": "表3"},
    }
    tier_ranks = {
        0: [9300, 9700],    # 中位 9500 → -5.3% 冲
        1: [10200, 10600],  # 中位 10400 → +3.8% 稳
        2: [11200, 11600],  # 中位 11400 → +12.3% 保
        3: [12800, 13200],  # 中位 13000 → +23% 垫
    }
    plans = []
    history = []
    for index in range(plan_count):
        college_code = f"{index // 40 + 1:04d}"
        major_code = f"{index % 40 + 1:02d}"
        plans.append({
            "plan_id": f"p{index}", "college_code": college_code, "major_code": major_code,
            "college": f"测试大学{college_code}", "major": f"专业{major_code}",
            "batch": "本科批", "first_subject": "物理",
            "elective_rule": {"type": "无要求", "subjects": []},
            "quota": 5, "tuition": 5000 + index * 1000, "city": "石家庄",
            "province_of_college": "河北", "source_id": "src-plan",
        })
        ranks = (history_ranks or {}).get(index, tier_ranks[index % 4])
        for year, rank in zip((2025, 2026), ranks):
            history.append({
                "year": year, "first_subject": "物理", "batch": "本科批",
                "round": "集中填报", "level": "投档", "granularity": "专业",
                "college_code": college_code, "college": f"测试大学{college_code}",
                "major_code": major_code, "major": f"专业{major_code}",
                "min_score": 600, "rank": rank, "source_id": "src-td",
            })
    segments = []
    for year in (2025, 2026):
        segments.append({
            "year": year, "first_subject": "物理", "source_id": "src-seg",
            "rows": [{"score": score, "cumulative": (750 - score) * 100, "same_count": 100}
                     for score in range(300, 701)],
        })
    return SnapshotBundle.model_validate({
        "year": 2026, "province": "河北", "label": "测试快照",
        "sources": sources, "plans": plans, "segments": segments,
        "history": history, "gaps": ["测试数据"],
    })


class CoreCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HebeiStore(str(Path(self.directory.name) / "test.sqlite"))
        self.store.setup()
        self.catalog = HebeiCatalog(self.store)
        self.bundle = make_bundle()
        self.store.install_snapshot(self.bundle, "digest-test")
        self.catalog.bundle, self.catalog.digest = self.bundle, "digest-test"
        self.profile = self.store.create_profile("考生A")

        def fill(current: Profile) -> None:
            current.first_subject = "物理"
            current.electives = ["化学", "生物"]
            current.score = Fact(value=600, source="考生确认", confirmed=True)
            current.rank = Fact(value=10000, source="考生确认", confirmed=True)
        self.profile = self.store.edit_profile(self.profile.id, 0, fill)


class RulesTests(unittest.TestCase):
    def test_elective_rules(self):
        self.assertTrue(elective_satisfied("无要求", [], ["化学", "生物"]))
        self.assertTrue(elective_satisfied("单科", ["化学"], ["化学", "生物"]))
        self.assertFalse(elective_satisfied("单科", ["化学"], ["生物", "地理"]))
        self.assertTrue(elective_satisfied("全部满足", ["化学", "生物"], ["化学", "生物"]))
        self.assertFalse(elective_satisfied("全部满足", ["化学", "生物"], ["化学", "地理"]))
        self.assertTrue(elective_satisfied("满足任一", ["化学", "生物"], ["生物", "地理"]))
        self.assertFalse(elective_satisfied("满足任一", ["化学", "生物"], ["政治", "地理"]))

    def test_rank_band_and_tiers(self):
        self.assertEqual(rank_band(1000, 100), (901, 1000))
        self.assertEqual(rank_band(1000, None), (1000, 1000))
        self.assertEqual(tier_of_ratio(-0.05), "冲")
        self.assertEqual(tier_of_ratio(0.0), "稳")
        self.assertEqual(tier_of_ratio(0.079), "稳")
        self.assertEqual(tier_of_ratio(0.08), "保")
        self.assertEqual(tier_of_ratio(0.199), "保")
        self.assertEqual(tier_of_ratio(0.20), "垫")
        self.assertIsNone(tier_of_ratio(-0.15))


class StoreTests(CoreCase):
    def test_profile_version_conflict(self):
        with self.assertRaises(WorkflowError):
            self.store.edit_profile(self.profile.id, 99, lambda current: None)

    def test_plan_version_conflict(self):
        plan, _ = recommend.generate_plan(self.catalog, self.store, self.profile, batch="本科批", target_count=3)
        with self.assertRaises(WorkflowError):
            self.store.edit_plan(plan.id, 99, lambda current: None)

    def test_snapshot_rollback(self):
        other = make_bundle(plan_count=2)
        self.store.install_snapshot(other, "digest-2")
        self.assertEqual(self.store.current_snapshot()[1], "digest-2")
        restored = self.store.rollback_snapshot()
        self.assertEqual(restored, "digest-test")

    def test_jiangsu_tables_removed(self):
        with self.store.connection() as connection:
            names = {row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )}
        self.assertNotIn("jiangsu_plans", names)
        self.assertNotIn("jiangsu_dataset", names)


class DataTests(CoreCase):
    def test_band_and_conservative_rank(self):
        band = self.catalog.band_for_score(2026, "物理", 600)
        self.assertEqual((band["rank_low"], band["rank_high"]), (14901, 15000))
        self.assertEqual(self.catalog.conservative_rank(2026, "物理", 600), 15000)
        self.assertIsNone(self.catalog.band_for_score(2024, "物理", 600))

    def test_history_comparability(self):
        plan = self.bundle.plans[0]
        records = self.catalog.history_for(plan)
        self.assertEqual([record.year for record in records], [2025, 2026])
        self.assertTrue(all(record.granularity == "专业" for record in records))


class RecommendTests(CoreCase):
    def test_reference_median_and_tier(self):
        # 学生位次 10000；p0 参考中位数 9500 → 比例 -5.3% → 冲
        candidates = recommend.build_candidates(self.catalog, self.profile, "本科批")
        candidate = next(item for item in candidates if item.plan.plan_id == "p0")
        self.assertEqual(candidate.reference.reference_rank, 9500)
        self.assertAlmostEqual(candidate.reference.ratio, -0.0526, places=3)
        self.assertEqual(candidate.tier, "冲")

    def test_volatility_downgrade(self):
        bundle = make_bundle(history_ranks={0: [9000, 13000]})  # 2025 靠前 → 保/垫降稳
        self.store.install_snapshot(bundle, "digest-v")
        self.catalog.bundle, self.catalog.digest = bundle, "digest-v"
        candidates = recommend.build_candidates(self.catalog, self.profile, "本科批")
        target = next(item for item in candidates if item.plan.plan_id == "p0")
        self.assertEqual(target.tier, "稳")
        self.assertIn("2025", target.reference.volatility)

    def test_single_year_insufficient(self):
        bundle = make_bundle()
        bundle.history[:] = [record for record in bundle.history if record.year == 2026]
        self.store.install_snapshot(bundle, "digest-s")
        self.catalog.bundle, self.catalog.digest = bundle, "digest-s"
        candidate = recommend.build_candidates(self.catalog, self.profile, "本科批")[0]
        self.assertFalse(candidate.reference.sufficient)
        self.assertIsNone(candidate.tier)
        self.assertIn("参考不足", candidate.reference.basis)

    def test_elective_conflict_blocks(self):
        bundle = make_bundle()
        bundle.plans[0].elective_rule.type = "单科"
        bundle.plans[0].elective_rule.subjects = ["思想政治"]
        self.store.install_snapshot(bundle, "digest-e")
        self.catalog.bundle, self.catalog.digest = bundle, "digest-e"
        candidates = recommend.build_candidates(self.catalog, self.profile, "本科批")
        target = next(item for item in candidates if item.plan.plan_id == "p0")
        self.assertEqual(target.eligibility, "禁报")

    def test_missing_single_subject_pending(self):
        from backend.agent.hebei.models import Restriction
        bundle = make_bundle()
        bundle.plans[0].restrictions = [Restriction(
            kind="单科", text="数学不低于110", subject="数学", min_score=110,
            source_id="src-plan",
        )]
        self.store.install_snapshot(bundle, "digest-m")
        self.catalog.bundle, self.catalog.digest = bundle, "digest-m"
        candidates = recommend.build_candidates(self.catalog, self.profile, "本科批")
        target = next(item for item in candidates if item.plan.plan_id == "p0")
        self.assertEqual(target.eligibility, "待核验")

    def test_generate_96_and_shortage(self):
        # 按默认比例 96 条的档位配额构造足量候选：冲19 稳34 保29 垫14
        quota_tiers = ["冲"] * 19 + ["稳"] * 34 + ["保"] * 29 + ["垫"] * 14
        ranks_map = {"冲": [9300, 9700], "稳": [10200, 10600],
                     "保": [11200, 11600], "垫": [12800, 13200]}
        history_ranks = {index: ranks_map[tier] for index, tier in enumerate(quota_tiers)}
        bundle = make_bundle(plan_count=120, history_ranks=history_ranks)
        self.store.install_snapshot(bundle, "digest-96")
        self.catalog.bundle, self.catalog.digest = bundle, "digest-96"
        plan, report = recommend.generate_plan(
            self.catalog, self.store, self.profile, batch="本科批", target_count=96,
        )
        self.assertEqual(len(plan.version().items), 96)
        self.assertEqual(report["generated"], 96)
        self.assertFalse(report["shortage"])
        # 候选不足
        small = make_bundle(plan_count=4)
        self.store.install_snapshot(small, "digest-small")
        self.catalog.bundle, self.catalog.digest = small, "digest-small"
        plan2, report2 = recommend.generate_plan(
            self.catalog, self.store, self.profile, batch="本科批", target_count=96,
        )
        self.assertLess(len(plan2.version().items), 96)
        self.assertTrue(report2["shortage"])

    def test_over_limit_rejected(self):
        plan, _ = recommend.generate_plan(self.catalog, self.store, self.profile, batch="本科批", target_count=3)
        items = plan.version().items
        with self.assertRaises(WorkflowError):
            plan.append_version(items * 40, "超限", 0, "digest-test", "hebei-2026.1")


class ReviewTests(CoreCase):
    def setUp(self):
        super().setUp()
        self.plan, _ = recommend.generate_plan(
            self.catalog, self.store, self.profile, batch="本科批", target_count=3,
        )

    def test_clean_review_passes(self):
        report = review.review_plan(self.catalog, self.store, self.profile, self.plan)
        self.assertFalse(report.blocked)
        self.assertTrue(report.usable_for_mock)

    def test_duplicate_blocks(self):
        version = self.plan.version()
        duplicated = version.items + [version.items[0]]

        def change(current: Plan) -> None:
            current.append_version(duplicated, "重复", self.profile.version, "digest-test", "hebei-2026.1")
        plan = self.store.edit_plan(self.plan.id, self.plan.current_version, change)
        report = review.review_plan(self.catalog, self.store, self.profile, plan)
        self.assertTrue(report.blocked)
        self.assertTrue(any(item.check == "重复项" for item in report.items))

    def test_unknown_code_blocks(self):
        version = self.plan.version()
        broken = [PlanItem(plan_id="ghost", college_code="9999", major_code="99")] + version.items[1:]

        def change(current: Plan) -> None:
            current.append_version(broken, "坏代号", self.profile.version, "digest-test", "hebei-2026.1")
        plan = self.store.edit_plan(self.plan.id, self.plan.current_version, change)
        report = review.review_plan(self.catalog, self.store, self.profile, plan)
        self.assertTrue(any(item.check == "代号存在" and item.severity == "阻断" for item in report.items))

    def test_snapshot_change_flags(self):
        other = make_bundle(plan_count=2)
        self.store.install_snapshot(other, "digest-new")
        self.catalog.bundle, self.catalog.digest = other, "digest-new"
        report = review.review_plan(self.catalog, self.store, self.profile, self.plan)
        self.assertTrue(any(item.check == "数据快照更新" for item in report.items))


class PlanOpsTests(CoreCase):
    def setUp(self):
        super().setUp()
        self.plan, _ = recommend.generate_plan(
            self.catalog, self.store, self.profile, batch="本科批", target_count=6,
        )

    def test_move_and_diff(self):
        version = self.plan.version()
        actions = [planops.ChangeAction(op="move", plan_id=version.items[0].plan_id, position=3)]
        items, summary = planops.apply_changes(self.catalog, version.items, actions)
        diff = planops.diff_items(version.items, items)
        self.assertEqual(items[2].plan_id, version.items[0].plan_id)
        self.assertTrue(diff["order_changed"])
        self.assertIn("移到第 3 位", summary)

    def test_filter_remove_tuition(self):
        version = self.plan.version()
        actions = [planops.ChangeAction(op="filter_remove", field="tuition", threshold=6000)]
        self.assertTrue(planops.needs_confirmation(actions))
        items, summary = planops.apply_changes(self.catalog, version.items, actions)
        self.assertTrue(all(
            self.catalog.get_plan(item.plan_id).tuition <= 6000 for item in items
        ))
        self.assertIn("剔除", summary)

    def test_locked_survives_sort_and_filter(self):
        version = self.plan.version()
        locked_id = version.items[0].plan_id
        actions = [
            planops.ChangeAction(op="lock", plan_id=locked_id),
            planops.ChangeAction(op="sort", by="tuition"),
        ]
        items, _ = planops.apply_changes(self.catalog, version.items, actions)
        self.assertEqual(items[0].plan_id, locked_id)
        self.assertTrue(items[0].locked)

    def test_restore_creates_preview(self):
        version = self.plan.version()
        items, summary = planops.apply_changes(
            self.catalog, version.items,
            [planops.ChangeAction(op="remove", plan_id=version.items[0].plan_id)],
        )

        def change(current: Plan) -> None:
            current.append_version(items, "删除", self.profile.version, "digest-test", "hebei-2026.1")
        plan = self.store.edit_plan(self.plan.id, self.plan.current_version, change)
        restored, summary = planops.restore_version(plan, 1)
        self.assertEqual(len(restored), len(version.items))
        self.assertIn("恢复版本 1", summary)


class ExperienceTests(CoreCase):
    def test_draft_isolation_and_revision(self):
        other = self.store.create_profile("临时考生")
        draft = self.store.draft(other.id, dict(version=0, fields={"score":570}, base={"score":None}))
        self.assertIsNone(self.store.draft(self.profile.id))
        self.assertIsNone(self.store.get_profile(other.id).score)
        self.assertEqual(self.store.get_profile(other.id).version, 0)
        with self.assertRaises(WorkflowError):
            self.store.draft(other.id, {"revision":"old"})
        self.assertEqual(self.store.draft(other.id),draft)
        self.store.delete_profile(other.id)
        with self.store.connection() as conn:
            self.assertEqual(conn.execute("select count(*) from hebei_drafts").fetchone()[0],0)

    def test_migrate_backup_and_reopen(self):
        import sqlite3
        from pathlib import Path
        from contextlib import closing
        from backend.agent.hebei.store import HebeiStore

        profile = self.store.create_profile("迁移副本")
        with self.store.connection(write=True) as db:
            for table in ("hebei_ux_migrations", "hebei_drafts", "hebei_favorites"):
                db.execute(f"DROP TABLE {table}")
        backup = str(Path(self.store.path).with_suffix(".before.sqlite"))
        with self.store.connection() as db, closing(sqlite3.connect(backup)) as copy:
            db.backup(copy)
        self.store.setup()
        self.store.setup()
        self.store.draft(profile.id, {"version": 0, "fields": {"score": 570}, "base": {}})
        self.store.favorites(profile.id, ("scope", "row"), {"note": "备选"})
        reopened = HebeiStore(self.store.path)
        self.assertEqual(reopened.get_profile(profile.id), profile)
        self.assertEqual(reopened.draft(profile.id)["fields"]["score"], 570)
        self.assertEqual(reopened.favorites(profile.id)[0]["note"], "备选")
        with closing(sqlite3.connect(backup)) as copy, self.store.connection() as db:
            copy.backup(db)
            self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='hebei_drafts'").fetchone())
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.store.get_profile(profile.id), profile)

    def test_no_rows_no_write(self):
        kwargs = dict(batch="专科批")
        _, report = recommend.generate_plan(self.catalog,self.store,self.profile,preview=True,**kwargs)
        self.assertEqual(report["generated"],0)
        with self.assertRaises(WorkflowError):
            recommend.generate_plan(self.catalog,self.store,self.profile,**kwargs)
        self.assertEqual(self.store.list_plans(self.profile.id), [])

    def test_pending_requires_consent_and_canonical_codes(self):
        self.bundle.plans[0].quota = None
        plan, _ = recommend.generate_plan(self.catalog,self.store,self.profile,batch="本科批")
        p = self.bundle.plans[0]
        item = PlanItem(plan_id=p.plan_id,college_code=p.college_code,major_code=p.major_code)
        act = planops.ChangeAction(op="insert",item=item)
        with self.assertRaises(WorkflowError):
            planops.checked_changes(self.catalog,self.profile,plan,[act],True)
        act.accept_pending = True
        new,_ = planops.checked_changes(self.catalog,self.profile,plan,[act],True)
        self.assertIn("待核验",new[-1].reason)
        p.status = "withdrawn"
        with self.assertRaises(WorkflowError):
            planops.checked_changes(self.catalog,self.profile,plan,[act],True)
        self.assertEqual(plan.current_version,1)
        good = plan.version().items[0]
        with self.assertRaises(WorkflowError):
            planops.checked_items(self.catalog, self.profile, plan.batch, plan.round, [good, item], True)
        with self.assertRaises(WorkflowError):
            planops.checked_items(self.catalog, self.profile, plan.batch, "征集1", [good], True)
        wrong_codes = good.model_copy(update={"college_code":"9999"})
        with self.assertRaises(WorkflowError):
            planops.checked_items(self.catalog, self.profile, plan.batch, plan.round, [wrong_codes], True)

    def test_old_and_empty_review(self):
        plan,_ = recommend.generate_plan(self.catalog,self.store,self.profile,batch="本科批")
        report = review.review_plan(self.catalog,self.store,self.profile,plan)
        revised = self.profile.model_copy(update={"version":self.profile.version+1})
        self.assertIn("档案",review.review_status(plan,revised,self.catalog,report))
        for change, message in [({"snapshot_id": "outdated"}, "快照"),
                                ({"rules_version": "previous"}, "规则"),
                                ({"plan_id": "other"}, "方案"),
                                ({"plan_version": report.plan_version+1}, "方案")]:
            old = report.model_copy(update=change)
            self.assertIn(message, review.review_status(plan, self.profile, self.catalog, old))
        plan.append_version([],"删除完毕",revised.version,self.catalog.digest,report.rules_version)
        with self.assertRaises(WorkflowError):
            review.review_plan(self.catalog,self.store,revised,plan)

    def test_pending_reason_codes(self):
        plan,_ = recommend.generate_plan(self.catalog,self.store,self.profile,batch="本科批")
        self.bundle.plans[0].status="pending"
        self.bundle.plans[0].quota=None
        report=review.review_plan(self.catalog,self.store,self.profile,plan)
        self.assertEqual({"plan_fields","quota_missing"},{i.reason_code for i in report.items if i.severity=="待核验"})


class ConversationTests(CoreCase):
    def chat(self, message, plan_id=None):
        import asyncio
        return asyncio.run(conversation.handle_chat(
            self.store, self.catalog, profile_id=self.profile.id,
            plan_id=plan_id, message=message,
        ))

    def test_chat_returns_selected_batch_and_valid_round(self):
        import asyncio
        result = asyncio.run(conversation.handle_chat(
            self.store, self.catalog, profile_id=self.profile.id, plan_id=None,
            message="查询专科批候选", context_batch="本科批", context_round="集中填报",
        ))
        self.assertEqual(result.scope, {"batch": "专科批", "round": "集中填报"})
        self.assertEqual(conversation._selected_round("", "本科批", None, "征集3"), "集中填报")

    def test_score_and_rank_recorded(self):
        result = self.chat("我考了628，位次12345")
        profile = self.store.get_profile(self.profile.id)
        self.assertEqual(profile.score.value, 628)
        self.assertEqual(profile.rank.value, 12345)
        self.assertFalse(profile.score.confirmed)
        self.assertFalse(profile.rank.confirmed)

    def test_hard_vs_soft_hebei(self):
        self.chat("只要河北的学校")
        profile = self.store.get_profile(self.profile.id)
        self.assertTrue(any(item.field == "city" for item in profile.preferences.hard))
        self.chat("尽量留河北")
        profile = self.store.get_profile(self.profile.id)
        self.assertTrue(any(item.label == "尽量留河北" for item in profile.preferences.soft))

    def test_tuition_ambiguity_asks(self):
        result = self.chat("学费不超过一万")
        self.assertTrue(any("每年还是总预算" in question for question in result.pending_questions))
        result = self.chat("学费每年不超过一万")
        profile = self.store.get_profile(self.profile.id)
        self.assertTrue(any(item.field == "tuition" for item in profile.preferences.hard))

    def test_generate_both_batches(self):
        result = self.chat("分别生成本科和专科两份方案，各96条")
        plans = self.store.list_plans(self.profile.id)
        self.assertEqual({plan.batch for plan in plans}, {"本科批"})
        self.assertTrue(all(item.batch=="本科批" for item in self.bundle.plans))
        self.assertIn("暂无", result.reply)
        self.assertTrue(all(p.version().items for p in plans))

    def test_review_and_fill_flow(self):
        self.chat("生成本科批方案 6 条")
        plan = self.store.list_plans(self.profile.id)[0]
        result = self.chat("审核这份本科方案", plan.id)
        self.assertIsNotNone(result.review)
        result = self.chat("用这份方案开始模拟填报", plan.id)
        self.assertIsNotNone(result.task)
        self.assertTrue(result.task["ready_to_create"])

    def test_export_request(self):
        self.chat("生成本科批方案 6 条")
        plan = self.store.list_plans(self.profile.id)[0]
        result = self.chat("把这个方案保存成 Excel 和 PDF", plan.id)
        self.assertIsNotNone(result.export_preview)


if __name__ == "__main__":
    unittest.main()
