# 河北志愿助手接口契约（阶段 1–4）

本文件是后端 `/api/hebei/*`、河北模拟站、桌面 IPC 与前端之间的约定。
模型定义见 `backend/agent/hebei/models.py`，规则见 `rules.py`，存储见 `store.py`。
错误统一 `{"detail": "中文消息"}`；版本冲突 409；缺参数 422；找不到 404。

## 数据环境标识
- `data_env`: `内置回放`（河北快照）/ `内置模拟`（模拟站任务）/ `第三方演练` / `河北正式`。
- 模拟站、圆梦志愿演练、河北正式在界面、存储与运行目标中分别标识（task.mode）。

## 元数据与快照
- `GET /api/hebei/meta` → `{rules, snapshot, data_env}`；snapshot 为 coverage()（含 units/gaps/sources/digest/last_checked），未导入时为 null。
- `POST /api/hebei/snapshot/refresh` → `{changed, digest, last_checked}`
- `POST /api/hebei/snapshot/rollback` → `{digest}`

## 档案
- `GET /api/hebei/profiles` → `{profiles:[Profile]}`
- `POST /api/hebei/profiles` `{label}` → Profile（201）
- `GET /api/hebei/profiles/{id}` → Profile
- `PUT /api/hebei/profiles/{id}` `{version, patch:{...}}` → Profile（version+1）。patch 可含 label/first_subject/electives/score/rank/subject_scores/language/health/qualifications/preferences；score/rank/language 为 `{value, source, confirmed}` Fact。
- `DELETE /api/hebei/profiles/{id}?confirm=yes` → `{deleted:true}`
- `POST /api/hebei/profiles/{id}/scorecard`（图片原始 body，≤8MB）→ `{profile, reply}`；OCR 值 source="OCR"、confirmed=false，须本人确认。

## 候选查询
- `POST /api/hebei/candidates` `{profile_id, batch, round?, page?, page_size?, keyword?, eligibility?}`
  → `{total, page, page_size, items:[Candidate], rank_basis}`；Candidate 含 plan/eligibility/hit_conditions/blocked_reasons/pending_reasons/reference/tier/matched_soft/college_history/source_ids。

## 方案
- `POST /api/hebei/plans` `{profile_id, batch, round?, name?, target_count?, mix?}` → `{plan, report}`（report 含 shortage/tier_counts/main_limits）。
- `GET /api/hebei/plans?profile_id=` → `{plans:[Plan]}`（含全部 versions）
- `GET /api/hebei/plans/{id}` → Plan
- `POST /api/hebei/plans/{id}/changes` `{expected_version, actions:[ChangeAction], confirm?}`
  - 破坏性操作（filter_remove/sort/≥3 条 remove/restore）且 `confirm!=true` → `{needs_confirmation:true, preview:diff, summary}`（不落库）。
  - 否则应用 → `{plan, diff, summary}`（生成新版本）。
- `POST /api/hebei/plans/{id}/restore` `{expected_version, target_version, confirm?}` → 同上两步。
- `POST /api/hebei/plans/compare` `{a:{plan_id, version?}, b:{plan_id, version?}}` → `{diff, a_name, b_name, a_version, b_version}`。
- `POST /api/hebei/plans/{id}/copy` `{name, sort_by?}` → `{plan}`（复制当前版本条目，可按 city/tier 重排）。
- `DELETE /api/hebei/plans/{id}` → `{deleted:true}`

ChangeAction 见 `planops.py`：move/remove/insert/lock/unlock/sort/filter_remove。

## 审核
- `POST /api/hebei/plans/{id}/review` `{version?}` → ReviewReport（items 含 check/row/severity/rule_source/evidence/suggestion）。
- `GET /api/hebei/reviews/{review_id}` → ReviewReport
- 审核绑定 plan_version/profile_version/snapshot_id/rules_version；任一变化后旧审核失效（API 校验）。

## 浏览器任务
- `POST /api/hebei/tasks` `{plan_id, version?, review_id, mode?}` → BrowserTask（state="待授权"）。
  - 校验审核绑定当前版本且无阻断；`河北正式` 模式首期返回 409「正式站受控接入未启用，请使用可见浏览器人工对照填写指引」。
