# -*- coding: utf-8 -*-
"""生成《冀遇志愿助手记忆与模型管理实施方案》docx。"""
from docx import Document
from docx.shared import Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn

doc = Document()
style = doc.styles["Normal"]
style.font.name = "Microsoft YaHei UI"
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei UI")


def h(text, level):
    p = doc.add_heading(text, level=level)
    for run in p.runs:
        run.font.name = "Microsoft YaHei UI"
        run._element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei UI")
    return p


def para(text):
    return doc.add_paragraph(text)


def table(headers, rows):
    t = doc.add_table(rows=1, cols=len(headers))
    t.style = "Table Grid"
    for i, head in enumerate(headers):
        t.rows[0].cells[i].text = head
    for row in rows:
        cells = t.add_row().cells
        for i, value in enumerate(row):
            cells[i].text = str(value)
    return t


title = doc.add_heading("冀遇志愿助手记忆与模型管理实施方案", level=0)
para("Windows 桌面版 · 参照 slothy（Mzys521/slothy，MIT）· 2026 年 12 月 8 日")
para("本文档定义「多服务商模型连接 + 聊天模型切换」与「考生档案/兴趣偏好的记忆化（可自定义编辑）」两项能力的实施方案。"
     "参照项目 slothy 为本地优先个人智能体（Python core + Vue web），其 provider 管理与 memory 子系统为本方案的设计参照；"
     "本项目以自有代码实现，不复制 slothy 源码，保留 MIT 归属声明。")

h("一、背景与现状差距", 1)
table(["能力", "slothy 参照", "本项目现状", "差距"], [
    ["模型连接", "多服务商预设+自定义连接；DPAPI 加密；逐模型测活；/models 发现", "单模型配置（keyring WinVault）；连接测试仅单模型", "多服务商、模型列表管理、发现与逐模型测活"],
    ["聊天模型切换", "输入条内嵌 ModelPicker：按服务商分组+auto+推理强度滑块", "输入条下拉仅「本地规则/已配置模型」", "分组选择器、按会话保存、与多服务商联动"],
    ["记忆", "workspace_memories：唯一活跃槽/保护/取代链/审计/FTS5；对话自动学习+待确认", "Profile 事实+Preferences 结构化字段，版本化但不可自由编辑笔记", "记忆存储层、自由笔记、保护/取代/审计、自动学习待确认"],
    ["记忆 UI", "MemoryPage 列表/新建/编辑/删除+设置", "档案面板表单", "独立记忆页、待核对队列、审计查看"],
])

h("二、总体设计", 1)
para("1. 混合记忆模型：档案字段与偏好作为「类型化记忆槽」（fact/preference），规则引擎继续消费其结构化投影；"
     "另支持自由笔记（note）记忆，仅注入模型上下文与检索，不参与资格校验。")
para("2. 记忆生效哲学延续本项目 OCR 确认原则：模型提取的候选记忆进入「待核对」队列，本人确认后才生效；"
     "protected 槽不被自动学习覆盖；同槽新值以取代链（superseded_by）保留历史。")
para("3. 多服务商模型连接：预设（DeepSeek/OpenAI/Anthropic/Kimi/Qwen/MiMo）+ 自定义；密钥延续 keyring Windows 凭据存储"
     "（与 slothy DPAPI 同属 OS 级保护）；catalog 展开为 provider/model 供聊天选择。")
para("4. 聊天选择器：分组列表 + 「本地规则」兜底；选择按会话保存；推理强度滑块列入二期。")
para("5. 隐私边界：记忆与笔记送模型前脱敏（身份证/考生号/联系方式剔除）；密钥不出现在日志、导出与记忆内容；"
     "记忆页默认展示掩码来源，审计仅记录事件不记录密钥。")

