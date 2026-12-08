# 前端优化实施记录（河北志愿助手前端优化实施方案）

日期：2026-12-08。按文档实施顺序：窗体 → 侧栏 → 外围组件 → 集成验证。
同日追加「冀遇志愿助手品牌蓝白」轮次（见第七节）：品牌 Logo、蓝白主题、聊天蓝白、抽屉与标题带重叠修复、工作台状态机。

## 一、窗体与配色

- [desktop/main.mjs](../desktop/main.mjs)：`backgroundColor:"#FAF9FD"`；`titleBarStyle:"hidden"` + `titleBarOverlay:{color:"#F6F3FC", symbolColor:"#4A3F5C", height:42}`；启动页/错误页实色 #FAF9FD，正文 #261C39、强调 #6844B9。
- [shell.css](../frontend/pilotdeck/src/shell.css)：主题变量与文档色值一一对应（画布 #FAF9FD、标题带/侧栏 #F6F3FC、面板 #FFFFFF、边框 #E4DCF4、主操作/选中 #6844B9/#E7DCFB、悬停 #F0EAFF、正文/辅助 #261C39/#61586F）。
- 标题带 42px：拖动区用 `env(titlebar-area-x/width/height)` 留出原生控件安全区，仅空白区 `app-region:drag`，开关/按钮 no-drag；拖动区宽度 `min(env(...),100%)` 并 `overflow:hidden`，任何窗口状态下不产生页面横向滚动（修复了模拟 resize 时 env 不更新导致的溢出）。
- 窄窗（<1024px）标题带显示应用短名「河北志愿助手」。

## 二、侧栏

- [App.jsx](../frontend/pilotdeck/src/App.jsx)：外壳重构为标题带（侧栏开关）+ 侧栏 + 主区。侧栏顶部品牌图标+名称；全宽「对话」按钮复用 chat 视图；「志愿工作区」分组整行切换（浅紫底 #E7DCFB、深紫字 #6844B9、`aria-current="page"`）；「填报工作台」常驻入口，徽标=当前方案有效志愿条数，读屏名称「填报工作台，当前方案 N 条有效志愿」，无方案可进入；底部「模型设置」打开原弹窗、档案昵称入口菜单**向上展开**（切换/新建/删除确认复用原流程，长名称截断+title 全名）。
- 尺寸：展开 208px、内边距 12px、行高 38px、图标 17px、圆角 9px；品牌与底部固定，仅业务导航纵向滚动；默认/悬停/焦点/选中/禁用反馈齐全，焦点环覆盖整行。
- 断点：≥1024 默认展开、开关收成 56px 图标栏；641–1023 默认图标栏、开关展开式浮层；≤640 侧栏左浮层、选中或 Esc 收起。图标栏按钮保留中文 aria-label。
- 焦点管理：关浮层/弹窗后焦点回触发按钮；切换业务页聚焦页面标题（`focusVisible:false`，不显示多余焦点环）。
- 修复：resize 发生在监听注册前时带宽状态丢失 → effect 内立即校准 + window resize 监听。

## 三、外围组件（panels-unify 实施，[panels.css](../frontend/pilotdeck/src/panels.css) 局部样式）

- ProfilePanel：选科与成绩／资格限制／偏好三组卡片；来源与确认状态徽标；待核字段可见「确认」；上传/备份保留。
- Candidates：单条筛选栏（批次+轮次+搜索+状态+结果数）；内联加载/空态下一步/失败区域重试；出处入详情展开与外链。
- PlanPanel：sticky 表头长表、搜索+分段跳转；筛选保留原始序号；显式移动+版本确认；窄窗容器内横向滚动。
- ReviewPanel：四级文字+颜色；行号跳回长表；标题展示版本/快照短码/规则版本；过期（版本或快照不一致）提示重新审核。
- Snapshot：同系列卡片（当前快照/覆盖单位含 active/pending/来源/缺项可展开/刷新结果内联反馈）。
- ModelSettings：三分组弹窗；连接成功/失败反馈就近；不清空表单。
- Workbench：顶部模式/批次/轮次/绑定版本信息条；SSE 断开显示「连接中断，正在重连…」并在恢复后校正进度；回读表不一致行红色+文字；回执标注「模拟回执」；圆梦志愿 tab 按 adapters 显示「待实测」；河北正式保留人工对照与本人提交声明。
- 语义色均带文字标签；未使用全局 button/input/textarea/字体覆盖；聊天选择器未改动。

## 四、集成验证结果