- `POST /api/hebei/tasks/{id}/authorize` `{plan_version, review_id}` → `{task}`（后台开始执行）
- `POST /api/hebei/tasks/{id}/pause` / `resume` / `stop` → `{task}`
- `POST /api/hebei/tasks/{id}/confirm-submit` → `{task}`（仅内置模拟/第三方演练；代提交后返回回执）
- `GET /api/hebei/tasks/{id}` → BrowserTask；`GET /api/hebei/tasks?profile_id=` → `{tasks}`
- `GET /api/hebei/tasks/{id}/events` → SSE，`id:` 递增事件号，`data:` JSON `{text, state?, row?, filled?, total?}`；支持 Last-Event-ID 重连。

任务状态机：待授权 → 定位并核实 → 填写 → 回读 → 待本人提交 →（confirm-submit）→ 结果待核实 → 已核实；异常 → 已暂停（pause_reason）；stop → 已停止。正式模式含「等待本人登录」。恢复时重新读回页面当前值再补写未完成项。同一考生同一时刻仅一个正式任务。

## 河北模拟站（Playwright 目标）
- `GET /hebei-mock/{task_id}` → 页面（frontend/hebei/mock.html）。
- `GET /api/hebei-mock/{task_id}/config` → `{batch, round, year, first_subject, max_choices:96, colleges:[{code,name}], majors:{college_code:[{code,name}]}, receipt}`。
- `POST /api/hebei-mock/{task_id}/submit` `{authorization, rows:[{college_code, major_code}]}` → `{number, submitted_at, rows, plan_version}`；同一已确认版本重复请求返回原回执；authorization 为一次性令牌。
- `GET /api/hebei-mock/{task_id}/receipt` → receipt | null。

页面 DOM 约定（执行器依赖）：
- `#site-header` 文本含批次/轮次/年份/科类；`#rows[data-ready='true']` 就绪标记。
- 96 行 `.row`：`#college-{i}`（4 位代号输入框）、`#major-{i}`（2 位代号输入框）、`.row-name`（解析出的名称）、`.row-feedback`（站点校验反馈，如「代号不存在」）。i 从 0 起。
- 输入失焦即解析名称并校验代号；代号不存在时 `.row-feedback` 给出错误。
- `#approval` 隐藏域（授权令牌）、`#submit-choices` 提交按钮、`#form-result[data-status]`、`#receipt-number`。
- 回执存在时输入框禁用并显示已收志愿。

## 导出
- `POST /api/hebei/exports/preview` `{plan_id, version?, format:"xlsx"|"pdf"|"both", anonymized?}`
  → `{request_id, plan_name, version, formats, discussion_draft, rows, anonymized}`。未审核或含待核验 → discussion_draft=true（文件标注「讨论稿」）。
- `POST /api/hebei/exports` `{request_id, path, overwrite?}` → `{export}`。先写临时文件再替换；目标存在且 overwrite!=true → 409 `{detail, needs_overwrite:true}`。一次授权仅对应所选方案与输出文件。
- `GET /api/hebei/exports/{request_id}/download` → 文件下载（浏览器入口回退；默认匿名）。
- Excel：结构化志愿主表 + 审核明细 + 资料来源三个工作表；代号列文本格式保留前导零。
- PDF：连续页码、批次/轮次、审核状态、数据时间；中文用 reportlab CID 字体 STSong-Light。
- 匿名：考生标签替代姓名，遮盖身份证/考生号等无关个人资料。

## 模型设置
- `GET /api/hebei/settings/model` → ModelSettings（has_key/key_mask，绝不返回明文 Key）
- `PUT /api/hebei/settings/model` `{provider, base_url, model, api_key?, enabled, send_minimal_context}` → 掩码状态；api_key=null 不动，"" 清除。
- `DELETE /api/hebei/settings/model` → 清除后的状态
- `POST /api/hebei/settings/model/test` → `{ok, reply|error}`（只发送测试内容）

## 对话
- `POST /api/hebei/chat` `{profile_id, plan_id?, message}`
  → `{reply, profile?, plan?, plans?, candidates?, review?, task?, pending_questions:[str], change_preview?, executed:[str], evidence:[str]}`
- 结构化命令（Pydantic 校验）：update_profile / set_preferences / query_candidates / generate_plan / edit_plan / compare_plans / review_plan / restore_version / export / start_fill。
- 模型不可用时回退本地规则解析；模型错误保留用户原话与当前草稿。

## 桌面 IPC（Electron）
- preload 暴露 `window.hebeiDesktop.saveFile({defaultName, filters})` → `{canceled, path}`（ipcRenderer.invoke("hebei:save-dialog")）。
- main.mjs 处理对话框；覆盖确认由后端 409 + 前端再次确认后携 overwrite:true 重试。
- `desktop/backend.mjs` 外链白名单更新为河北来源域名 + 圆梦志愿 + github.com。
