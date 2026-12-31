# -*- coding: utf-8 -*-
"""录制带字幕的无声项目演示视频（Playwright Chromium 录屏 + ffmpeg 转 MP4）。

用法：.venv\\Scripts\\python.exe scripts\\record_demo.py
产物：docs/demo/冀遇志愿助手-演示.mp4（1280×800，无音轨，内置中文字幕条）
"""
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.stdout.reconfigure(encoding="utf-8", errors="replace")
sys.stderr.reconfigure(encoding="utf-8", errors="replace")

ROOT = pathlib.Path(__file__).resolve().parents[1]
VENV_PY = ROOT / ".venv" / "Scripts" / "python.exe"
OUT_DIR = ROOT / "docs" / "demo"
OUT_DIR.mkdir(parents=True, exist_ok=True)
WORK = pathlib.Path(tempfile.mkdtemp(prefix="jiyu-demo-"))

with socket.socket() as probe:
    probe.bind(("127.0.0.1", 0))
    PORT = probe.getsockname()[1]
ORIGIN = f"http://127.0.0.1:{PORT}"
ENV = {
    **os.environ,
    "APP_PORT": str(PORT),
    "ADMISSIONS_DB_PATH": str(WORK / "demo.sqlite"),
    "BROWSER_HEADLESS": "true",
}

proc = subprocess.Popen([str(VENV_PY), "-m", "backend.main"], cwd=ROOT, env=ENV,
                        stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def wait_health(timeout=45):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(ORIGIN + "/api/desktop/health", timeout=2) as r:
                if r.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.4)
    raise RuntimeError("后端未就绪")


wait_health()
print("backend ready on", ORIGIN)

from playwright.sync_api import sync_playwright  # noqa: E402

SUBTITLE_JS = """
() => {
  if (document.getElementById('demo-sub')) return;
  const bar = document.createElement('div');
  bar.id = 'demo-sub';
  bar.style.cssText = [
    'position:fixed','left:50%','bottom:26px','transform:translateX(-50%)',
    'max-width:86%','padding:10px 20px','border-radius:14px',
    'background:rgba(20,45,75,.88)','color:#fff','font:600 19px/1.5 "Microsoft YaHei UI",sans-serif',
    'letter-spacing:.02em','text-align:center','z-index:2147483000',
    'box-shadow:0 10px 30px rgba(20,45,75,.28)','pointer-events:none',
    'opacity:0','transition:opacity .35s ease','white-space:pre-wrap'
  ].join(';');
  document.body.appendChild(bar);
  const chip = document.createElement('div');
  chip.id = 'demo-chip';
  chip.style.cssText = [
    'position:fixed','right:18px','bottom:26px','padding:6px 12px','border-radius:10px',
    'background:rgba(245,181,58,.92)','color:#142D4B','font:700 13px/1.4 "Microsoft YaHei UI",sans-serif',
    'z-index:2147483000','pointer-events:none','opacity:0','transition:opacity .35s ease'
  ].join(';');
  document.body.appendChild(chip);
}
"""


def set_caption(page, text, chip="冀遇志愿助手 · 演示"):
    page.evaluate("""([text, chip]) => {
      const bar = document.getElementById('demo-sub');
      const c = document.getElementById('demo-chip');
      if (!bar) return;
      if (text) { bar.textContent = text; bar.style.opacity = '1'; }
      else bar.style.opacity = '0';
      if (c) { c.textContent = chip || ''; c.style.opacity = chip ? '1' : '0'; }
    }""", [text, chip])


def step(page, name, fn, hold=800):
    try:
        fn()
    except Exception:
        print(f"STEP FAILED: {name}")
        try:
            path = WORK / (name.replace(' ', '_') + ".png")
            page.screenshot(path=str(path))
            print("screenshot:", path)
            print("tail:", page.evaluate("document.body.innerText.slice(-900)"))
        finally:
            raise
    page.wait_for_timeout(hold)