- `pnpm --filter @admissions/pilotdeck-ui build`：成功（dist 产物含 shell.css/panels.css）。
- `node --test desktop/tests/backend.test.mjs frontend/pilotdeck/tests/api.test.mjs`：16/16 通过。
- `node desktop/tests/e2e.mjs`：3 场景通过（业务全链路：建档→对话生成→长表编辑→审核→可见浏览器模拟闭环→回执→旧审核失效→授权导出→OCR 防护；后端复用；端口冲突）。
- 96 条双批次闭环与超限拒绝：`tests/test_hebei_e2e_api.py`（76 项 Python 测试含此用例，本轮后端未改动）。

### 验收截图（Electron 实窗，CDP 抓帧）

| 配置 | 截图 | 观察 |
| --- | --- | --- |
| 1220×860 空态 | [shell-default-empty.png](shell-default-empty.png) | 展开侧栏、42px 标题带、聊天基准布局不变 |
| 1220×860 对话态 | [shell-default-conversation.png](shell-default-conversation.png) | 消息窄栏+底部悬浮胶囊输入条 |
| 900×700（中断点） | [shell-mid-rail.png](shell-mid-rail.png) | 56px 图标栏、徽标角标、短名标题 |
| 600×700（窄断点） | [shell-narrow-overlay.png](shell-narrow-overlay.png) | 左浮层侧栏+遮罩 |
| 440×590 最小窗 | [shell-min-window.png](shell-min-window.png) | 侧栏隐藏、聊天窄窗规则、无页面横向滚动 |
| 125% 缩放 | [shell-scale125.png](shell-scale125.png) | 布局完整、入口可达 |
| 150% 缩放 | [shell-scale150.png](shell-scale150.png) | 布局完整、入口可达 |

聊天回归基线：[ui-chat-empty.png](ui-chat-empty.png)、[ui-chat-conversation.png](ui-chat-conversation.png)（同 1220×860 尺寸对照）。

### 验收表对照

- 窗口颜色与操作：启动页→主界面→错误页同色无闪变；拖动/缩放/最大化/还原/关闭与标题带按钮可用（e2e + 实窗截图）。
- 默认窗与小窗：1220×860、440×590、两断点、125%/150% 均截图核对，入口可达、菜单可关、无重叠。
- 聊天：输入法/Enter/Shift+Enter/附件/下拉/卡片经 e2e 与截图回归；侧栏折叠与弹窗关闭后回对话可继续编辑（e2e 步骤 7/8 覆盖）。
- 表格与核对：96 条双批次搜索跳转、代号回读、旧审核失效（Python e2e + 桌面 e2e）。
- 设置与导出：Key 掩码/连接状态、保存确认与覆盖确认（桌面 e2e 步骤 8）。
- 模拟与正式入口：授权/暂停恢复/差异行/回执去重（桌面 e2e）；圆梦志愿「待实测」、正式本人提交（Workbench tab）。

## 五、圆梦志愿实测记录 / 阻塞项

**阻塞**：圆梦志愿网页端模拟填报实测需要许可范围内的测试账号与登录会话，当前会话不具备；适配器状态「待实测」已在界面与 [verification_records.md](verification_records.md) 列明待验证清单。取得测试账号后按清单执行：河北本科/专科模拟页添加、排序、保存、回读、暂停恢复与容量实测，并记录站点限制。

## 六、已知限制

- 模拟 resize（自动化）下 `env(titlebar-area-width)` 不刷新：已用 clamp+clip 保证不溢出；真实窗口缩放时 env 正常更新，原生控件安全区保留。
- 系统缩放验收通过 `--force-device-scale-factor` 模拟；真实 DPI 切换建议人工复核一次标题带按钮点击区。

## 七、品牌蓝白轮次（冀遇志愿助手前端页面实施方案）

### 7.1 品牌与主题
- Logo 原图入库：[jiyu-wordmark.png](../frontend/pilotdeck/src/assets/jiyu-wordmark.png)（冀遇字标，alt「冀遇 JiYu」）、[jiyu-emblem.png](../frontend/pilotdeck/src/assets/jiyu-emblem.png)（飞鸟书卷标；并排时装饰、单独时读「冀遇」）。展开侧栏字标 112×40 + 图标 40×40 白底留白；56px 图标栏 32px 飞鸟标；≤640 收起时标题带安全区内 22px 飞鸟标；浮层显示完整品牌区。替换原学士帽与重复副标题。
- 蓝白色板落地（shell.css 变量 + style.css 109 处换色 + panels.css）：窗体边线 #B8CDE5、标题带/侧栏 #EAF2FB、业务底色 #F5F8FD、卡片/表格 #FFFFFF、主按钮 #053F81 白字、侧栏选中 #D5E7FA、正文 #142D4B/次要 #4F6177、强调金 #F5B53A（数量徽标深字）、输入/表格分隔 #DBE5EF；语义色保留文字标签。
- 聊天区按用户口头要求整体蓝白（覆盖文档「保留浅紫」条款）：画布 #F5F8FD、胶囊输入/消息气泡/建议行/下拉同步蓝白系。
- Electron：backgroundColor/启动页 #F5F8FD；titleBarOverlay color #EAF2FB、symbolColor #142D4B、height 42；窗口/任务栏名「冀遇志愿助手」，标题带文字保留「河北高考志愿助手」（窄窗短名）。

