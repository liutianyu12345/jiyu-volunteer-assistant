# 河北高考志愿助手

面向河北生源考生和家长的本地桌面志愿助手（品牌：冀遇志愿助手）：对话整理条件，软件核对招生数据与报考规则，生成可审核、可编辑、可导出的分批次志愿方案。内置河北模拟站验收可视化代填、确认、代提交与回执；正式站由考生本人在官网复核并提交。

## 许可证

本项目原创代码采用 **MIT** 许可证（见 [LICENSE](LICENSE)）。其中 `frontend/pilotdeck/` 目录衍生自 PilotDeck（AGPL-3.0-only），该目录保留其原许可证与归属说明（[LICENSE](frontend/pilotdeck/LICENSE)、[SOURCE.md](frontend/pilotdeck/SOURCE.md)），不适用 MIT。招生数据快照保留官方来源署名与出处记录。

按 [docs/河北高考志愿助手执行方案.docx](docs/河北高考志愿助手执行方案.docx) 实施，接口契约见 [docs/hebei_api_contract.md](docs/hebei_api_contract.md)，验收与待验证记录见 [docs/verification_records.md](docs/verification_records.md)。

## 规则基线（2026 回放）

| 批次 | 志愿单元 | 每轮上限 | 轮次 |
| --- | --- | --- | --- |
| 普通类本科批 | 专业(类)+学校 | 96 条 | 1 次集中填报 + 2 次征集 |
| 普通类专科批 | 专业(类)+学校 | 96 条 | 1 次集中填报 + 3 次征集 |

平行志愿，每条填写一个院校代号（4 位）和一个专业代号（2 位），代号保留前导零；志愿顺序连续，每批次独立保存并提交。规则集中在 `backend/agent/hebei/rules.py`，上线时以目标考季正式规则为准。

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

完成后双击 [desktop/launch.cmd](desktop/launch.cmd) 打开独立窗口。开发时可以用 `pnpm run desktop` 重新构建并启动。桌面版使用项目的 `.venv` 和 `.env` 配置，启动自己的本地 FastAPI，或复用同一项目已启动且兼容的后端。退出窗口会关闭随它启动的后端。

桌面对话界面基于 PilotDeck `8492d17`（AGPL-3.0，[源码归属](frontend/pilotdeck/SOURCE.md)）。模型 API Key 在「模型设置」页配置，写入 Windows 凭据存储（keyring），界面仅显示掩码；无可用模型时对话回退本地规则解析，建档、筛选、审核、导出等基础能力不受影响。

## 本地浏览器入口

```powershell
.\.venv\Scripts\python.exe -m backend.main
```

打开 http://127.0.0.1:8000/ （与桌面版同一前端）。`.env.example` 可调整端口、数据库与浏览器可见性；河北执行方案要求可见浏览器，`BROWSER_HEADLESS` 保持 `false`。

## 招生数据与快照

- 回放快照：`backend/data/hebei_2026.json`，由 `scripts/build_hebei_snapshot.py` 从 `backend/data/hebei_research/` 的公开资料搜集成果组装。
- 历史投档：2024–2026 年河北本科批/专科批 × 物理/历史官方投档统计（河北省教育考试院），首期聚焦河北相关院校；每条记录保留发布机构、原文链接与表格定位。
- 招生计划：高校官网在冀计划（计划数等）与官方投档统计做同年同校同专业名称→代号联接；计划数/学费/选科要求缺失的条目进入**待核验区**，不进入自动推荐。完整覆盖须以省级当年计划册及更正公告对照，缺口在快照 `gaps` 与界面快照卡片中列明。
- 一分一档表：按年按科类换算同分位次区间（累计人数减同分人数加一 至 累计人数）；考生只有分数时用当年同科类区间靠后端保守试算，可本人更正。
- 导入器：设置页/快照卡片支持 Excel、CSV、JSON 导入（解析→校验→重复冲突检查→差异预览→确认后原子发布），保留上一份快照可回退；PDF 须先经 OCR 与人工复核转表格。
- 启动时按内容摘要检查快照文件更新；库内用户导入优先保留。

## 推荐与审核

- 先校验可填资格（首选科目、再选规则：无要求/单科/全部满足/满足任一、单科/语种/体检/资格限制），明确冲突列禁报理由，缺证据进待核验。
- 至少两个可比历史年度取参考位次中位数分档：冲 [-10%,0)、稳 [0,8%)、保 [8%,20%)、垫 [20%,+∞)；有可比年度参考位次比考生靠前时保/垫降为稳并标波动依据；数据不足标「参考不足」，可人工选入。
- 默认风险混合 冲20% 稳35% 保30% 垫15%，可对话调整；候选不足时显示缺额档位与主要限制。
- 独立审核输出 阻断/待核验/风险/通过，绑定档案版本、方案版本、快照与规则版本；任一变化旧审核失效。

