import base64
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import Error as PlaywrightError, Page

from backend.agent.state import MAX_CHOICES, Choice, WorkflowError
from backend.mcp_server.browser_mcp_server import (
    CLICK_TIMEOUT_MS, NAV_TIMEOUT_MS, VIEWPORT_HEIGHT, VIEWPORT_WIDTH, get_browser,
)


class AdmissionBrowser:
    def __init__(self, origin: str):
        self.origin = origin

    @asynccontextmanager
    async def _open_form(self, draft_id: str) -> AsyncIterator[Page]:
        url = f"{self.origin}/mock/{draft_id}"
        browser = await get_browser()
        context = await browser.new_context(
            viewport={"width": VIEWPORT_WIDTH, "height": VIEWPORT_HEIGHT}
        )
        try:
            page = await context.new_page()
            page.set_default_timeout(CLICK_TIMEOUT_MS)
            response = await page.goto(url, wait_until="domcontentloaded", timeout=NAV_TIMEOUT_MS)
            if not response or not response.ok or page.url != url:
                raise WorkflowError("模拟站点未打开预期的志愿表单。")
            await page.locator("#choices[data-ready='true']").wait_for()
            yield page
        finally:
            await context.close()

    @staticmethod
    async def _fill(page: Page, choices: list[Choice]) -> list[Choice | None]:
        for index, choice in enumerate(choices):
            await page.locator(f"#college-{index}").select_option(choice.college_id)
            await page.locator(f"#major-{index}").select_option(choice.major_id)

        actual = []
        for index in range(MAX_CHOICES):
            college = await page.locator(f"#college-{index}").input_value()
            major = await page.locator(f"#major-{index}").input_value()
            # Use a sentinel for an incomplete row so it can't compare equal to
            # an expected blank row.
            actual.append(Choice(college_id=college or "?", major_id=major or "?") if college or major else None)
        return actual

    async def preview(self, draft_id: str, choices: list[Choice]) -> tuple[list[Choice | None], str | None]:
        try:
            async with self._open_form(draft_id) as page:
                actual = await self._fill(page, choices)
                try:
                    screenshot = await page.locator("main").screenshot(type="png")
                except PlaywrightError:
                    return actual, None
                return actual, base64.b64encode(screenshot).decode("ascii")
        except PlaywrightError as error:
            raise WorkflowError("浏览器无法完成预填，请检查 Chromium 安装和模拟站状态。", 502) from error

    async def submit(self, draft_id: str, choices: list[Choice], token: str) -> str:
        try:
            async with self._open_form(draft_id) as page:
                actual = await self._fill(page, choices)
                if actual != choices + [None] * (MAX_CHOICES - len(choices)):
                    raise WorkflowError("提交前再次回读时发现网页志愿已变化，请重新预填。")
                await page.locator("#approval").evaluate("(field, token) => field.value = token", token)
                await page.locator("#submit-choices").click()
                result = page.locator("#form-result[data-status]")
                await result.wait_for()
                if await result.get_attribute("data-status") != "success":
                    raise WorkflowError(await result.inner_text())
                return await page.locator("#receipt-number").inner_text()
        except PlaywrightError as error:
            raise WorkflowError("未读到网页回执，正在核对模拟站记录。", 502) from error