h("三、数据模型与迁移", 1)
h("3.1 hebei_providers", 2)
table(["字段", "类型/约束", "说明"], [
    ["id", "TEXT PK，^[a-z][a-z0-9-]{0,47}$", "服务商记录 ID"],
    ["name", "TEXT 1..80", "显示名"],
    ["template", "TEXT NULL", "预设 ID 或 NULL（自定义）"],
    ["protocol", "TEXT openai|anthropic", "协议"],
    ["base_url", "TEXT，拒绝 userinfo/query/fragment", "API 根地址"],
    ["models_json", "TEXT JSON [{id,name,context_window}]", "模型条目，ID 唯一，≤200"],
    ["enabled", "INTEGER 0/1", "启用开关"],
    ["created_at/updated_at", "TEXT ISO", "时间戳"],
])
para("密钥不入库：keyring service=admissions-hebei-provider、user=<provider id>；公开视图仅 has_api_key 与掩码。")
h("3.2 hebei_memories", 2)
table(["字段", "类型/约束", "说明"], [
    ["id", "TEXT PK", "记忆 ID"],
    ["profile_id", "TEXT NOT NULL", "所属考生档案（scope）"],
    ["kind", "TEXT fact|preference|note", "维度"],
    ["memory_key", "TEXT NULL", "类型化槽键；note 为 NULL"],
    ["label", "TEXT", "显示名"],
    ["value_json", "TEXT JSON", "值（标量/列表/对象）"],
    ["source", "TEXT 考生确认|OCR|对话录入|模型提取", "来源"],
    ["confirmed", "INTEGER 0/1", "本人确认"],
    ["protected", "INTEGER 0/1", "保护：自动学习不覆盖"],
    ["status", "TEXT active|pending|superseded|deleted", "状态"],
    ["superseded_by", "TEXT NULL", "取代链"],
    ["created_at/updated_at", "TEXT ISO", "时间戳"],
])
para("唯一活跃槽：UNIQUE(profile_id, memory_key) WHERE status='active' AND memory_key IS NOT NULL。"
     "审计表 hebei_memory_audit(id, profile_id, memory_id, event, actor(用户|模型|系统), reason, created_at)。"
     "检索：SQLite FTS5（label+值文本），与 slothy memory_search 同思路。")
h("3.3 记忆槽 ↔ 档案字段映射（投影）", 2)
table(["memory_key", "对应 Profile/Preferences 字段", "值类型"], [
    ["fact.first_subject", "first_subject", "物理|历史"],
    ["fact.electives", "electives", "列表≤2"],
    ["fact.score / fact.rank", "score / rank（Fact）", "{value,source,confirmed}"],
    ["fact.subject_scores.<科目>", "subject_scores[科目]", "Fact"],
    ["fact.language / fact.health / fact.qualifications", "language / health / qualifications", "Fact/列表"],
    ["preference.hard.<i> / preference.soft.<i>", "preferences.hard[i] / soft[i]", "Constraint"],
    ["preference.tuition_cap / tuition_basis", "preferences.tuition_cap / tuition_basis", "int/每年|总预算"],
    ["preference.risk_mix", "preferences.risk_mix", "{冲,稳,保,垫}"],
    ["preference.interests / preference.career", "preferences.interests / career", "列表/字符串"],
    ["note.*（memory_key=NULL）", "不参与投影", "自由文本"],
])
para("迁移：现有 Profile/Preferences 一次性写入对应活跃槽（source 保留原来源、confirmed 保留），Profile 版本号继续作为乐观锁；"
     "档案面板与记忆页编辑同一槽，双入口一致。规则引擎读取投影，接口与校验不变。")

h("四、API 契约（新增/变更）", 1)
table(["端点", "方法", "说明"], [
    ["/api/hebei/providers", "GET", "列表（公开视图）+ templates + setup_required"],
    ["/api/hebei/providers", "POST", "新建（ProviderInput 校验；密钥入 keyring）"],
    ["/api/hebei/providers/{id}", "PUT/DELETE", "更新（可复用已存密钥）/删除（含密钥清理）"],
    ["/api/hebei/providers/{id}/discover", "POST", "GET base+/models（anthropic 用 x-api-key）拉取模型≤200"],
    ["/api/hebei/providers/{id}/test", "POST", "{model_ids} 逐模型小请求测活，并发 3，保留部分成功与耗时"],
    ["/api/hebei/models", "GET", "catalog：local + 启用服务商展开 provider/model"],
    ["/api/hebei/memories", "GET", "按 profile 分组列表（含 pending 队列、protected、来源）"],
    ["/api/hebei/memories", "POST", "新建（类型化槽或 note；同槽活跃冲突→取代或 409 预览）"],
    ["/api/hebei/memories/{id}", "PUT/DELETE", "编辑（值/label/protected）/删除（二次确认由前端承担，审计留痕）"],
    ["/api/hebei/memories/{id}/confirm", "POST", "待核对→active+confirmed；reject 同端点 action=reject"],
    ["/api/hebei/memories/settings", "GET/PUT", "memory_learning_enabled 等开关"],
    ["/api/hebei/chat", "POST", "新增 model_id（local 或 provider/model）；响应新增 memory_trace{used_memory_ids,response_source}"],
])
para("错误与版本冲突沿用现有约定（409/422/404，{detail}）。记忆编辑触发档案版本 bump，旧审核按现有绑定失效。")

