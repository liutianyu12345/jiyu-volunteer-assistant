"""桌面交互回归，构建前端后直接运行。仅使用本地回放和临时数据库。"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from playwright.sync_api import expect, sync_playwright
root = Path(__file__).resolve().parents[2]
out = root / 'tmp' / 'ux-tests'
out.mkdir(exist_ok=True, parents=True)
with socket.socket() as s:
    s.bind(('127.0.0.1',0))
    port=s.getsockname()[1]
url=f'http://127.0.0.1:{port}'
with tempfile.TemporaryDirectory() as tmp, open(out/"server.log","w",encoding="utf8") as log:
    env=dict(os.environ,APP_PORT=str(port),ADMISSIONS_DB_PATH=str(Path(tmp)/"sample.db"),PYTHONPATH=str(root),PYTHON_DOTENV_DISABLED="1",BROWSER_HEADLESS="true")
    proc=subprocess.Popen([sys.executable,'-m','backend.main'],env=env,cwd=tmp,stdout=log,stderr=log)
    try:
        for n in range(160):
            if proc.poll() is not None:raise Exception("server")
            try:
                urllib.request.urlopen(url+"/api/desktop/health",timeout=2).close()
                break
            except OSError: time.sleep(.33)
        with sync_playwright() as pw:
            bundled = root / "build-res" / "ms-playwright"
            chrome = next(bundled.glob("chromium-*/chrome-win64/chrome.exe"), None)
            browser = pw.chromium.launch(headless=True, executable_path=str(chrome) if chrome else None)
            p=browser.new_page(viewport=dict(width=1280,height=800))
            errors=[]
            p.on('pageerror',lambda e:errors.append(str(e)))
            p.on('response',lambda r:print("HTTP",r.status,r.url[:93]) if r.status>=400 else None)
            p.set_default_timeout(10000)
            def btn(s):return p.get_by_role("button",name=s,exact=True).first
            def go(s):btn(s).click()
            def snap(s):
                p.wait_for_timeout(330)
                p.screenshot(path=str(out/(s+".png")))
            p.goto(url+'/desktop',wait_until="domcontentloaded")
            try:
                btn("考生档案").wait_for(timeout=15000)
                snap("home")
                go("考生档案")
                p.locator("label:has-text('首选科目') select").select_option("物理")
                for n in ('化学','生物'):p.locator(f".electives label:has-text('{n}') input").check()
                score=p.locator(".fact-row label:has-text('总分') input")
                score.fill("570")
                p.locator(".fact-row label:has-text('位次') input").fill("30000")
                snap("profile")
                go("对话")
                go("保留草稿")
                go("考生档案")
                p.reload()
                btn("考生档案").wait_for(timeout=15000)
                go("考生档案")
                go("恢复草稿")
                assert score.input_value()=='570'
                pro=url+"/api/hebei/profiles"
                current=p.request.get(pro).json()["profiles"][0]
                path=pro+"/"+current["id"]
                assert not current["score"] and current["version"]==0
                assert p.request.put(path,data={"version":0,"patch":{"score":{"value":580,"source":"OCR","confirmed":False}}}).ok
                go("保存档案")
                btn("保留我的修改").first.wait_for()
                assert score.input_value()=="570"
                assert p.request.get(path).json()["score"]["value"]==580
                btn("保留我的修改").first.click()
                p.route("**/profiles/"+current["id"],lambda route:route.fulfill(status=503,json={"detail":"测试写入失败"}),times=1)
                go("保存档案")
                p.get_by_text("测试写入失败").first.wait_for()
                assert score.input_value()=="570"
                btn("保存档案").focus()
                p.keyboard.press("Enter")
                p.get_by_text("档案已保存",exact=False).first.wait_for()
                go("对话")
                box = p.get_by_role("textbox",name="给河北志愿助手发消息")
                box.fill("查询专科批候选")
                with p.expect_response("**/api/hebei/chat", timeout=22000) as answer:
                    box.press("Enter")
                assert answer.value.json()["scope"]["batch"]=="专科批"
                box.fill("暂存消息仅本档案可见")
                go("候选查询")
                batch = p.locator(".candidates-view select[aria-label='批次']")
                expect(batch).to_have_value("专科批")
                p.get_by_label("关键词").fill("计算机")
                go("方案长表")
                go("候选查询")
                expect(p.get_by_label("关键词")).to_have_value("计算机")
                batch.select_option("本科批")
                p.locator(".candidate").first.wait_for(timeout=18000)
                snap('query')
                p.locator(".candidate button:has-text('收藏')").first.click()
                p.get_by_text("已收藏",exact=True).first.wait_for()
                p.locator(".candidate button:has-text('收藏')").nth(1).click()
                p.locator(".candidate button:has-text('已收藏')").nth(1).wait_for()
                go('我的收藏')
                p.locator('.ux-save input[type=checkbox]').first.check()
                p.locator('.ux-save input[type=checkbox]').nth(1).check()
                p.get_by_role('button',name='对比（2/4）').first.click()
                p.locator('.ux-compare').wait_for()
                snap('compare')
                assert p.request.get(path+"/draft").json()["draft"] is None
                p.reload()
                btn("我的收藏").wait_for(timeout=15000)
                go("我的收藏")
                expect(p.locator(".ux-save")).to_have_count(2, timeout=15000)
                p.locator(".ux-save input[type=checkbox]").first.check()
                p.locator(".ux-save input[type=checkbox]").nth(1).check()
                p.once("dialog",lambda d:d.accept())
                go("从所选新建")
                p.locator(".long-table tbody tr").first.wait_for(timeout=14000)
                assert p.locator(".long-table tbody tr").count()==2
                go("我的收藏")
                go("方案长表")
                go("生成方案")
                go('预览方案')
                p.locator(".generate-report").wait_for(timeout=20000)
                print(p.locator('.generate-report').inner_text()[:270])
                p.locator('dialog[open] input[type=checkbox]').first.check()
                go('预览讨论稿')
                btn('保存讨论稿').wait_for(timeout=20000)
                print(p.locator('.generate-report').inner_text()[:185])
                go('保存讨论稿')
                p.locator('.long-table tbody tr').first.wait_for(timeout=20000)
                expect(p.locator(".long-table tbody tr")).to_have_count(75,timeout=20000)
                p.locator('.long-table .ux-title').first.click()
                snap('plan')
                go('询问志愿顾问')
                p.locator('.ux-stack h2').first.wait_for()
                snap('advisor')
                go("预览删除")
                p.get_by_text("志愿变更预览").first.wait_for()
                go("取消")
                go('回到志愿表')
                p.locator(".long-table tbody tr").first.wait_for()
                p.locator('.long-table .ux-title').first.wait_for()
                go('上移第2条')
                p.get_by_text('版本 2',exact=False).first.wait_for()
                go('撤销')
                p.locator('dialog[open]').wait_for()
                go('确认恢复')
                p.locator(".ux-current").filter(has_text="版本 3").wait_for()
                go("重做")
                go('确认恢复')
                p.locator(".ux-current").filter(has_text="版本 4").wait_for()
                print("versions",p.locator(".plan-view").inner_text()[:120])
                go('审核')
                p.locator('.review-stats').wait_for(timeout=14000)
                snap('report')
                print('groups',p.locator('.ux-review-group summary').all_text_contents()[:8])
                p.locator('.ux-review-group > summary').first.click()
                p.locator('.ux-review-group[open] button:has-text("涉及的志愿")').first.click()
                p.get_by_text("该问题涉及 75 条志愿").first.wait_for()
                go("返回审核清单")
                p.locator('.row-jump:visible').filter(has_text="第 20 行").first.click()
                expect(p.locator("#plan-row-19")).to_be_focused()
                snap('row20')
                go('返回审核清单')
                expect(p.locator(".ux-review-group").first).to_have_attribute("open","")
                go('方案长表')
                go('导出与讨论')
                go('预览匿名文件')
                p.locator('dialog[open] section').wait_for()
                assert p.locator('dialog[open]').inner_text().find("匿名讨论稿")!=-1
                snap('share')
                p.keyboard.press("Escape")
                p.locator("dialog[open]").wait_for(state="detached")
                assert p.evaluate('document.activeElement.innerText')=="导出与讨论"
                go("系统设置")
                p.get_by_label("大字号模式").check()
                go("方案长表")
                for w,h in [(1280,800),(900,700),(440,590)]:
                    for scale in [1,1.25,1.5]:
                        p.set_viewport_size({'width':int(w/scale),'height':int(h/scale)})
                        p.wait_for_timeout(220)
                        print("layout",w,scale,p.evaluate("""()=>[document.body.clientWidth,document.body.scrollWidth,...Array.from(document.querySelectorAll(".panel-scroll")).map(x=>[x.clientWidth,x.scrollWidth])]"""))
                        snap('plan'+str(w)+'-'+str(scale))
                        assert p.evaluate("""() => [document.body,...document.querySelectorAll(".panel-scroll")].every(e=>e.scrollWidth<=e.clientWidth+1)""")
                p.set_viewport_size({"width":1280,"height":800})
                p.locator("button[aria-label^='当前档案：']").click()
                p.get_by_label("新档案昵称").fill("第二个样本")
                go("新建档案")
                score.wait_for()
                assert score.input_value()==""
                go("对话")
                assert box.input_value()==""
                go("我的收藏")
                p.locator(".shell-empty").first.wait_for()
                assert not p.locator(".ux-save").count()
                go("考生档案")
                p.locator("label:has-text('首选科目') select").select_option("物理")
                for n in ("化学","生物"):
                    p.locator(f".electives label:has-text('{n}') input").check()
                score.fill("570")
                p.locator(".fact-row label:has-text('位次') input").fill("30000")
                p.locator('summary:has-text("偏好与风险比例")').click()
                for field, value in zip(p.locator(".risk-field input").all(),["10","35","35","20"]):
                    field.fill(value)
                btn("保存档案").press("Enter")
                p.get_by_text("档案已保存",exact=False).first.wait_for()
                go("方案长表")
                go("生成方案")
                expect(p.locator(".risk-inputs input").first).to_have_value("10")
                assert p.locator(".risk-inputs input").evaluate_all('nodes=>nodes.map(n=>n.value)')==["10","35","35","20"]
                p.keyboard.press("Escape")
                expect(btn("生成方案")).to_be_focused()
                print("个人偏好、草稿和未发送消息隔离通过")
                print("交互回归完成，脚本异常",errors)
                assert not errors

            finally:
                snap('last')

                browser.close()
    finally:
        proc.terminate()
        proc.wait(timeout=15)