### 7.2 抽屉与标题带重叠修复
- 根因：Drawer `inset:0` 从窗口顶端铺满，盖住 42px 标题带；原生窗口按钮恒在最上层，与抽屉头部/关闭按钮重叠。
- 修复：[style.css](../frontend/pilotdeck/src/style.css) `.workbench` 改为 `inset: var(--shell-titlebar-h) 0 0 auto`、高度扣除标题带；`::backdrop` 透明，改由 [shared.jsx](../frontend/pilotdeck/src/shared.jsx) Drawer 渲染 `.drawer-scrim`（inset 42px 起）作遮罩；抽屉关闭按钮位于抽屉自身头部。工作台/模型设置统一适用。验收截图 [shell-settings-open.png](shell-settings-open.png) 确认标题带完整、原生按钮区不被覆盖。

### 7.3 工作台状态机与就近反馈（文档第三、五节）
- [Workbench.jsx](../frontend/pilotdeck/src/Workbench.jsx) 创建区五态：方案读取中（内联加载）/ 读取失败（区域重试）/ 无方案（「还没有可用方案」+「去方案长表」→ 关抽屉、切长表、聚焦 #plan-generate-entry）/ 有方案未选（带名称·批次·轮次·版本·条数的选择项，选择前主按钮禁用；零条方案给「去补充志愿」）/ 待审核（主按钮「审核所选方案」）/ 审核可用（显示绑定版本与条数，主按钮「创建任务」）。
- 审核绑定工作台所选方案+当前版本+档案版本+快照（PlanVersion.snapshot_id 比对），独立于聊天活动方案；换方案/档案/版本清理过期审核、勾选与提示；过期/阻断在同区说明并给重新审核入口；同版本已有进行中任务时禁止重复创建。
- 全局红色「请先选择方案」移除，改抽屉内反馈；任务控制错误 likewise 局部化。「河北正式」页签同套选择/空态规则，无方案无任务显示「未选择方案」，不推定批次/版本。
- SSE 断开显示「连接中断，正在重连…」，恢复后 refreshTask 校正进度（沿用）。

### 7.4 业务页细节（biz-pages-blue 实施）
- Candidates：「已显示 X 项／共 Y 项」；行内仅代号+名称+资格+档位，选科/位次/来源入详情展开。
- PlanPanel：顶部信息行（名·批次·轮次·版本·条数），主按钮「审核」；sticky 表头；窄容器合并院校专业列（代号前导零保留）；jump prop 先清筛选再定位聚焦原序号行。
- ReviewPanel：顶行绑定版本+快照短码+四级计数；阻断置顶含证据；行号跳转经 App jump 清筛选后聚焦。
- ProfilePanel：保存/上传/识别/确认反馈内联于对应表单区，失败保留已录数据。
- Snapshot：顶行年份/digest/覆盖度/待核验总数/更新时间；覆盖单元「部分覆盖」「待核验 N 条」标记；来源缺项可展开。

### 7.5 本轮验证
- 构建成功；Python 76/76；Node 16/16；Electron e2e 3 场景通过（含新工作台流程：选择→审核所选→创建→授权→回读→确认→回执；版本修订后旧审核失效重审）。
- 实窗截图（CDP 抓帧）：[shell-default-empty.png](shell-default-empty.png)、[shell-default-conversation.png](shell-default-conversation.png)、[shell-settings-open.png](shell-settings-open.png)、[shell-mid-rail.png](shell-mid-rail.png)、[shell-narrow-overlay.png](shell-narrow-overlay.png)、[shell-min-window.png](shell-min-window.png)、[shell-scale125.png](shell-scale125.png)、[shell-scale150.png](shell-scale150.png)。
- 圆梦志愿：仍「待实测」（需许可测试账号），阻塞项不变。
