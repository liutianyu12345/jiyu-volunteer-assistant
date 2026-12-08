# -*- coding: utf-8 -*-
"""后端全链路集成测试：真实 Playwright 走内置河北模拟站闭环。

档案 → 生成方案 → 审核 → 任务授权 → 逐行填写回读 → 确认代提交 → 回执去重 → 导出。
使用临时数据库与合成快照，无头浏览器（仅测试环境）。
"""
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from tests.test_hebei_core import make_bundle

_TEMP = tempfile.TemporaryDirectory()
_PORT = 0
with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    _PORT = probe.getsockname()[1]

os.environ["APP_PORT"] = str(_PORT)
os.environ["ADMISSIONS_DB_PATH"] = str(Path(_TEMP.name) / "e2e.sqlite")
os.environ["BROWSER_HEADLESS"] = "true"

import backend.agent.hebei.data as hebei_data  # noqa: E402

_BUNDLE_PATH = Path(_TEMP.name) / "hebei_test_bundle.json"
_BUNDLE_PATH.write_text(make_bundle(plan_count=8).model_dump_json(), encoding="utf-8")
hebei_data.BUNDLE = _BUNDLE_PATH

import uvicorn  # noqa: E402
from backend.main import app, proactor_loop_factory  # noqa: E402

ORIGIN = f"http://127.0.0.1:{_PORT}"


def request(method: str, path: str, payload=None, raw: bytes | None = None):
    data = raw if raw is not None else (
        json.dumps(payload).encode() if payload is not None else None
    )
    req = urllib.request.Request(ORIGIN + path, data=data, method=method, headers={
        "Content-Type": "application/json" if raw is None else "application/octet-stream",
    })
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = response.read()
            return response.status, json.loads(body) if body else None
    except urllib.error.HTTPError as error:
        body = error.read()
        try:
            return error.code, json.loads(body)
        except json.JSONDecodeError:
            return error.code, {"detail": body.decode("utf-8", "replace")}


