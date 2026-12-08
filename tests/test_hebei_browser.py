"""河北浏览器任务服务测试：不启动真实浏览器，覆盖校验、回执去重与状态机。"""
import asyncio
import hashlib
import tempfile
import unittest
from pathlib import Path

from backend.agent.hebei.browser import TaskService
from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    BrowserTask, Fact, Plan, PlanItem, PlanRecord, ReviewItem, ReviewReport,
    SnapshotBundle, SourceRef, WorkflowError,
)
from backend.agent.hebei.rules import RULES_VERSION
from backend.agent.hebei.store import HebeiStore

DIGEST = "digest-test"


def make_bundle() -> SnapshotBundle:
    """2 院校 4 计划，院校代号含前导零。"""
    source = SourceRef(
        id="src-1", publisher="河北省教育考试院",
        title="2026 年河北省普通高校招生计划（合成演练数据）",
        url="https://example.invalid/hebei/2026/plans",
    )
    plans = [
        PlanRecord(plan_id="p-0021-01", college_code="0021", major_code="01",
                   college="燕山大学（合成）", major="计算机科学与技术",
                   batch="本科批", first_subject="物理", quota=30, source_id="src-1"),
        PlanRecord(plan_id="p-0021-02", college_code="0021", major_code="02",
                   college="燕山大学（合成）", major="软件工程",
                   batch="本科批", first_subject="物理", quota=20, source_id="src-1"),
        PlanRecord(plan_id="p-0102-01", college_code="0102", major_code="01",
                   college="河北大学（合成）", major="法学",
                   batch="本科批", first_subject="物理", quota=15, source_id="src-1"),
        PlanRecord(plan_id="p-0102-03", college_code="0102", major_code="03",
                   college="河北大学（合成）", major="汉语言文学",
                   batch="本科批", first_subject="物理", quota=10, source_id="src-1"),
    ]
    return SnapshotBundle(year=2026, label="测试快照", sources={"src-1": source}, plans=plans)


class HebeiBrowserTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = HebeiStore(str(Path(self.directory.name) / "hebei.sqlite"))
        self.store.setup()
        self.bundle = make_bundle()
        self.store.install_snapshot(self.bundle, DIGEST)
        self.catalog = HebeiCatalog(self.store)
        self.catalog.bundle = self.bundle
        self.catalog.digest = DIGEST
        self.service = TaskService(self.store, self.catalog, "http://127.0.0.1:8000")
        # 状态机测试不开浏览器：屏蔽后台执行协程的启动。
        self.service._launch = lambda task_id: None

        self.profile = self.store.create_profile("测试考生")

        def fill(profile):
            profile.first_subject = "物理"
            profile.electives = ["化学", "生物"]
            profile.rank = Fact(value=50000, source="考生确认", confirmed=True)
            profile.score = Fact(value=560, source="考生确认", confirmed=True)

        self.profile = self.store.edit_profile(self.profile.id, 0, fill)

        items = [
            PlanItem(plan_id=record.plan_id, college_code=record.college_code,
                     major_code=record.major_code)
            for record in self.bundle.plans
        ]
        self.plan = Plan(id="plan-1", profile_id=self.profile.id, name="测试方案",
                         batch="本科批", round="集中填报", year=2026, first_subject="物理")
        self.plan.append_version(items, "初始方案", self.profile.version, DIGEST, RULES_VERSION)
        self.store.save_new_plan(self.plan)

        self.review = ReviewReport(
            review_id="rev-ok", plan_id=self.plan.id, plan_version=1,
            profile_version=self.profile.version, snapshot_id=DIGEST,
            rules_version=RULES_VERSION,
            items=[ReviewItem(check="批次与轮次", severity="通过", evidence="本科批 · 集中填报")],
        )
        self.store.save_review(self.review)

    def create_task(self, mode="内置模拟", review_id="rev-ok"):
        return self.service.create_task(self.plan, 1, review_id, mode=mode)

    def arm(self, task, token="tok-abc", state="待本人提交"):
        """手动进入已授权状态（不启动浏览器），供回执与状态机测试使用。"""
        task.approval_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        task.authorized_version = task.plan_version
        task.state = state
        self.store.save_task(task)
        self.service._tokens[task.id] = token
        return task

    def target_rows(self):
        return [{"college_code": item.college_code, "major_code": item.major_code}
                for item in self.plan.version(1).items]

    def assert_workflow(self, status_code, call):
        with self.assertRaises(WorkflowError) as caught:
            call()
        self.assertEqual(status_code, caught.exception.status_code)
        return str(caught.exception)