## 模拟填报闭环

1. 建档补齐事实（对话/表单/成绩单照片本地 OCR，候选值经本人确认生效）。
2. 对话生成方案：「分别生成本科和专科两份方案，各 96 条」「把第 3 条移到第 8 位」「剔除年学费高于 1 万的选项」「复制成城市优先版」「审核这份方案」「对比两份方案」「恢复上一版」。
3. 审核无阻断后在浏览器工作台授权，可见 Playwright Chromium 打开内置河北模拟站（`/hebei-mock/{task_id}`，96 行长表），逐行填写、回读核对，SSE 推送进度；可暂停/接管/恢复/停止。
4. 勾选人工确认后应用代提交模拟站，回执按方案版本去重（重复请求返回同一回执）。正式站模式首期仅提供可见浏览器人工对照指引（`/api/hebei/official/guidance`），最终提交由考生本人完成。
5. 「导出 Excel 和 PDF」：桌面弹出保存授权，一次授权对应所选方案与文件；Excel 代号列文本保留前导零，PDF 连续页码带批次/轮次/审核状态/数据时间；未审核或含待核验标注「讨论稿」，默认匿名考生标签。

圆梦志愿第三方测验与河北正式站自动执行保留适配器与待验证清单（`backend/agent/hebei/adapters.py`），见验收记录。

## 实现

- `backend/agent/hebei/`：rules（规则包）、models（档案/方案/审核/任务模型）、store（SQLite 增量迁移）、data（快照目录与位次换算）、importer（导入器）、recommend（推荐引擎）、review（独立审核）、planops（编辑/对比/恢复）、conversation（结构化命令对话）、settings（模型设置与凭据）、export（Excel/PDF）、browser（任务执行器）、adapters（站点适配器）、api（路由）。
- `frontend/hebei/`：内置河北模拟站（96 行代号长表、行内校验、搜索定位、回执）。
- `frontend/pilotdeck/`：桌面 React 界面（档案切换、批次轮次、方案长表、版本对比、审核清单、浏览器工作台、模型设置、导出授权）。
- `desktop/`：Electron 主进程、保存对话框 IPC（preload）、后端生命周期管理。
- 独立 Playwright MCP 工具仍可用 `python -m backend.mcp_server.browser_mcp_server` 启动。
- 旧江苏数据与代码已按用户要求删除；SQLite 迁移会移除 jiangsu_* 表。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
pnpm run test:desktop
pnpm run test:desktop-e2e
```

必测用例覆盖：96 条与超限、选科规则、位次错年与同分区间、对话编辑与版本冲突、来源更新与缺证据、授权与隐私、网页暂停恢复、模拟提交去重、多档案与故障恢复。详见 [docs/verification_records.md](docs/verification_records.md)。

## 打包 Windows 安装包

安装包为 NSIS exe（electron-builder），内含 Electron 壳、嵌入式 Python 3.11 运行时与全部后端依赖、前端构建产物、河北回放快照与 Playwright Chromium（可见浏览器）。用户数据（SQLite/凭据）保存在 `%APPDATA%/冀遇志愿助手` 与 Windows 凭据管理器，卸载不删除数据目录。

```powershell
# 1) 前端构建
pnpm run build:desktop
# 2) 准备嵌入式 Python 运行时 + 内置 Chromium（首次需联网下载）
pnpm run prepare:runtime
# 3) 生成安装包（release/JiyuVolunteer-Setup-1.0.0.exe）
pnpm run dist:win
```

- 运行时准备脚本 [scripts/prepare_python_runtime.ps1](scripts/prepare_python_runtime.ps1)：python.org 嵌入式包 + 用项目 .venv 的 pip 以 `--target` 安装依赖（锁定 playwright 与 .venv 同版本以匹配内置 Chromium revision），并复制 `%LOCALAPPDATA%\ms-playwright\chromium-*`。
- 打包配置 [electron-builder.yml](electron-builder.yml)：`extraResources` 带入 python/backend/frontend/ms-playwright/preload；backend 排除 `__pycache__` 与 `data/hebei_research` 原始材料。
- 安装态路径适配见 [desktop/main.mjs](desktop/main.mjs) 与 [desktop/backend.mjs](desktop/backend.mjs)：`app.isPackaged` 时 root=resources，数据库落 userData，`PLAYWRIGHT_BROWSERS_PATH` 指向内置浏览器。
- 镜像：`ELECTRON_MIRROR` / `ELECTRON_BUILDER_BINARIES_MIRROR` 可指向 npmmirror（国内网络）。
- 安装实测：`node desktop/tests/e2e.mjs` 之外，可用静默安装 `JiyuVolunteer-Setup-1.0.0.exe /S /D=<目录>` 后启动抽验（健康检查、快照、候选查询）。