h("五、前端设计", 1)
para("1. ModelPicker（聊天胶囊内）：触发按钮显示当前模型名+服务商；弹层按服务商分组、「本地规则」置顶、选中勾标；"
     "Esc/外部点击关闭、焦点回触发；选择按会话（profile+conversation）保存；禁用态随 busy。二期再加推理强度滑块面板。")
para("2. 模型设置弹窗重构为「服务商」管理：列表卡片（名称/地址/模型数/启用开关/测活/编辑/删除）+ 新建/编辑表单"
     "（预设选择、协议、base_url、Key 密码框掩码、模型条目增删与 discover 填充、逐模型测活结果就近显示）。")
para("3. 侧栏新增「记忆」整行入口（Brain 图标，位于考生档案与候选查询之间）：记忆页分四组——事实/偏好/笔记/待核对；"
     "行显示 label+值摘要+来源徽标+protected 开关+编辑/删除；新建对话框（kind、槽键或自由笔记、按类型值输入）；"
     "待核对组提供确认/拒绝；审计抽屉按记忆查看事件链。")
para("4. 档案面板保留现有表单（写入同一记忆槽），OCR 待核确认流程不变；记忆页与档案页双向一致。")
para("5. 样式隔离：新增 memory.css/picker 局部类，沿用 shell.css 变量与蓝白主题；不覆盖全局元素；聊天回归基线不变。")

h("六、自动学习（提取+待确认）", 1)
para("开关开启且配置了模型时，模型回复后追加一次提取调用：输入=脱敏后的本轮用户原话+助手回复摘要+现有活跃槽键列表；"
     "输出 JSON 候选 [{kind,memory_key,label,value,reason}]。去重：同键同值跳过；同键异值生成 pending 取代候选；"
     "protected 槽跳过；note 候选需 reason。候选落 pending 队列并在侧栏/记忆页显示计数徽标；本人确认后生效并写审计。"
     "提取失败静默降级（不影响主回复），日志不记密钥与敏感原文。")

h("七、实施顺序与验收", 1)
table(["阶段", "交付", "完成标准"], [
    ["1 模型连接", "providers 存储/CRUD/discover/test + 设置弹窗重构 + ModelPicker", "预设与自定义均可建连；逐模型测活部分成功可见；聊天按会话切换模型并生效；keyring 掩码正确"],
    ["2 记忆存储与 UI", "hebei_memories+审计+迁移+记忆页手动 CRUD+投影", "档案↔记忆双入口一致；同槽唯一活跃；保护/取代/删除留痕；96 条与审核回归通过"],
    ["3 自动学习", "提取+待核对队列+确认/拒绝+memory_trace", "候选不自动生效；确认后可编辑/撤销；关闭开关后无提取调用；脱敏抽检通过"],
    ["4 集成验收", "全量回归+实窗截图+文档更新", "unittest/桌面测试/e2e 全绿；导出与模拟填报回归不变；记忆页与选择器截图归档"],
])
para("必测用例：同槽并发编辑冲突 409；protected 槽不被学习覆盖；取代链可追溯；pending 拒绝后不留活跃槽；"
     "provider 删除清理 keyring；discover 401/403 友好报错；test 部分成功保留；picker 键盘可达与焦点恢复；"
     "记忆注记脱敏后送模型；档案版本 bump 使旧审核失效。")

h("八、风险与边界", 1)
para("1. 许可：slothy 为 MIT，本方案仅参照设计、自有实现，文档与代码注释保留归属；本项目原创 MIT、pilotdeck 目录 AGPL 不变。")
para("2. 隐私：记忆/笔记含个人事实，送模型前脱敏且可关闭学习；导出默认匿名讨论稿规则不变；密钥仅 OS 凭据存储。")
para("3. 兼容：记忆投影不改变规则引擎输入契约；旧档案数据一次性迁移可回滚（迁移前备份 SQLite）。")
para("4. 二期边界：推理强度滑块、记忆图链接/概念别名、FTS 语义扩展列入二期，不在本次验收范围。")

doc.save(r"G:\agent_stu\projects\06_mcp_playwright_agent\docs\冀遇志愿助手记忆与模型管理实施方案.docx")
print("docx saved")