class CreateTaskTests(HebeiBrowserTestCase):
    def test_create_ok(self):
        task = self.create_task()
        self.assertEqual("待授权", task.state)
        self.assertEqual(4, task.total)
        self.assertEqual("内置模拟", task.mode)
        self.assertIsNone(task.approval_hash)
        self.assertTrue(task.target_url.endswith(f"/hebei-mock/{task.id}"))
        events = self.store.task_events_after(task.id, 0)
        self.assertTrue(any("等待本人授权" in payload for _, payload in events))

    def test_blocked_review_rejected(self):
        blocked = ReviewReport(
            review_id="rev-blocked", plan_id=self.plan.id, plan_version=1,
            profile_version=self.profile.version, snapshot_id=DIGEST,
            rules_version=RULES_VERSION,
            items=[ReviewItem(check="代号存在", severity="阻断", row=1, evidence="代号不在快照")],
        )
        self.store.save_review(blocked)
        message = self.assert_workflow(409, lambda: self.create_task(review_id="rev-blocked"))
        self.assertIn("阻断", message)

    def test_stale_review_rejected(self):
        stale = self.review.model_copy(update={"review_id": "rev-stale", "plan_version": 2})
        self.store.save_review(stale)
        self.assert_workflow(409, lambda: self.create_task(review_id="rev-stale"))
        stale_snapshot = self.review.model_copy(
            update={"review_id": "rev-snap", "snapshot_id": "other-digest"})
        self.store.save_review(stale_snapshot)
        self.assert_workflow(409, lambda: self.create_task(review_id="rev-snap"))

    def test_missing_review_404(self):
        self.assert_workflow(404, lambda: self.create_task(review_id="rev-none"))

    def test_official_mode_409(self):
        message = self.assert_workflow(409, lambda: self.create_task(mode="河北正式"))
        self.assertIn("正式站受控接入未启用", message)

    def test_official_single_active_task(self):
        existing = BrowserTask(id="official-1", profile_id=self.profile.id,
                               plan_id=self.plan.id, plan_version=1, review_id="rev-ok",
                               mode="河北正式", state="填写")
        self.store.save_task(existing)
        message = self.assert_workflow(409, lambda: self.create_task(mode="河北正式"))
        self.assertIn("正式任务", message)

    def test_unknown_mode_422(self):
        self.assert_workflow(422, lambda: self.create_task(mode="未知模式"))


class SubmissionTests(HebeiBrowserTestCase):
    def test_wrong_token_403(self):
        task = self.arm(self.create_task())
        self.assert_workflow(403, lambda: self.service.accept_submission(
            task.id, "wrong-token", self.target_rows()))

    def test_rows_mismatch_409(self):
        task = self.arm(self.create_task())
        rows = self.target_rows()
        rows[0], rows[1] = rows[1], rows[0]  # 顺序不一致
        self.assert_workflow(409, lambda: self.service.accept_submission(
            task.id, "tok-abc", rows))
        bad = self.target_rows()
        bad[0]["college_code"] = "9999"
        self.assert_workflow(409, lambda: self.service.accept_submission(
            task.id, "tok-abc", bad))

    def test_success_receipt_and_persistence(self):
        task = self.arm(self.create_task())
        receipt = self.service.accept_submission(task.id, "tok-abc", self.target_rows())
        self.assertTrue(receipt["number"].startswith("HBM2026-"))
        self.assertEqual(1, receipt["plan_version"])
        self.assertEqual(4, len(receipt["rows"]))
        self.assertTrue(all(row["matches"] for row in receipt["rows"]))
        self.assertEqual("0021", receipt["rows"][0]["actual_college"])
        stored = self.store.get_task(task.id)
        self.assertIsNotNone(stored.receipt)
        self.assertEqual(receipt["number"], stored.receipt.number)

    def test_duplicate_submission_returns_original(self):
        task = self.arm(self.create_task())
        first = self.service.accept_submission(task.id, "tok-abc", self.target_rows())
        again = self.service.accept_submission(task.id, "tok-abc", self.target_rows())
        self.assertEqual(first["number"], again["number"])
        # 去重优先：即便令牌已更换，同一授权版本仍返回原回执
        third = self.service.accept_submission(task.id, "another-token", self.target_rows())
        self.assertEqual(first["number"], third["number"])

    def test_missing_task_404(self):
        self.assert_workflow(404, lambda: self.service.accept_submission(
            "no-such-task", "tok-abc", self.target_rows()))

    def test_submit_requires_ready_state(self):
        task = self.arm(self.create_task(), state="填写")
        self.assert_workflow(409, lambda: self.service.accept_submission(
            task.id, "tok-abc", self.target_rows()))


