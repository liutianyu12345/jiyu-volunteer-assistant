# 冀遇志愿助手 1.0.0 发布说明（Windows x64）

发布日期：2026-12-08
标签：`v1.0.0` · 仓库：https://github.com/liutianyu12345/jiyu-volunteer-assistant

## 下载

- 安装包：[JiyuVolunteer-Setup-1.0.0.exe](https://github.com/liutianyu12345/jiyu-volunteer-assistant/releases/download/v1.0.0/JiyuVolunteer-Setup-1.0.0.exe)（425,345,675 字节 / 约 405.6 MB）
- SHA256：`C572F7E55656EDEB6879CBDF0C07627D9FBA4B86C919899FBEF6D3EA383F7AB2`
- 仓库内同步：`release/JiyuVolunteer-Setup-1.0.0.exe`（Git LFS 指针，克隆后 `git lfs pull` 获取实体；也可直接从 Release 附件下载）

## 安装与运行

1. 双击安装包，选择安装目录（默认 per-user）；创建桌面/开始菜单快捷方式。
2. 启动「冀遇志愿助手」；后端为本机 FastAPI（127.0.0.1:8000），数据存 `%APPDATA%/冀遇志愿助手/admissions.sqlite`。
3. 模型密钥在「模型设置」配置，存 Windows 凭据库；未配置时使用本地规则引擎。
4. 卸载经「设置→应用」或安装目录卸载器；用户数据目录不随卸载删除。

## 包内容

- Electron 42.3.3 外壳（42px 标题带 + 原生按钮覆盖区）
- 嵌入式 Python 3.11.9 + 全部后端依赖（FastAPI/LangGraph/Playwright/RapidOCR/openpyxl/reportlab/keyring 等）
- 内置 Chromium（Playwright 1.64.1 对应 revision），模拟填报可见浏览器离线可用
- 前端构建产物（React 18 + Vite 7）与内置河北模拟站
- 2026 回放快照 `backend/data/hebei_2026.json`

## 验证摘要

- Python 140/140、Node 23/23、Electron e2e 4 场景全绿。
- 安装包静默安装实测：快捷方式✓ 启动✓ 快照✓ 候选✓ 凭据写入/掩码/清除✓ 退出清理✓。
- 96 条双批次模拟闭环、超限拒绝、旧审核失效、授权导出、暂停恢复、回执去重均通过。

## 打包复现

```powershell
pnpm run build:desktop
pnpm run prepare:runtime   # 嵌入式 Python + 依赖 + 内置 Chromium（首次联网）
pnpm run dist:win          # release/JiyuVolunteer-Setup-1.0.0.exe
```

镜像可设 `ELECTRON_MIRROR` / `ELECTRON_BUILDER_BINARIES_MIRROR`（npmmirror）。

## 已知缺口

见 [CHANGELOG](CHANGELOG.md) 与 [验收记录](verification_records.md)：省级计划册待补全、征集 OCR 转录待复核、圆梦志愿/正式站待验证。