try:
    with sync_playwright() as pw:
        chrome = next((ROOT / "build-res/ms-playwright").glob("chromium-*/chrome-win64/chrome.exe"), None)
        browser = pw.chromium.launch(headless=True, executable_path=str(chrome) if chrome else None)
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            record_video_dir=str(WORK / "video"),
            record_video_size={"width": 1280, "height": 800},
        )
        page = context.new_page()
        video = page.video
        page.goto(ORIGIN + "/desktop", wait_until="domcontentloaded")
        page.get_by_role("button",name="对话",exact=True).click()
        page.get_by_role("textbox", name="给河北志愿助手发消息").wait_for(timeout=30000)
        page.evaluate(SUBTITLE_JS)
        set_caption(page, "冀遇志愿助手 · 河北高考志愿本地桌面助手")
        page.wait_for_timeout(2400)

        step(page, "建档补齐事实", lambda: (
            set_caption(page, "① 建档补齐事实：选科、总分与位次（本地保存，本人确认）"),
            page.get_by_role("button", name="考生档案", exact=True).click(),
            page.wait_for_timeout(900),
            page.locator("label:has-text('首选科目') select").select_option("物理"),
            page.locator(".electives label:has-text('化学') input").check(),
            page.locator(".electives label:has-text('生物') input").check(),
            page.locator(".fact-row label:has-text('总分') input").fill("570"),
            page.locator(".fact-row label:has-text('位次') input").fill("30000"),
            page.wait_for_timeout(600),
            page.get_by_role("button", name="保存档案", exact=True).click(),
            page.get_by_text("档案已保存", exact=False).first.wait_for(timeout=15000),
        ), hold=1400)

        def chat_step():
            set_caption(page, "② 对话生成 6 条讨论稿，待核验信息需逐项补齐")
            page.get_by_role("button", name="对话", exact=True).click()
            page.wait_for_timeout(800)
            composer = page.get_by_role("textbox", name="给河北志愿助手发消息")
            composer.fill("生成本科批方案 6 条，含待核验条目")
            page.wait_for_timeout(500)
            composer.press("Enter")
            page.locator(".pd-message-row.assistant").last.wait_for(timeout=60000)
            page.get_by_text("已生成", exact=False).first.wait_for(timeout=30000)
        step(page, "对话生成", chat_step, hold=2200)

        def plan_step():
            set_caption(page, "③ 方案长表：正式序号 + 院校/专业代号，冲稳保垫分档")
            page.get_by_role("button", name="方案长表", exact=True).click()
            page.locator(".long-table .ux-title").first.click()
            page.wait_for_timeout(2000)
            page.wait_for_timeout(1200)
            page.locator(".long-table .ux-title").first.click()
            page.wait_for_timeout(1650)
            page.mouse.wheel(0, 320)
            page.wait_for_timeout(1200)
            page.mouse.wheel(0, -320)
            page.wait_for_timeout(800)
        step(page, "方案长表", plan_step, hold=1200)

        def review_step():
            set_caption(page, "④ 独立审核：阻断 / 待核验 / 风险 / 通过，绑定版本与快照")
            page.get_by_role("button", name="审核", exact=True).click()
            page.get_by_text("阻断", exact=False).first.wait_for(timeout=20000)
            page.locator(".ux-review-group > summary").first.click()
            page.wait_for_timeout(1700)
            page.locator(".row-jump:visible").first.click()
            page.wait_for_timeout(1800)
            page.get_by_role("button", name="返回审核清单", exact=True).click()
        step(page, "独立审核", review_step, hold=2400)

        def favorites_step():
            set_caption(page, "⑤ 先收藏院校专业，再对比选科、学费和历史位次")
            page.get_by_role("button", name="候选查询",exact=True).click()
            rows=page.locator(".candidate")
            rows.first.wait_for(timeout=30000)
            for i in range(2):
                rows.nth(i).get_by_role("button",name="收藏",exact=True).click()
                rows.nth(i).get_by_role("button", name="已收藏",exact=True).wait_for()
            page.get_by_role("button", name="我的收藏",exact=True).click()
            for i in range(2):
                page.locator(".ux-save input[type=checkbox]").nth(i).check()
            page.get_by_role("button",name="对比（2/4）",exact=True).first.click()
            page.locator(".ux-compare").wait_for()
            page.wait_for_timeout(2200)
        step(page,"专业对比",favorites_step,hold=800)

        def memory_step():
            set_caption(page, "⑥ 长期记忆：事实/偏好/笔记可编辑，保护槽不被自动覆盖")
            page.get_by_role("button", name="记忆", exact=True).click()
            page.wait_for_timeout(900)
            page.get_by_role("button", name="新建记忆").click()
            dlg = page.get_by_role("dialog")
            dlg.get_by_label("维度").select_option("note")
            dlg.locator("textarea.mem-note-input").fill("喜欢数学与编程，倾向计算机类")
            page.wait_for_timeout(600)
            dlg.get_by_role("button", name="保存", exact=True).click()
            page.get_by_text("倾向计算机类").first.wait_for(timeout=15000)
            page.wait_for_timeout(800)
            for _ in range(5):
                box = page.locator(".mem-page").get_by_label("保护记忆").first
                if box.is_checked():
                    break
                box.click()
                page.wait_for_timeout(800)
        step(page, "长期记忆", memory_step, hold=1600)

        def picker_step():
            set_caption(page, "⑦ 多服务商模型：本地规则兜底，按会话切换")
            page.get_by_role("button", name="对话", exact=True).click()
            page.wait_for_timeout(700)
            page.locator(".mp-trigger").click()
            page.get_by_role("group", name="选择模型").wait_for()
            page.wait_for_timeout(1600)
            page.keyboard.press("Escape")
            page.wait_for_timeout(500)
        step(page, "模型选择器", picker_step, hold=800)

        def workbench_step():
            set_caption(page, "⑧ 内置模拟演练：授权、回读、本人确认和回执，仅供练习")
            page.on("response", lambda r: print("[net]", r.request.method, r.url.split("/api")[-1], r.status)
                    if "/api/hebei/" in r.url and ("/review" in r.url or "/tasks" in r.url) else None)
            page.get_by_role("button", name="填报工作台").first.click()
            desk = page.get_by_role("dialog")
            desk.wait_for()
            page.wait_for_timeout(900)
            print("WB open:", desk.inner_text()[:700])
            select = desk.get_by_label("选择方案")
            print("options:", select.locator("option").count())
            select.select_option(index=1)
            page.wait_for_timeout(1400)
            print("WB after select:", desk.inner_text()[:900])
            page.get_by_role("button", name="审核所选方案", exact=True).click()
            page.wait_for_timeout(3500)
            print("create card:", desk.inner_text()[:1200])
            desk.get_by_role("button", name="创建任务").wait_for(timeout=30000)
            page.wait_for_timeout(600)
            # 临时演示库只授权内置模拟站的待核验讨论稿。
            page.once("dialog", lambda d: d.accept() if "内置演练" in d.message else d.dismiss())
            page.get_by_role("button", name="创建任务", exact=True).click()
            desk.get_by_role("button", name="授权开始").wait_for(timeout=20000)
            page.wait_for_timeout(600)
            page.get_by_role("button", name="授权开始", exact=True).click()
            desk.locator(".confirmation").wait_for(timeout=80000)
            page.wait_for_timeout(1200)
            desk.locator(".confirmation input[type=checkbox]").check()
            page.wait_for_timeout(700)
            page.get_by_role("button", name="确认并提交", exact=True).click()
            desk.get_by_role("heading", name="模拟站已收件").wait_for(timeout=60000)
            page.wait_for_timeout(2200)
            page.get_by_role("button", name="关闭浏览器工作台").click()
            page.wait_for_timeout(800)
        step(page, "模拟填报闭环", workbench_step, hold=1200)

        def snapshot_step():
            set_caption(page, "⑨ 数据快照：官方来源可回查，覆盖与缺项如实列明")
            page.get_by_role("button", name="数据快照", exact=True).click()
            page.wait_for_timeout(1500)
        step(page, "数据快照", snapshot_step, hold=2600)

        set_caption(page, "冀遇志愿助手 · 本地优先，数据保存在你自己的电脑上", chip="")
        page.wait_for_timeout(2200)

        context.close()
        browser.close()
        video_path = video.path()
        print("raw video:", video_path)
        target_webm = WORK / "demo.webm"
        shutil.move(str(video_path), str(target_webm))

    out_mp4 = OUT_DIR / "冀遇志愿助手-演示.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-i", str(target_webm),
        "-c:v", "libx264", "-preset", "medium", "-crf", "22",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
        str(out_mp4),
    ], check=True, capture_output=True)
    size = out_mp4.stat().st_size
    print(f"video saved: {out_mp4} ({size/1e6:.1f} MB)")
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
