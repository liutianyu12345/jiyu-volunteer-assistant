<div align="center">

<img src="frontend/pilotdeck/src/assets/jiyu-emblem.png" width="96" alt="冀遇 logo" />

# 冀遇志愿助手 · JiYu

*查候选、排长表、核对志愿 —— 本地优先的河北高考志愿助手*

[![source](https://img.shields.io/badge/source-1.1.0-brightgreen)](https://github.com/liutianyu12345/jiyu-volunteer-assistant/releases/tag/v1.1.0)
[![license](https://img.shields.io/badge/license-MIT-orange)](LICENSE)
[![python](https://img.shields.io/badge/python-3.11+-blue)](backend/requirements.txt)
[![electron](https://img.shields.io/badge/electron-42-9feaf9)](desktop/package.json)
[![platform](https://img.shields.io/badge/platform-Windows-lightgrey)](https://github.com/liutianyu12345/jiyu-volunteer-assistant/releases/download/v1.1.0/JiyuVolunteer-Setup-1.1.0.exe)

[架构](#架构) · [快速开始](#快速开始) · [API](docs/hebei_api_contract.md) · [更新日志](docs/CHANGELOG.md) · [发布说明](docs/RELEASE-1.1.0.md)

[下载 冀遇志愿助手 1.1.0（Windows x64 安装包）](https://github.com/liutianyu12345/jiyu-volunteer-assistant/releases/download/v1.1.0/JiyuVolunteer-Setup-1.1.0.exe) · [1.1.0 发布说明](docs/RELEASE-1.1.0.md) · [更新日志](docs/CHANGELOG.md)

</div>

---

**冀遇志愿助手（JiYu）** 是一个 Windows 桌面端的本地优先高考志愿智能体。它由 Electron 原生外壳和运行在本机的 FastAPI + LangGraph 服务组成：考生档案、长期记忆、志愿方案、审核记录与模拟回执都保存在本地 SQLite，不依赖云端账号。

它面向河北生源考生与家长：按 2026 年公开规则核对招生计划与报考资格，生成可审核、可编辑、可导出的分批次志愿方案；内置河北模拟站验收可视化代填、确认、代提交与回执；正式站由考生本人在官网复核并提交。模型连接可选配（OpenAI 兼容 / Anthropic），未配置时以本地规则引擎完成建档、筛选、推荐、审核与导出。

## 桌面体验改版（1.1.0）

首次使用从首页进入「考生档案」。输入的成绩先存为本机草稿，核对后点「保存档案」。收藏、查询与对话按档案区分。无方案时也能先收藏，选择 2–4 个同范围专业进行对比，或从所选条目直接建表。

默认推荐为零时先查看原因和缺额。明确选择后，待核验项可加入讨论稿。审核按原因分组，点问题可筛选受影响志愿，点行号可定位并返回。导出讨论稿默认匿名并隐藏总分和位次。内置演练仅供模拟，正式填报由本人完成。

在「系统设置」中可打开大字号，或分别关闭进度首页、收藏与对比、长表高级编辑、审核分组。开关重启生效。安装版开箱可用。源码版需先构建前端并启动同一工作区的后端。

[改版验收与截图](docs/verification_records.md#ux-20261231) · [接口变更](docs/hebei_api_contract.md#ux-api)

## 长期记忆

考生档案与兴趣偏好以**记忆槽**形式保存：事实（选科/成绩/位次/单科/语种/体检/资格）与偏好（硬条件/软偏好/学费上限/风险比例）为类型化槽，自由笔记为补充记忆；同槽唯一活跃、新值走取代链留痕、`protected` 槽不被自动覆盖。

对话中模型提取的候选记忆进入**待核对队列**，本人确认后才生效（可整体关闭自动学习）；每次变更写审计。记忆页支持新建/编辑/保护/删除/审计查看，与档案面板双入口一致；送模型前自动脱敏（身份证/考生号/手机号）。

## 模型连接与切换

多服务商连接（DeepSeek/OpenAI/Anthropic/Kimi/Qwen/MiMo 预设 + 自定义），密钥仅存 Windows 凭据库、界面只显示掩码；支持从服务商拉取模型列表与逐模型测活。聊天输入条内嵌分组模型选择器，「本地规则」兜底，选择按会话保存。

## 河北规则与数据

普通类本科批/专科批 × 物理/历史，每轮最多 **96 条**「专业(类)+学校」平行志愿；集中填报与征集各轮独立保存提交。2026 回放快照含 2024–2026 三年官方投档统计、一分一档表与高校在冀计划，来源可回查；代号保留前导零，跨年按名称联接并记录映射依据。导入器支持 Excel/CSV/JSON：校验→差异预览→原子发布→可回退。

## 方案与独立审核

冲/稳/保/垫分档（参考位次中位数、波动降级、参考不足标注），默认混合 20/35/30/15 可对话调整；候选不足如实报告缺额。独立审核输出 阻断/待核验/风险/通过，绑定档案版本、方案版本、快照与规则版本，任一变化旧审核失效。授权导出 Excel/PDF：代号文本列保留前导零、匿名讨论稿、一次授权一个文件。

## 模拟填报闭环

可见 Playwright Chromium 打开内置河北模拟站（96 行代号长表），逐行填写与回读核对，SSE 推送进度，可暂停/接管/恢复/停止；本人确认后应用代提交，回执按方案版本去重。正式站提供逐行人工对照指引，最终提交由考生本人完成。

## 演示

[![演示视频](docs/demo/preview-1.png)](docs/demo/冀遇志愿助手-演示.mp4)

**新版操作演示**（约 74 秒，1280 × 800，中文字幕，无声）。使用临时考生档案演示建档、对话生成、长表详情、分组审核、收藏对比、偏好记忆和模拟回执。画面中的待核验项目用于讨论。正式提交由考生本人完成。录像可通过 [录制脚本](scripts/record_demo.py) 复现。

## 快速开始

**安装包（推荐）**：下载 [JiyuVolunteer-Setup-1.1.0.exe](https://github.com/liutianyu12345/jiyu-volunteer-assistant/releases/download/v1.1.0/JiyuVolunteer-Setup-1.1.0.exe) 双击安装；内含嵌入式 Python 运行时与内置 Chromium，离线可用；数据保存在 `%APPDATA%/冀遇志愿助手` 与 Windows 凭据库。

**开发运行**：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
pnpm install
pnpm run build:desktop
pnpm run desktop          # 或 .\.venv\Scripts\python.exe -m backend.main 后打开 http://127.0.0.1:8000/
```

**打包安装包**：`pnpm run prepare:runtime` → `pnpm run dist:win`（详见 [发布说明](docs/RELEASE-1.1.0.md)）。

## 架构

- `desktop/`：Electron 主进程（42px 标题带 + 原生按钮覆盖区、保存授权 IPC、后端子进程生命周期）
- `backend/agent/hebei/`：规则包、快照目录与导入器、推荐引擎、独立审核、方案编辑、记忆与多服务商、对话编排、浏览器任务执行器、导出
- `frontend/pilotdeck/`：React 18 + Vite 7 桌面界面（PilotDeck 衍生，AGPL-3.0；其余原创代码 MIT）
- `frontend/hebei/`：内置河北模拟站（96 行长表）
- `backend/data/hebei_2026.json`：2026 回放快照（来源与缺口如实列明）

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests   # 140 项
pnpm run test:desktop                                       # 23 项
pnpm run test:desktop-e2e                                   # Electron 4 场景
```

必测用例与实窗截图见 [验收记录](docs/verification_records.md)：96 条双批次闭环、超限拒绝、版本冲突、旧审核失效、授权导出、暂停恢复、回执去重、记忆与服务商管理。

## 许可证

原创代码 [MIT](LICENSE)。`frontend/pilotdeck/` 衍生自 PilotDeck（AGPL-3.0-only），保留其 [许可证](frontend/pilotdeck/LICENSE) 与 [归属](frontend/pilotdeck/SOURCE.md)。招生数据保留官方来源署名。参照项目 slothy（MIT）仅设计参照，未复制源码。