class E2EApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = uvicorn.Server(uvicorn.Config(
            app, host="127.0.0.1", port=_PORT, log_level="warning",
            loop="backend.main:proactor_loop_factory",
        ))
        cls.thread = threading.Thread(target=cls.server.run, daemon=True)
        cls.thread.start()
        deadline = time.time() + 30
        while time.time() < deadline:
            try:
                status, _ = request("GET", "/api/desktop/health")
                if status == 200:
                    return
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("后端未能启动")

    @classmethod
    def tearDownClass(cls):
        cls.server.should_exit = True
        cls.thread.join(timeout=15)
        _TEMP.cleanup()

    def wait_state(self, task_id: str, states: tuple[str, ...], timeout: float = 90):
        deadline = time.time() + timeout
        last = None
        while time.time() < deadline:
            status, task = request("GET", f"/api/hebei/tasks/{task_id}")
            self.assertEqual(status, 200)
            last = task["state"]
            if last in states:
                return task
            if last == "已暂停":
                self.fail(f"任务暂停：{task['pause_reason']}")
            time.sleep(0.4)
        self.fail(f"任务未在 {timeout}s 内到达 {states}，当前 {last}")

    def _run_batch_loop(self, batch: str):
        """96 条完整闭环：编码、排序、保存、导出、预填与回读。"""
        from openpyxl import load_workbook
        status, profile = request("POST", "/api/hebei/profiles", {"label": f"96条{batch}"})
        self.assertEqual(status, 201)
        status, profile = request("PUT", f"/api/hebei/profiles/{profile['id']}", {
            "version": 0,
            "patch": {
                "first_subject": "物理", "electives": ["化学", "生物"],
                "score": {"value": 600, "source": "考生确认", "confirmed": True},
                "rank": {"value": 10000, "source": "考生确认", "confirmed": True},
            },
        })
        self.assertEqual(status, 200)
        status, created = request("POST", "/api/hebei/plans", {
            "profile_id": profile["id"], "batch": batch, "target_count": 96,
        })
        self.assertEqual(status, 201, created)
        plan = created["plan"]
        self.assertEqual(len(plan["versions"][-1]["items"]), 96)
        self.assertFalse(created["report"]["shortage"])

        # 第 97 条超限被拒，前 96 条完整保留
        import backend.main as main_mod
        chosen = {item["plan_id"] for item in plan["versions"][-1]["items"]}
        extra = next(
            record for record in main_mod.catalog.bundle.plans
            if record.batch == batch and record.first_subject == "物理"
            and record.plan_id not in chosen
        )
        status, over = request("POST", f"/api/hebei/plans/{plan['id']}/changes", {
            "expected_version": plan["current_version"],
            "actions": [{"op": "insert", "item": {
                "plan_id": extra.plan_id, "college_code": extra.college_code,
                "major_code": extra.major_code,
            }}],
        })
        self.assertEqual(status, 422)
        self.assertIn("96", over["detail"])
        status, unchanged = request("GET", f"/api/hebei/plans/{plan['id']}")
        self.assertEqual(len(unchanged["versions"][-1]["items"]), 96)

        status, report = request("POST", f"/api/hebei/plans/{plan['id']}/review", {})
        self.assertEqual(status, 200)
        self.assertEqual([i for i in report["items"] if i["severity"] == "阻断"], [])
        status, task = request("POST", "/api/hebei/tasks", {
            "plan_id": plan["id"], "review_id": report["review_id"],
        })
        self.assertEqual(status, 201)
        status, _ = request("POST", f"/api/hebei/tasks/{task['id']}/authorize", {
            "plan_version": plan["current_version"], "review_id": report["review_id"],
        })
        self.assertEqual(status, 200)
        task = self.wait_state(task["id"], ("待本人提交",), timeout=180)
        self.assertEqual(task["filled"], 96)
        status, submitted = request("POST", f"/api/hebei/tasks/{task['id']}/confirm-submit", {})
        self.assertEqual(status, 200)
        task = self.wait_state(task["id"], ("已核实",))
        self.assertEqual(len(task["receipt"]["rows"]), 96)

        # 导出 96 条完整
        status, preview = request("POST", "/api/hebei/exports/preview", {
            "plan_id": plan["id"], "format": "xlsx",
        })
        self.assertEqual(status, 200)
        target = str(Path(_TEMP.name) / f"export96-{batch}.xlsx")
        status, _ = request("POST", "/api/hebei/exports", {
            "request_id": preview["request_id"], "path": target,
        })
        self.assertEqual(status, 200)
        workbook = load_workbook(target)
        sheet = workbook["志愿主表"]
        codes = [row[1].value for row in sheet.iter_rows(min_row=1) if row[1].value]
        self.assertIn("0001", codes)  # 前导零文本保留
        data_rows = [row for row in sheet.iter_rows() if isinstance(row[0].value, int)]
        self.assertEqual(len(data_rows), 96)
        workbook.close()

    def test_96_both_batches(self):
        # 重新装载含本科/专科各 120 条候选的快照（档位配额均衡）。
        from backend.agent.hebei.models import SnapshotBundle
        quota_tiers = ["冲"] * 19 + ["稳"] * 34 + ["保"] * 29 + ["垫"] * 14
        ranks_map = {"冲": [9300, 9700], "稳": [10200, 10600],
                     "保": [11200, 11600], "垫": [12800, 13200]}
        history_ranks = {index: ranks_map[tier] for index, tier in enumerate(quota_tiers)}
        base = make_bundle(plan_count=120, history_ranks=history_ranks).model_dump()
        zhuanke = make_bundle(plan_count=120, history_ranks=history_ranks).model_dump()
        for plan in zhuanke["plans"]:
            plan["batch"] = "专科批"
            plan["plan_id"] = "zk-" + plan["plan_id"]
        for record in zhuanke["history"]:
            record["batch"] = "专科批"
        base["plans"].extend(zhuanke["plans"])
        base["history"].extend(zhuanke["history"])
        bundle = SnapshotBundle.model_validate(base)
        import backend.main as main_mod
        digest = "digest-96both"
        main_mod.store.install_snapshot(bundle, digest)
        main_mod.catalog.bundle, main_mod.catalog.digest = bundle, digest
        try:
            self._run_batch_loop("本科批")
            self._run_batch_loop("专科批")
        finally:
            main_mod.store.install_snapshot(
                SnapshotBundle.model_validate_json(_BUNDLE_PATH.read_text(encoding="utf-8")),
                "digest-test",
            )
            restored = main_mod.store.current_snapshot()
            main_mod.catalog.bundle, main_mod.catalog.digest = restored

    def test_full_loop(self):
        # 1. 建档
        status, profile = request("POST", "/api/hebei/profiles", {"label": "集成考生"})
        self.assertEqual(status, 201)
        status, profile = request("PUT", f"/api/hebei/profiles/{profile['id']}", {
            "version": 0,
            "patch": {
                "first_subject": "物理", "electives": ["化学", "生物"],
                "score": {"value": 600, "source": "考生确认", "confirmed": True},
                "rank": {"value": 10000, "source": "考生确认", "confirmed": True},
            },
        })
        self.assertEqual(status, 200)

        # 2. 生成方案（候选不足样本：8 条候选 < 96 目标）
        status, created = request("POST", "/api/hebei/plans", {
            "profile_id": profile["id"], "batch": "本科批", "target_count": 96,
        })
        self.assertEqual(status, 201)
        plan = created["plan"]
        self.assertTrue(created["report"]["shortage"])
        self.assertLess(len(plan["versions"][-1]["items"]), 96)

        # 3. 审核
        status, report = request("POST", f"/api/hebei/plans/{plan['id']}/review", {})
        self.assertEqual(status, 200)
        blocked = [item for item in report["items"] if item["severity"] == "阻断"]
        self.assertEqual(blocked, [])

        # 4. 任务与授权
        status, task = request("POST", "/api/hebei/tasks", {
            "plan_id": plan["id"], "review_id": report["review_id"],
        })
        self.assertEqual(status, 201)
        self.assertEqual(task["state"], "待授权")
        status, authorized = request("POST", f"/api/hebei/tasks/{task['id']}/authorize", {
            "plan_version": plan["current_version"], "review_id": report["review_id"],
        })
        self.assertEqual(status, 200)

        # 5. 填写与回读 → 待本人提交
        task = self.wait_state(task["id"], ("待本人提交",))
        self.assertEqual(task["filled"], task["total"])
        self.assertTrue(all(row["matches"] for row in task["rows"] if row["expected_college"]))

        # 6. 确认代提交 → 已核实 + 回执
        status, submitted = request("POST", f"/api/hebei/tasks/{task['id']}/confirm-submit", {})
        self.assertEqual(status, 200)
        task = self.wait_state(task["id"], ("已核实",))
        receipt = task["receipt"]
        self.assertTrue(receipt["number"].startswith("HBM2026-"))
        self.assertEqual(len(receipt["rows"]), task["total"])

        # 7. 回执去重：模拟站 receipt 端点一致；重复 confirm 被状态机拒绝
        status, mock_receipt = request("GET", f"/api/hebei-mock/{task['id']}/receipt")
        self.assertEqual(status, 200)
        self.assertEqual(mock_receipt["number"], receipt["number"])
        status, again = request("POST", f"/api/hebei/tasks/{task['id']}/confirm-submit", {})
        self.assertEqual(status, 409)

        # 8. 导出授权写入
        status, preview = request("POST", "/api/hebei/exports/preview", {
            "plan_id": plan["id"], "format": "xlsx",
        })
        self.assertEqual(status, 200)
        target = str(Path(_TEMP.name) / "export.xlsx")
        status, written = request("POST", "/api/hebei/exports", {
            "request_id": preview["request_id"], "path": target,
        })
        self.assertEqual(status, 200)
        self.assertTrue(Path(target).is_file())
        # 覆盖保护
        status, conflict = request("POST", "/api/hebei/exports", {
            "request_id": preview["request_id"], "path": target,
        })
        self.assertEqual(status, 409)

        # 9. 对话编辑与版本冲突
        status, chat = request("POST", "/api/hebei/chat", {
            "profile_id": profile["id"], "plan_id": plan["id"],
            "message": "把第 1 条移到第 3 位",
        })
        self.assertEqual(status, 200)
        self.assertIn("移到第 3 位", chat["reply"])
        status, stale = request("POST", f"/api/hebei/plans/{plan['id']}/changes", {
            "expected_version": 1, "actions": [],
        })
        self.assertEqual(status, 409)

        # 10. 正式站受控拒绝 + 人工指引
        status, official = request("POST", "/api/hebei/tasks", {
            "plan_id": plan["id"], "review_id": report["review_id"], "mode": "河北正式",
        })
        self.assertEqual(status, 409)
        status, guidance = request(
            "GET", f"/api/hebei/official/guidance?plan_id={plan['id']}"
        )
        self.assertEqual(status, 200)
        self.assertEqual(guidance["mode"], "人工对照填写")
        self.assertTrue(guidance["rows"])


if __name__ == "__main__":
    unittest.main()
