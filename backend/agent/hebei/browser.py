"""河北浏览器任务执行器：可见浏览器逐行填写内置模拟站（96 行长表）。

状态机：待授权 → 定位并核实 → 填写 → 回读 → 待本人提交 →（confirm-submit）→
结果待核实 / 已核实；异常 → 已暂停（pause_reason）；stop → 已停止。
正式模式（河北正式）首期仅保留「等待本人登录」语义与受控接入拒绝，不实现自动执行。

安全约定：
- 授权令牌明文只保存在服务内存（_tokens），落库仅存 sha256（approval_hash）；
- 事件与日志一律不出现令牌、密码或验证码；
- 回执去重与落库在单个 IMMEDIATE 事务内完成，重复提交返回原回执。
"""
import asyncio
import hashlib
import secrets

from playwright.async_api import Error as PlaywrightError, Page

from backend.agent.hebei.data import HebeiCatalog
from backend.agent.hebei.models import (
    BrowserTask, Plan, ReviewReport, RowReadback, TaskReceipt, WorkflowError, now_iso,
)
from backend.agent.hebei.rules import MAX_CHOICES, RULES_VERSION
from backend.agent.hebei.store import HebeiStore
from backend.mcp_server.browser_mcp_server import (
    CLICK_TIMEOUT_MS, NAV_TIMEOUT_MS, VIEWPORT_HEIGHT, VIEWPORT_WIDTH, get_browser,
)

# 服务重启后需要标记「已暂停」的中间态
ACTIVE_STATES = ("等待本人登录", "定位并核实", "填写", "回读", "待本人提交", "结果待核实")
TERMINAL_STATES = ("已核实", "已停止")


class _PauseSignal(Exception):
    """行边界检测到暂停标志：pause() 已落库状态，执行协程安静退出。"""


class _StopSignal(Exception):
    """行边界检测到停止标志：stop() 已落库状态并关闭页面。"""


