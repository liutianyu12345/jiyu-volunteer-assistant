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

    def test_favorites_manual_plan_and_versions(self):
        import backend.main as service
        root = "/api/hebei"
        _, profile = request("POST", root + "/profiles", {"label": "对比样本"})
        path = root + "/profiles/" + profile["id"]
        status, profile = request("PUT", path, {"version": 0, "patch": {
            "first_subject": "物理", "electives": ["化学", "生物"],
            "rank": {"value": 10000, "source": "考生确认", "confirmed": True},
        }})
        self.assertEqual(status, 200, profile)
        scope = {"batch": "本科批", "round": "集中填报"}
        _, candidates = request("POST", root + "/candidates", dict(scope, profile_id=profile["id"]))
        snapshot = service.catalog.digest
        selected = [dict(scope, plan_id=c["plan"]["plan_id"], snapshot_id=snapshot)
                    for c in candidates["items"][:5]]
        self.assertEqual(len(selected), 5)
        for entry in selected:
            self.assertEqual(request("PUT", path + "/favorites", entry)[0], 200)
        request("PUT", path + "/favorites", dict(selected[0], note="家长意见"))
        favorites = request("GET", path + "/favorites")[1]["items"]
        self.assertEqual(len(favorites), 5)
        self.assertEqual(sum(f["note"] == "家长意见" for f in favorites), 1)
        for size, expected in ((1, 422), (2, 200), (4, 200), (5, 422)):
            self.assertEqual(request("POST", path + "/compare", selected[:size])[0], expected)
        mixed = [selected[0], dict(selected[1], round="征集填报")]
        self.assertEqual(request("POST", path + "/compare", mixed)[0], 422)
        rows = [{k: c["plan"][k] for k in ("plan_id", "college_code", "major_code")}
                for c in candidates["items"][:2]]
        body = dict(scope, items=rows, snapshot_id=snapshot, profile_id=profile["id"],
                    profile_version=profile["version"], accept_pending=True)
        status, result = request("POST", root + "/plans/manual", body)
        self.assertEqual(status, 201, result)
        plan_path = root + "/plans/" + result["plan"]["id"]
        actions = [{"op": "priority", "plan_id": rows[0]["plan_id"], "priority": "优先"}]
        command = dict(expected_version=1, actions=actions)
        for stale in ({"profile_version": 0}, {"snapshot_id": "changed"}):
            self.assertEqual(request("POST", plan_path + "/changes", dict(command, **stale))[0], 409)
        chosen = {"version": 1, "row": 1, "question": "为什么推荐该专业？"}
        code, explanation = request("POST", plan_path + "/explain", chosen)
        self.assertEqual(code, 200, explanation)
        self.assertEqual(explanation["selected"]["plan"]["plan_id"], rows[0]["plan_id"])
        self.assertIn("snapshot_id", explanation)
        self.assertEqual(request("POST", plan_path + "/changes", dict(command, preview_only=True))[0], 200)
        self.assertEqual(request("GET", plan_path)[1]["current_version"], 1)
        status, changed = request("POST", plan_path + "/changes", command)
        self.assertEqual(status, 200, changed)
        version = changed["plan"]["versions"][-1]
        self.assertEqual(version["items"][0]["priority"], "优先")
        self.assertEqual(request("POST", plan_path + "/explain", chosen)[0], 409)
        # 收藏属于档案，移除收藏后不应触碰方案版本。
        from urllib.parse import urlencode
        key = favorites[0]
        query = urlencode({"scope": key["key"], "plan_id": key["plan_id"]})
        self.assertEqual(request("DELETE", path + "/favorites?" + query)[0], 200)
        self.assertEqual(len(request("GET", path + "/favorites")[1]["items"]), 4)
        self.assertEqual(request("GET", plan_path)[1]["current_version"], 2)
        self.assertEqual(version["version"], 2)
        self.assertEqual(request("POST", plan_path + "/changes", command)[0], 409)
        self.assertEqual(request("POST", plan_path + "/restore",
                                 {"expected_version": 1, "target_version": 1, "confirm": True})[0], 409)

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

        # 在回执和导出完成后验证长表预览、锁定与撤销，不干扰任务授权版本。
        plan_path = f"/api/hebei/plans/{plan['id']}"
        original = plan["versions"][-1]["items"]
        move = {"op": "move", "plan_id": original[79]["plan_id"], "position": 5}
        command = {"expected_version": plan["current_version"], "actions": [move]}
        self.assertEqual(request("POST", plan_path + "/changes", dict(command, preview_only=True))[0], 200)
        self.assertEqual(request("GET", plan_path)[1]["current_version"], plan["current_version"])
        status, result = request("POST", plan_path + "/changes", dict(command, confirm=True))
        self.assertEqual(status, 200, result)
        changed = result["plan"]
        self.assertEqual(changed["current_version"], plan["current_version"] + 1)
        moved = changed["versions"][-1]["items"]
        self.assertEqual(moved[4], original[79])
        self.assertEqual([r["plan_id"] for r in moved], [r["plan_id"] for r in
                         original[:4] + [original[79]] + original[4:79] + original[80:]])
        status, result = request("POST", plan_path + "/changes", {
            "expected_version": changed["current_version"],
            "actions": [{"op": "lock", "plan_id": moved[4]["plan_id"]}],
        })
        self.assertEqual(status, 200, result)
        locked = result["plan"]["current_version"]
        actions = [{"op": "remove", "plan_id": moved[i]["plan_id"]} for i in (5, 8)]
        cmd = {"expected_version": locked, "actions": actions, "confirm": True}
        invalid = [actions[0], {"op": "remove", "plan_id": moved[0]["plan_id"]}]
        self.assertEqual(request("POST", plan_path + "/changes", dict(cmd, actions=invalid))[0], 422)
        status, result = request("POST", plan_path + "/changes", cmd)
        self.assertEqual(status, 200, result)
        self.assertEqual(len(result["plan"]["versions"][-1]["items"]), 94)
        for current, target, count in ((locked+1, locked, 96), (locked+2, locked+1, 94)):
            status, result = request("POST", plan_path + "/restore", {
                "expected_version": current, "target_version": target, "confirm": True})
            self.assertEqual(status, 200, result)
            version = result["plan"]["versions"][-1]
            self.assertEqual(version["version"], current+1)
            self.assertEqual(len(version["items"]), count)
            self.assertEqual(version["items"][4]["plan_id"], original[79]["plan_id"])
            self.assertTrue(version["items"][4]["locked"])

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
        preview = chat["change_preview"]
        self.assertEqual(preview["expected_version"],1)
        status, change = request("POST", f"/api/hebei/plans/{plan['id']}/changes", {
            "expected_version": preview["expected_version"],"actions":preview["actions"],"confirm":True})
        self.assertEqual(status,200,change)
        self.assertEqual(change["plan"]["current_version"],2)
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
