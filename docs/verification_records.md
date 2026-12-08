# 验收与待验证记录

按执行方案第八节的阶段交付与完成标准记录。日期：2026-12-08（开发回放基线）。

## 阶段 1：河北规则与数据

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 规则包（批次/轮次/96 条/选科规则） | ✅ | `backend/agent/hebei/rules.py`；`tests/test_hebei_core.py::RulesTests` |
| 本科批×物理/历史、专科批×物理/历史可追溯样例 | ✅ 部分覆盖 | 快照 `units` 四覆盖单元；来源目录含考试院原文链接与表格定位 |
| 代号前导零 | ✅ | 投档统计官方 4 位/2 位字符串；导入器补零；`tests/test_hebei_importer.py` |
| 96 条上限、轮次分离 | ✅ | `rules.MAX_CHOICES`、`BATCH_ROUNDS`；`test_generate_96_and_shortage`、`test_over_limit_rejected` |
| 导入器（解析/校验/冲突/差异预览/版本发布/回退） | ✅ | `importer.py`；`store.install_snapshot/rollback_snapshot`；`StoreTests.test_snapshot_rollback` |
| 一分一档换算 | ✅（按实际取得年份/分数段） | `data.band_for_score`；`DataTests`；缺口见快照 gaps |
| 完整数据 vs 缺失数据 | ✅ 明示 | 快照 `gaps`：省级计划册未全量取得；计划数/学费/选科缺失条目进待核验区；省外院校历史未纳入首期 |

已知缺口：
- 省级当年计划册（含全部在冀计划代号、计划数、学费、选科要求）未全量取得；高校官网计划与官方投档统计做同年名称→代号联接，联接依据写入条目 notes。
- 派生计划骨架（代号/名称官方）处于待核验区，不进入自动推荐；补齐字段后重新审核生效。
- 征集轮次缺额计划以公告元数据为主，逐条缺额计划待解析 PDF 后导入。

## 阶段 2：个人档案与志愿方案

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 多档案隔离、版本化事实（来源/确认状态） | ✅ | `Profile/Fact`；`StoreTests.test_profile_version_conflict` |
| 本地 OCR、候选值本人确认 | ✅ | `ocr.py` + `/profiles/{id}/scorecard`（confirmed=false 待核对） |
| 对话生成/编辑两批次方案 | ✅ | `ConversationTests.test_generate_both_batches` 等 |
| 96 条样本 + 候选不足样本 | ✅ | `test_generate_96_and_shortage` |
| 硬冲突/缺证据稳定复现 | ✅ | `RecommendTests`、`ReviewTests` |
| 旧审核失效可追踪 | ✅ | 审核绑定快照/版本；`test_snapshot_change_flags`；任务创建校验绑定 |
| 分档推荐（中位数/波动降级/参考不足） | ✅ | `test_reference_median_and_tier`、`test_volatility_downgrade`、`test_single_year_insufficient` |

## 阶段 3：桌面设置与授权导出

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 模型设置（服务商/地址/模型/Key/测试/清除） | ✅ | `settings.py` + `/settings/model*`；Key 入 Windows 凭据存储（keyring） |
| Key 掩码、日志/导出/数据库排除密钥 | ✅ | `mask_key`；导出与事件不含密钥 |
| 保存授权（一次一文件、覆盖再确认、临时文件原子替换） | ✅ | `export.py`；`tests/test_hebei_export.py`（17 用例） |
| Excel 前导零文本列 / PDF 页码批次审核状态 | ✅ | 同上 |
| 96 条导出完整、匿名讨论稿 | ✅ | 导出冒烟 96 条 both；讨论稿判定用例 |
| 桌面保存对话框 IPC | ✅ | `desktop/preload.cjs` + `main.mjs`；`desktop/tests/backend.test.mjs` |

## 阶段 4：模拟站可视化闭环

| 项 | 状态 | 证据 |
| --- | --- | --- |
| 河北两批次 96 行长表模拟站 | ✅ | `frontend/hebei/`；DOM 契约一致 |
| 可见浏览器、逐行进度、SSE 事件序号 | ✅ | `browser.py` TaskService；`/tasks/{id}/events` |
| 暂停/接管/恢复/停止、恢复重读补写 | ✅ | `tests/test_hebei_browser.py`（23 用例） |
| 回读核对、差异暂停 | ✅ | RowReadback；执行器逐行比对 |
| 人工确认代提交、回执去重 | ✅ | `accept_submission` 按方案版本去重 |
| 重启恢复 | ✅ | `recover()` 中间态置已暂停 |
| 本科/专科完整流程 e2e | ✅ | `tests/test_hebei_e2e_api.py::test_96_both_batches`（真实浏览器 96 条×两批次）；`pnpm run test:desktop-e2e`（Electron 全链路） |

## 阶段 5：圆梦志愿第三方测验 —— 待验证

入口：https://www.ymzy.cn/ 「填志愿 → 模拟填志愿」。适配器 `YuanmengAdapter` 未启用。
待验证项（测验时逐项记录）：
- 登录后河北省份、年份、批次选择范围；可写字段与保存方式；自动化可用范围与平台条款。
- 本科/专科模拟页分别验证添加、排序、页面显示、暂停恢复、逐条回读；「已保存」以站点列表顺序为证据。
- 站点最大容量与批次功能实测；96 条完整容量在自建模拟站独立验证。
- 测试账号会话与正式考生档案隔离；验收记录含站点/日期/账号类型/科类/批次/实测条数/回读/脱敏截图。

## 阶段 6：正式站受控接入 —— 待验证