class TaskService:
    """供 api.py 接线的浏览器任务服务。

    公开方法：
    - create_task(plan, version_number, review_id, mode="内置模拟") -> BrowserTask
    - authorize(task_id, plan_version, review_id) -> BrowserTask（async）
    - pause / resume / stop(task_id) -> BrowserTask（async）
    - confirm_submit(task_id) -> BrowserTask（async，仅模拟/演练）
    - accept_submission(task_id, authorization, rows) -> dict（模拟站 submit 端点）
    - mock_config(task_id) -> dict（模拟站 config 端点）
    - get_receipt(task_id) -> dict | None（模拟站 receipt 端点）
    - recover() -> list[BrowserTask]（lifespan 启动时调用）
    """

    def __init__(self, store: HebeiStore, catalog: HebeiCatalog, origin: str):
        self.store = store
        self.catalog = catalog
        self.origin = origin.rstrip("/")
        self._pages: dict[str, Page] = {}
        self._contexts: dict[str, object] = {}
        self._tokens: dict[str, str] = {}            # 一次性令牌明文，仅内存
        self._pause_flags: dict[str, asyncio.Event] = {}
        self._stop_flags: dict[str, asyncio.Event] = {}
        self._runners: dict[str, asyncio.Task] = {}

    # ---------- 校验与状态工具 ----------

    def _validate_binding(self, plan: Plan, version_number: int | None,
                          review_id: str) -> ReviewReport:
        """审核绑定校验：方案版本 / 档案版本 / 快照 / 规则版本任一变化即失效。"""
        version = plan.version(version_number)
        report = self.store.get_review(review_id)
        if not version.items or version.version != plan.current_version:
            raise WorkflowError("请补充志愿并审核当前版本。", 409)
        if report.plan_id != plan.id or report.plan_version != version.version:
            raise WorkflowError("审核记录与所选方案版本不匹配，请重新审核。")
        profile = self.store.get_profile(plan.profile_id)
        if report.profile_version != profile.version:
            raise WorkflowError("考生档案已更新，旧审核失效，请重新审核。")
        if report.snapshot_id != self.catalog.digest:
            raise WorkflowError("招生快照已更新，旧审核失效，请重新审核。")
        if report.rules_version != RULES_VERSION:
            raise WorkflowError("规则版本已更新，旧审核失效，请重新审核。")
        if report.blocked:
            raise WorkflowError("审核存在阻断项，请先处理后再创建浏览器任务。")
        return report

    def _transition(self, task: BrowserTask, state: str, reason: str = "",
                    event: str | None = None, **extra) -> BrowserTask:
        task.state = state
        task.pause_reason = reason if state == "已暂停" else ""
        task.updated_at = now_iso()
        self.store.save_task(task)
        if event:
            self.store.task_event(task.id, event, state=state, **extra)
        return task

    def _check_control(self, task_id: str) -> None:
        stop = self._stop_flags.get(task_id)
        if stop is not None and stop.is_set():
            raise _StopSignal()
        pause = self._pause_flags.get(task_id)
        if pause is not None and pause.is_set():
            raise _PauseSignal()

    async def _pause(self, task_id: str, reason: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.state in TERMINAL_STATES or task.state == "已暂停":
            return task
        self._pause_flags.setdefault(task_id, asyncio.Event()).set()
        return self._transition(task, "已暂停", reason=reason,
                                event=f"任务已暂停：{reason}")

    # ---------- 创建与授权 ----------

    def create_task(self, plan: Plan, version_number: int | None, review_id: str,
                    mode: str = "内置模拟") -> BrowserTask:
        if mode not in ("内置模拟", "第三方演练", "河北正式"):
            raise WorkflowError("未知任务模式。", 422)
        if mode == "河北正式":
            if self.store.active_official_task(plan.profile_id):
                raise WorkflowError("该考生已有一个进行中的正式任务，请先完成或停止。")
            raise WorkflowError("正式站受控接入未启用，请使用可见浏览器人工对照填写指引。", 409)
        version = plan.version(version_number)
        self._validate_binding(plan, version_number, review_id)
        task_id = secrets.token_urlsafe(16)
        task = BrowserTask(
            id=task_id, profile_id=plan.profile_id, plan_id=plan.id,
            plan_version=version.version, review_id=review_id, mode=mode,
            target_url=f"{self.origin}/hebei-mock/{task_id}" if mode == "内置模拟" else "",
            total=len(version.items),
        )
        self.store.save_task(task)
        self.store.task_event(
            task.id,
            f"已创建{mode}任务：{plan.name} 版本 {version.version}，"
            f"共 {task.total} 条志愿，等待本人授权。",
            state=task.state,
        )
        return task

    async def authorize(self, task_id: str, plan_version: int,
                        review_id: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.state not in ("待授权", "已暂停"):
            raise WorkflowError(f"任务当前状态为「{task.state}」，不能授权。")
        if task.mode == "河北正式":
            raise WorkflowError("正式站受控接入未启用，请使用可见浏览器人工对照填写指引。", 409)
        if task.mode == "第三方演练":
            raise WorkflowError("第三方演练执行器首期未接入，请使用内置模拟。", 409)
        if plan_version != task.plan_version:
            raise WorkflowError("授权版本与任务绑定的方案版本不一致，请重新创建任务。")
        plan = self.store.get_plan(task.plan_id)
        self._validate_binding(plan, plan_version, review_id)
        token = secrets.token_urlsafe(24)
        self._tokens[task_id] = token
        task.approval_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
        task.authorized_version = plan_version
        task.review_id = review_id
        self._pause_flags[task_id] = asyncio.Event()
        self._stop_flags[task_id] = asyncio.Event()
        self._transition(task, "定位并核实",
                         event="本人已授权，开始定位并核实模拟站页面。")
        self._launch(task_id)
        return task

    def _launch(self, task_id: str) -> None:
        self._runners[task_id] = asyncio.create_task(self._run(task_id))

    # ---------- 暂停 / 恢复 / 停止 ----------

    async def pause(self, task_id: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.state in TERMINAL_STATES or task.state == "已暂停":
            raise WorkflowError(f"任务当前状态为「{task.state}」，无法暂停。")
        if task.state == "待授权":
            raise WorkflowError("任务尚未授权，无需暂停。")
        self._pause_flags.setdefault(task_id, asyncio.Event()).set()
        return self._transition(
            task, "已暂停", reason="本人暂停了任务。",
            event="本人暂停了任务，浏览器页面已保留，可随时恢复。",
        )

    async def resume(self, task_id: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.state != "已暂停":
            raise WorkflowError(f"任务当前状态为「{task.state}」，无法恢复。")
        plan = self.store.get_plan(task.plan_id)
        try:
            self._validate_binding(plan, task.plan_version, task.review_id)
        except WorkflowError as error:
            self._transition(task, "已暂停", reason=str(error),
                             event=f"恢复失败：{error}")
            raise
        if task.approval_hash and task_id not in self._tokens:
            raise WorkflowError("服务重启后授权令牌已失效，请重新授权。", 409)
        self._pause_flags[task_id] = asyncio.Event()
        self._stop_flags[task_id] = asyncio.Event()
        self._transition(task, "定位并核实",
                         event="任务已恢复，重新核实站点与页面当前值后继续补写未完成行。")
        self._launch(task_id)
        return task

    async def stop(self, task_id: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.state == "已停止":
            return task
        self._stop_flags.setdefault(task_id, asyncio.Event()).set()
        runner = self._runners.pop(task_id, None)
        if runner is not None and not runner.done():
            runner.cancel()
            try:
                await runner
            except asyncio.CancelledError:
                pass
            except Exception:
                pass
        await self._close_page(task_id)
        self._tokens.pop(task_id, None)
        return self._transition(task, "已停止",
                                event="本人停止了任务，浏览器页面已关闭。")

    # ---------- 页面管理 ----------

    async def _ensure_page(self, task: BrowserTask) -> Page:
        page = self._pages.get(task.id)
        if page is None or page.is_closed():
            browser = await get_browser()
            context = await browser.new_context(
                viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT}
            )
            page = await context.new_page()
            page.set_default_timeout(CLICK_TIMEOUT_MS)
            self._contexts[task.id] = context
            self._pages[task.id] = page
        if page.url != task.target_url:
            response = await page.goto(
                task.target_url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS
            )
            if not response or not response.ok:
                raise WorkflowError("模拟站页面未能打开，请确认后端服务正在运行。", 502)
        await page.locator("#rows[data-ready='true']").wait_for(timeout=NAV_TIMEOUT_MS)
        return page

    async def _close_page(self, task_id: str) -> None:
        context = self._contexts.pop(task_id, None)
        self._pages.pop(task_id, None)
        if context is not None:
            try:
                await context.close()
            except PlaywrightError:
                pass

    # ---------- 执行流程 ----------

    async def _run(self, task_id: str) -> None:
        try:
            await self._execute(task_id)
        except (_StopSignal, _PauseSignal):
            pass  # pause()/stop() 已落库状态与原因
        except asyncio.CancelledError:
            pass  # stop() 已处理
        except WorkflowError as error:
            await self._pause(task_id, str(error))
        except PlaywrightError as error:
            await self._pause(task_id, f"浏览器操作失败：{error}")
        except Exception as error:  # 兜底：任何异常都转人工，不留悬挂任务
            await self._pause(task_id, f"执行异常：{error}")
        finally:
            self._runners.pop(task_id, None)

    async def _execute(self, task_id: str) -> None:
        task = self.store.get_task(task_id)
        plan = self.store.get_plan(task.plan_id)
        version = plan.version(task.plan_version)
        targets = [(item.college_code, item.major_code) for item in version.items]
        expected = targets + [("", "")] * (MAX_CHOICES - len(targets))

        # 1. 定位并核实
        self._check_control(task_id)
        page = await self._ensure_page(task)
        header = (await page.locator("#site-header").inner_text()).strip()
        for token in (plan.batch, plan.round, str(plan.year), plan.first_subject):
            if token not in header:
                raise WorkflowError(
                    f"模拟站页面信息与方案不符（缺少「{token}」），请人工核对批次与科类。"
                )
        self.store.task_event(task_id, f"已定位模拟站并核实：{header}。",
                              state="定位并核实")

        # 2. 先读页面现有值，记录差异（大范围覆盖前留痕）
        current: list[tuple[str, str]] = []
        for index in range(MAX_CHOICES):
            college = await page.locator(f"#college-{index}").input_value()
            major = await page.locator(f"#major-{index}").input_value()
            current.append((college, major))
        readbacks: list[RowReadback] = []
        diff_rows: list[int] = []
        for index in range(MAX_CHOICES):
            exp_c, exp_m = expected[index]
            act_c, act_m = current[index]
            matches = (exp_c, exp_m) == (act_c, act_m)
            readbacks.append(RowReadback(
                order=index + 1,
                expected_college=exp_c or None, expected_major=exp_m or None,
                actual_college=act_c or None, actual_major=act_m or None,
                matches=matches,
            ))
            if not matches:
                diff_rows.append(index + 1)
        task.rows = readbacks
        brief = "、".join(str(row) for row in diff_rows[:10])
        if len(diff_rows) > 10:
            brief += f" 等 {len(diff_rows)} 行"
        self._transition(
            task, "填写",
            event=(f"已读取页面现有值：{len(diff_rows)} 行与目标不同"
                   + (f"（第 {brief} 行）" if diff_rows else "")
                   + "，开始逐行覆盖填写。"),
        )

        # 3. 逐行填写（每行之间检查暂停/停止）
        filled = 0
        total = len(targets)
        for index in range(MAX_CHOICES):
            self._check_control(task_id)
            exp_c, exp_m = expected[index]
            if current[index] == (exp_c, exp_m):
                if index < total:
                    filled += 1
                continue  # 已一致（含恢复场景），不重复覆盖
            college_input = page.locator(f"#college-{index}")
            await college_input.fill(exp_c)
            await college_input.dispatch_event("blur")
            major_input = page.locator(f"#major-{index}")
            await major_input.fill(exp_m)
            await major_input.dispatch_event("blur")
            feedback = (await page.locator(f"#row-{index} .row-feedback").inner_text()).strip()
            if feedback:
                raise WorkflowError(f"第 {index + 1} 行站点校验失败：{feedback}。")
            current[index] = (exp_c, exp_m)
            if index < total:
                filled += 1
                task.filled = filled
                task.current_row = index + 1
                task.updated_at = now_iso()
                self.store.save_task(task)
                self.store.task_event(
                    task_id,
                    f"正在填写第 {index + 1}/{total} 条志愿：院校 {exp_c} · 专业 {exp_m}。",
                    state="填写", row=index + 1, filled=filled, total=total,
                )
            else:
                self.store.task_event(
                    task_id, f"正在清理第 {index + 1} 行残留值。",
                    state="填写", row=index + 1, filled=filled, total=total,
                )
            await asyncio.sleep(0)

        # 4. 回读核对
        self._check_control(task_id)
        self._transition(task, "回读", event="填写完成，开始逐行回读核对。")
        readbacks = []
        problems: list[tuple[int, str]] = []
        for index in range(MAX_CHOICES):
            self._check_control(task_id)
            act_c = await page.locator(f"#college-{index}").input_value()
            act_m = await page.locator(f"#major-{index}").input_value()
            name = (await page.locator(f"#row-{index} .row-name").inner_text()).strip()
            feedback = (await page.locator(f"#row-{index} .row-feedback").inner_text()).strip()
            exp_c, exp_m = expected[index]
            matches = (act_c, act_m) == (exp_c, exp_m) and not feedback
            if index < total:
                matches = matches and bool(name)
            readbacks.append(RowReadback(
                order=index + 1,
                expected_college=exp_c or None, expected_major=exp_m or None,
                actual_college=act_c or None, actual_major=act_m or None,
                matches=matches, site_feedback=feedback,
            ))
            if not matches:
                detail = feedback or (
                    f"期望 {exp_c or '空'}/{exp_m or '空'}，"
                    f"实际 {act_c or '空'}/{act_m or '空'}"
                )
                problems.append((index + 1, detail))
        task.rows = readbacks
        task.filled = total
        task.current_row = None
        if problems:
            self.store.save_task(task)
            row_no, detail = problems[0]
            raise WorkflowError(
                f"第 {row_no} 行回读不一致：{detail}。请人工核对后恢复任务。"
            )

        # 5. 等待本人提交（模拟站语义：应用内确认）
        self._transition(
            task, "待本人提交",
            event=f"全部 {total} 条志愿回读一致，等待本人在应用内确认提交。",
        )

    # ---------- 代提交与回执 ----------

    async def confirm_submit(self, task_id: str) -> BrowserTask:
        task = self.store.get_task(task_id)
        if task.mode not in ("内置模拟", "第三方演练"):
            raise WorkflowError("正式任务不支持应用内代提交。", 409)
        if task.state not in ("待本人提交", "结果待核实"):
            raise WorkflowError(f"任务当前状态为「{task.state}」，请先完成填写与回读。")
        self._validate_binding(self.store.get_plan(task.plan_id), task.plan_version, task.review_id)
        token = self._tokens.get(task_id)
        if not token:
            raise WorkflowError("授权令牌已失效，请重新授权后再提交。", 409)
        try:
            page = await self._ensure_page(task)
            await page.locator("#approval").evaluate(
                "(field, value) => field.value = value", token
            )
            await page.locator("#submit-choices").click()
            result = page.locator("#form-result[data-status]")
            await result.wait_for(timeout=NAV_TIMEOUT_MS)
            status = await result.get_attribute("data-status")
            text = (await result.inner_text()).strip()
            number = ""
            if status == "success":
                number = (await page.locator("#receipt-number").inner_text()).strip()
        except PlaywrightError as error:
            raise WorkflowError("浏览器未能完成代提交，请检查页面状态后重试。", 502) from error
        task = self.store.get_task(task_id)  # accept_submission 可能已落库回执
        if status != "success":
            return self._transition(
                task, "结果待核实",
                event=f"模拟站提交未成功：{text}。请人工核对后重试。",
            )
        receipt = task.receipt
        if (receipt is not None and receipt.number == number
                and receipt.plan_version == task.authorized_version):
            await self._close_page(task_id)
            return self._transition(
                task, "已核实",
                event=f"回执号 {number} 与模拟站落库记录核对一致，模拟提交完成。",
            )
        return self._transition(
            task, "结果待核实",
            event=(f"页面回执号 {number or '（空）'} 与落库回执不一致，"
                   "请人工在模拟站与任务记录中核对后确认。"),
        )

    def accept_submission(self, task_id: str, authorization: str | None,
                          rows: list[dict]) -> dict:
        """模拟站 submit 端点：校验令牌与方案一致性，原子落库回执并按版本去重。"""
        with self.store.connection(write=True) as connection:
            row = connection.execute(
                "SELECT payload FROM hebei_tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if row is None:
                raise WorkflowError("找不到这个浏览器任务。", 404)
            task = BrowserTask.model_validate_json(row[0])
            current_version = (task.authorized_version
                               if task.authorized_version is not None else task.plan_version)
            # 去重：同一已授权版本重复请求直接返回原回执
            if task.receipt is not None and task.receipt.plan_version == current_version:
                return task.receipt.model_dump()
            digest = hashlib.sha256((authorization or "").encode("utf-8")).hexdigest()
            if not task.approval_hash or digest != task.approval_hash:
                raise WorkflowError("授权令牌无效或已过期。", 403)
            if task.state not in ("待本人提交", "结果待核实"):
                raise WorkflowError(f"任务当前状态为「{task.state}」，不允许提交。")
            plan_row = connection.execute(
                "SELECT payload FROM hebei_plans WHERE id = ?", (task.plan_id,)
            ).fetchone()
            if plan_row is None:
                raise WorkflowError("找不到这份方案。", 404)
            plan = Plan.model_validate_json(plan_row[0])
            self._validate_binding(plan, current_version, task.review_id)
            version = plan.version(current_version)
            expected = [(item.college_code, item.major_code) for item in version.items]
            try:
                actual = [(str(entry["college_code"]), str(entry["major_code"]))
                          for entry in rows]
            except (KeyError, TypeError):
                raise WorkflowError("提交数据缺少院校或专业代号。", 422)
            if actual != expected:
                raise WorkflowError("提交的志愿与已授权方案版本不一致，请核对后重试。")
            receipt = TaskReceipt(
                number=f"HBM{plan.year}-{secrets.token_hex(4).upper()}",
                submitted_at=now_iso(),
                rows=[
                    RowReadback(
                        order=index + 1,
                        expected_college=college, expected_major=major,
                        actual_college=college, actual_major=major, matches=True,
                    )
                    for index, (college, major) in enumerate(actual)
                ],
                plan_version=current_version,
            )
            task.receipt = receipt
            task.updated_at = now_iso()
            connection.execute(
                "UPDATE hebei_tasks SET payload = ? WHERE id = ?",
                (task.model_dump_json(), task_id),
            )
        self.store.task_event(
            task_id, f"模拟站已收到 {len(actual)} 条志愿，回执号 {receipt.number}。",
            state=task.state,
        )
        return receipt.model_dump()

    # ---------- 模拟站数据端点 ----------

    def mock_config(self, task_id: str) -> dict:
        task = self.store.get_task(task_id)
        plan = self.store.get_plan(task.plan_id)
        bundle = self.catalog.require_bundle()
        colleges: dict[str, str] = {}
        majors: dict[str, dict[str, str]] = {}
        for record in bundle.plans:
            # 模拟站为合成演练环境：待核验计划的官方代号也可用于演练填写。
            if (record.batch != plan.batch or record.first_subject != plan.first_subject
                    or record.status == "withdrawn"):
                continue
            colleges.setdefault(record.college_code, record.college)
            majors.setdefault(record.college_code, {})
            majors[record.college_code].setdefault(record.major_code, record.major)
        if not colleges:
            # 快照无该单元计划时使用合成演练院校（明确标注，非官方数据）。
            for code, name in (("9001", "河北模拟大学（合成）"), ("9002", "燕赵模拟学院（合成）")):
                colleges[code] = name
                majors[code] = {f"{index:02d}": f"模拟专业{index:02d}" for index in range(1, 21)}
        return {
            "batch": plan.batch,
            "round": plan.round,
            "year": plan.year,
            "first_subject": plan.first_subject,
            "max_choices": MAX_CHOICES,
            "colleges": [{"code": code, "name": colleges[code]} for code in sorted(colleges)],
            "majors": {
                code: [{"code": major, "name": majors[code][major]}
                       for major in sorted(majors[code])]
                for code in sorted(majors)
            },
            "receipt": task.receipt.model_dump() if task.receipt else None,
        }

    def get_receipt(self, task_id: str) -> dict | None:
        task = self.store.get_task(task_id)
        return task.receipt.model_dump() if task.receipt else None

    # ---------- 崩溃恢复 ----------

    def recover(self) -> list[BrowserTask]:
        """服务重启后调用：内存页面丢失，中间态任务统一标记「已暂停」。"""
        self._pages.clear()
        self._contexts.clear()
        self._tokens.clear()
        self._pause_flags.clear()
        self._stop_flags.clear()
        self._runners.clear()
        recovered: list[BrowserTask] = []
        for task in self.store.list_tasks():
            if task.state in ACTIVE_STATES:
                task.state = "已暂停"
                task.pause_reason = "服务重启，请恢复任务"
                task.updated_at = now_iso()
                self.store.save_task(task)
                self.store.task_event(
                    task.id, "服务重启，任务已暂停，请恢复任务后继续。", state="已暂停"
                )
                recovered.append(task)
        return recovered
