# 高考志愿填报助手

考生可以通过多轮对话查询江苏普通本科批、上传成绩单、了解专业方向或整理模拟志愿。江苏查询读取经核对的官方资料，填报工作台在内置模拟站中演示预填、回读、确认和代提交。

## Windows 桌面版

需要 Python 3.11+、Node.js 22.13+ 和 pnpm 11。在项目根目录准备依赖：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
pnpm install
node desktop/node_modules/electron/install.js
pnpm run build:desktop
```

完成后双击 [desktop/launch.cmd](desktop/launch.cmd) 打开独立窗口。开发时可以用 `pnpm run desktop` 重新构建并启动。桌面版使用项目的 `.venv` 和 `.env` 配置，启动自己的本地 FastAPI，或复用同一项目已启动且兼容的后端。首次切换时如端口上还是旧代码，请先停止旧服务再启动。退出窗口会关闭随它启动的后端。

桌面对话界面基于 PilotDeck `8492d17`，结合本项目的志愿查询、成绩识别与模拟填报接口。 [源码归属](frontend/pilotdeck/SOURCE.md) · [PilotDeck 的 AGPL-3.0 许可证](frontend/pilotdeck/LICENSE)

## 本地浏览器入口

在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
.\.venv\Scripts\python.exe -m backend.main
```

打开 [高考志愿填报助手](http://127.0.0.1:8000/)。如果已有本项目的开发环境，可以直接安装更新后的依赖并启动。应用使用本地 OCR 和目录规则，无需大模型 API 密钥。可用 `.env.example` 中的配置调整端口、数据库和 Chromium 是否可见。

## 江苏官方数据

点击「查江苏本科批」。用对话依次提供「物理」「化学」「生物」「位次 3 万」，也可在对话卡片中直接设置条件。输入专业关键词后点「筛选专业」，展开卡片里的「查看官方来源」。

随项目提供的 2026 年快照收录南京信息工程大学、无锡学院和苏州大学，共 247 条普通类本科批招生计划。南京信息工程大学与无锡学院的 2025 年分专业录取位次直接来自高校表格。苏州大学使用 2026 年投档最低分和同科类逐分段表，显示该分数对应的同分位次区间。区间起点为累计人数减同分人数加一。历史位次允许缺失，仍可按选科和专业关键词查当年计划。

- [南京信息工程大学招生计划及历史参考](https://zs.nuist.edu.cn/info/1172/3100.htm)
- [无锡学院招生计划及历史参考](https://zs.cwxu.edu.cn/info/1002/1668.htm)
- [苏州大学招生计划](https://zsb.suda.edu.cn/search_plan.aspx?dr=1&nf=2026&province=%E6%B1%9F%E8%8B%8F&sf=qt01&yx=-1) · [江苏省教育考试院物理类投档线](https://www.jseea.cn/webfile/index/index_zkxx/2026-07-18/7484048378054053888.html) · [历史类投档线](https://www.jseea.cn/webfile/index/index_zkxx/2026-07-18/7484047541940523008.html) · [逐分段统计表](https://www.jseea.cn/webfile/index/index_zkxx/2026-06-24/7475494421979467776.html)

快照位于 `backend/data/jiangsu_2026.json`。启动时程序以内容摘要判断是否需要更新 SQLite 中的官方招生表。导入会校验选科值、数据关联和重复项。官网链接用于回看原始数据，应用查询走本地数据库。

## 模拟填报演示

1. 从对话页上传成绩单，或在「填报工作台」点「试用示例照片」。在工作台核对识别结果，必要时手动更正。
2. 点「试填一份模拟志愿」，然后发送。也可以逐轮输入「星澜理工」「大数据」。如果还没确定方向，输入「我还不确定报什么」，再回答「我喜欢数学和编程」「希望做数据分析」。对话也支持用模拟城市筛选，或询问模拟样本里的热门专业。
3. 在志愿草稿里调整顺序，点「预填并核对网页」。展开截图可查看 Playwright 填好后的模拟网页。刷新后仍可查看已保存的逐项核对结果。
4. 勾选人工确认框，点「确认并提交」。回执页可查看模拟站实际收到的志愿和顺序。改动志愿后，助手会重新要求预填和确认。

## 实现

- `frontend/index.html` 和 `frontend/app.js` 提供成绩、对话、志愿草稿、核对表和回执界面。独立的 `frontend/mock.html` 是 Playwright 实际操作的目标表单。
- `backend/agent/graph.py` 编排对话、草稿校验、预填回读和提交。目录及规则匹配用已知的模拟院校、专业和别名。
- `backend/agent/browser.py` 为每次浏览器操作创建独立上下文。预填后回读各行选中的院校和专业。提交前复现并再次核对经确认的草稿，随后点击模拟网页的提交按钮。
- `backend/agent/store.py` 用 SQLite 保存草稿和回执。授权绑定草稿版本及核对记录。模拟站原子写入回执，重复请求复用同一次提交结果。FastAPI 通过 SSE 推送浏览器步骤。
- `backend/agent/ocr.py` 在本机识别 JPEG、PNG 或 WebP 照片。原图在内存中处理，SQLite 保存成绩字段及确认状态。预填截图只随预填响应返回。

桌面版通过同源的 `/desktop` 加载 PilotDeck 前端，通过 `/api/desktop/health` 检查服务身份与页面是否就绪。原浏览器入口在 `/`。两者使用现有 SQLite 草稿和回执，浏览器与桌面各自记录本端正在看的草稿。

代提交目标为随项目提供的模拟站。独立的 Playwright MCP 工具仍可用 `python -m backend.mcp_server.browser_mcp_server` 启动。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
pnpm run test:desktop
pnpm run test:desktop-e2e
```

桌面端到端测试使用临时数据库，覆盖多轮查询、OCR、模拟提交、确认版本、后端复用和端口冲突。