平台：河北普通高校招生考试信息管理与服务平台（入口以目标考季公告为准）。适配器 `HebeiOfficialAdapter` 未启用；首期提供可见浏览器人工对照指引（`/api/hebei/official/guidance`）。
启用前须完成：
- 当季平台条款、填报说明与官方答复确认本人使用软件辅助录入的适用范围。
- 登录后页面元素、验证码、窗口期、保存语义、回读方式实站验收；输入/失焦/快捷键保存行为验证。
- 本人提交交接：应用停在「保存并提交」之前；提交后读取官方反馈或「所填志愿」回显核对。
- 页面未知/网络中断/提示含糊 → 提交状态待核实流程。

## 运行记录（2026-12-08 最终验证）

- `python -m unittest discover -s tests`：**76 项全部通过**（规则/快照/推荐/审核/编辑/对话 29，导出 17，浏览器任务 23，导入器 5，全链路集成 2）。
- `node --test desktop/tests/backend.test.mjs frontend/pilotdeck/tests/api.test.mjs`：**16 项全部通过**。
- `node desktop/tests/e2e.mjs`：**3 场景全部通过**——Electron 业务全链路（建档→对话生成→长表编辑→审核→可见浏览器模拟闭环→回执→旧审核失效→授权导出→OCR 防护）、后端复用、端口冲突。
- 96 条必测用例：本科批与专科批各完成 96 条编码、排序、保存、导出（openpyxl 读回校验前导零文本列与 96 行）、真实 Playwright 预填与逐行回读、确认代提交与回执；第 97 条插入返回 422 上限提示，前 96 条完整保留。
- 前端构建：`pnpm build:desktop` 成功（dist/index.html + pilotdeck-assets）。
- 回放快照：`backend/data/hebei_2026.json`——35 个来源、7957 条计划（含 134 条高校官网可填计划与征集缺额）、20622 条 2024–2026 官方投档记录（河北相关院校）、6 张一分一档表；164 项缺口如实列明。
- 真实数据性能：快照装载 ~0.6s，2323 条候选资格+参考计算 ~0.1s（历史索引+名称跨年联接）。

### 修复的关键问题
- **numpy/OpenBLAS 初始化死锁**：Electron 子进程中若先启动 stdin 监视线程再导入 numpy（openpyxl 可选依赖）会挂起启动。修复：`backend/desktop.py` 在启动任何线程前预导入 numpy；stdin 监视改用原始 `os.read` 避免退出时缓冲锁致命错误。
- **跨年院校/专业代号重编**：河北代号逐年变化（如河大 0744→0539→0595）。历史参考按「当年代号优先 + 院校名称/专业名称联接」匹配，映射依据写入参考条目 `mapping` 字段。
- **专业代号含字母**（如 B6）：模型放宽为 2 位数字或大写字母，保留前导零。
- 宿主环境 `ELECTRON_RUN_AS_NODE=1` 会把 Electron 变为纯 Node：e2e 子进程环境显式移除。

### 已知限制
- 省级计划册未全量取得：多数计划处于待核验区（计划数/学费/选科缺失），自动推荐仅覆盖已核对高校；`include_pending` 支持人工选入待核验条目生成草稿（审核持续标注，正式代填被禁止）。
- 征集缺额计划为 OCR 转录（以原 PDF 为准），专科征集 1/3 未解析；逐轮缺额数记录在条目 notes。
- 一分一档表高分端合并档无法逐分拆分（官方未公布），coverage 如实标注。
- 圆梦志愿与河北正式站自动执行未启用（待验证清单见上）。

## 记忆与模型管理验收（实施文档阶段 1–3，2026-12-08 晚）

- 后端：providers（6 预设+自定义、keyring 每服务商密钥、discover、逐模型测活并发 3）、memories（唯一活跃槽/取代链/protected/审计/FTS5/迁移前备份）、learning（提取+待确认、脱敏、protected 跳过）、chat model_id + memory_trace。
- 前端：ModelPicker 分组选择器（键盘巡航/焦点恢复/按会话保存）、服务商管理弹窗（预设/发现/测活/掩码）、记忆页（事实/偏好/笔记/待核对四组、新建/编辑/保护/审计/学习开关）、侧栏「记忆」入口与 pending 徽标。
- 测试：Python **140/140**（同槽并发 409、protected 不覆盖、取代链可追溯、pending 拒绝无残留、provider 删除清理 keyring、discover 401/403、测活部分成功、脱敏抽检、档案版本 bump 失效旧审核、学习候选不自动生效）；Node **23/23**；Electron e2e **4 场景**（业务全链路、记忆/选择器/服务商管理、后端复用、端口冲突）。
- 实窗截图：[shell-memory.png](shell-memory.png)、[shell-picker.png](shell-picker.png)、[shell-providers.png](shell-providers.png)、[ui-chat-empty.png](ui-chat-empty.png)、[ui-chat-conversation.png](ui-chat-conversation.png)。
- 安装包终版实测（含记忆/服务商后端）：桌面/开始菜单快捷方式 true、health ui_ready true、快照 2026 四单元、候选 2323、keyring 写入/掩码/清除 true、退出清理 true；`release/JiyuVolunteer-Setup-1.0.0.exe` 约 405.6 MB。
- 安装包遗留问题根因归档：桌面快捷方式"缺失"系测试脚本查错桌面路径（系统重定向至 D:\Users\Lenovo\Desktop，NSIS $DESKTOP 正确跟随）；启动失败系 DSH 派生 shell 的 ELECTRON_RUN_AS_NODE=1 污染（测试脚本已剔除）；NSIS customInstall 执行追踪日志见 %TEMP%\jiyu-volunteer-install.log。