class MockConfigTests(HebeiBrowserTestCase):
    def test_config_codes_keep_leading_zeros(self):
        task = self.create_task()
        config = self.service.mock_config(task.id)
        self.assertEqual(96, config["max_choices"])
        self.assertEqual("本科批", config["batch"])
        self.assertEqual("集中填报", config["round"])
        self.assertEqual("物理", config["first_subject"])
        self.assertEqual(2026, config["year"])
        self.assertEqual({"0021", "0102"}, {c["code"] for c in config["colleges"]})
        self.assertEqual({"01", "02"}, {m["code"] for m in config["majors"]["0021"]})
        self.assertEqual({"01", "03"}, {m["code"] for m in config["majors"]["0102"]})
        self.assertIsNone(config["receipt"])

    def test_config_receipt_after_submit(self):
        task = self.arm(self.create_task())
        receipt = self.service.accept_submission(task.id, "tok-abc", self.target_rows())
        config = self.service.mock_config(task.id)
        self.assertEqual(receipt["number"], config["receipt"]["number"])
        self.assertEqual(receipt["number"], self.service.get_receipt(task.id)["number"])


class StateMachineTests(HebeiBrowserTestCase):
    def test_pause_resume_stop(self):
        task = self.arm(self.create_task(), state="填写")

        async def scenario():
            paused = await self.service.pause(task.id)
            self.assertEqual("已暂停", paused.state)
            self.assertTrue(paused.pause_reason)
            resumed = await self.service.resume(task.id)
            self.assertEqual("定位并核实", resumed.state)
            self.assertEqual("", resumed.pause_reason)
            stopped = await self.service.stop(task.id)
            self.assertEqual("已停止", stopped.state)
            self.assertNotIn(task.id, self.service._pages)
            # 停止为终态：幂等返回，不再接受暂停
            again = await self.service.stop(task.id)
            self.assertEqual("已停止", again.state)

        asyncio.run(scenario())
        events = self.store.task_events_after(task.id, 0)
        self.assertTrue(any("暂停" in payload for _, payload in events))
        self.assertTrue(any("恢复" in payload for _, payload in events))

    def test_pause_before_authorize_rejected(self):
        task = self.create_task()
        self.assert_workflow(409, lambda: asyncio.run(self.service.pause(task.id)))

    def test_resume_requires_paused(self):
        task = self.arm(self.create_task(), state="填写")
        self.assert_workflow(409, lambda: asyncio.run(self.service.resume(task.id)))

    def test_resume_revalidates_binding(self):
        task = self.arm(self.create_task(), state="已暂停")
        self.catalog.digest = "changed-digest"
        message = self.assert_workflow(409, lambda: asyncio.run(self.service.resume(task.id)))
        self.assertIn("快照", message)
        self.assertEqual("已暂停", self.store.get_task(task.id).state)

    def test_resume_after_restart_requires_reauthorize(self):
        task = self.arm(self.create_task(), state="已暂停")
        del self.service._tokens[task.id]  # 服务重启后内存令牌丢失
        message = self.assert_workflow(409, lambda: asyncio.run(self.service.resume(task.id)))
        self.assertIn("重新授权", message)

    def test_authorize_version_mismatch(self):
        task = self.create_task()
        self.assert_workflow(409, lambda: asyncio.run(
            self.service.authorize(task.id, 99, "rev-ok")))

    def test_confirm_submit_state_and_mode_guards(self):
        task = self.arm(self.create_task(), state="填写")
        self.assert_workflow(409, lambda: asyncio.run(self.service.confirm_submit(task.id)))
        official = self.arm(self.create_task(), state="待本人提交")
        official.mode = "河北正式"
        self.store.save_task(official)
        self.assert_workflow(409, lambda: asyncio.run(self.service.confirm_submit(official.id)))

    def test_recover_marks_intermediate_paused(self):
        running = self.arm(self.create_task(), state="回读")
        waiting = self.arm(self.create_task(), state="待本人提交")
        done = self.arm(self.create_task(), state="已核实")
        recovered = self.service.recover()
        ids = {task.id for task in recovered}
        self.assertIn(running.id, ids)
        self.assertIn(waiting.id, ids)
        self.assertNotIn(done.id, ids)
        for task_id in (running.id, waiting.id):
            stored = self.store.get_task(task_id)
            self.assertEqual("已暂停", stored.state)
            self.assertEqual("服务重启，请恢复任务", stored.pause_reason)
        self.assertEqual("已核实", self.store.get_task(done.id).state)


if __name__ == "__main__":
    unittest.main()
