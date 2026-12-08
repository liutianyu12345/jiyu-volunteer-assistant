// 记忆页：四组（事实/偏好/笔记/待核对）+ 新建/编辑对话框 + 审计抽屉 + 自动学习开关。
// 类型化槽与档案面板双向一致（同一 memory_key 投影）；笔记仅注入模型上下文，不参与资格校验。
// 行：label + 值摘要 + 来源徽标 + protected 开关 + 编辑/删除（window.confirm 二次确认）；
// 待核对行提供 确认/拒绝（confirm 端点 action=confirm|reject）；审计按记忆查看事件链。
import { useEffect, useState } from "react";
import { client } from "./api.js";
import { Drawer, Empty, fmtTime } from "./shared.jsx";
import "./memory.css";

const SUBJECTS = ["语文", "数学", "外语", "物理", "历史", "思想政治", "地理", "化学", "生物"];
const ELECTIVES = ["化学", "生物", "思想政治", "地理"];
const TIERS = ["冲", "稳", "保", "垫"];
const KIND_LABEL = { fact: "事实", preference: "偏好", note: "笔记" };

// 记忆槽 ↔ 档案字段映射（实施方案 3.3）。dynamic：subject=按科目展开，index=按序号展开。
const SLOTS = [
  { key: "fact.first_subject", kind: "fact", label: "首选科目", type: "enum", options: ["物理", "历史"] },
  { key: "fact.electives", kind: "fact", label: "再选科目", type: "electives" },
  { key: "fact.score", kind: "fact", label: "总分", type: "fact-number" },
  { key: "fact.rank", kind: "fact", label: "位次", type: "fact-number" },
  { key: "fact.subject_scores", kind: "fact", label: "单科成绩", type: "fact-number", dynamic: "subject" },
  { key: "fact.language", kind: "fact", label: "外语语种", type: "fact-text" },
  { key: "fact.health", kind: "fact", label: "体检结论", type: "list" },
  { key: "fact.qualifications", kind: "fact", label: "资格信息", type: "list" },
  { key: "preference.hard", kind: "preference", label: "硬条件", type: "constraint", dynamic: "index" },
  { key: "preference.soft", kind: "preference", label: "软偏好", type: "constraint", dynamic: "index" },
  { key: "preference.tuition_cap", kind: "preference", label: "学费上限", type: "int" },
  { key: "preference.tuition_basis", kind: "preference", label: "学费口径", type: "enum", options: ["每年", "总预算"] },
  { key: "preference.risk_mix", kind: "preference", label: "风险比例", type: "risk" },
  { key: "preference.interests", kind: "preference", label: "兴趣方向", type: "list" },
  { key: "preference.career", kind: "preference", label: "就业倾向", type: "text" },
];

function slotOf(memoryKey) {
  if (!memoryKey) return null;
  return SLOTS.find(slot => slot.key === memoryKey)
    || SLOTS.find(slot => slot.dynamic && memoryKey.startsWith(slot.key + "."))
    || null;
}
function splitList(text) {
  return [...new Set(String(text).split(/[、,，]/).map(item => item.trim()).filter(Boolean))];
}

// 值摘要：Fact 取 value；约束显示 字段·操作·值；风险比例显示百分比；列表顿号连接。
function summarize(value) {
  if (value == null) return "—";
  if (typeof value === "string") return value;
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) return value.map(item => typeof item === "object" ? summarize(item) : String(item)).join("、") || "—";
  if (typeof value === "object") {
    if ("value" in value) return String(value.value ?? "—");
    if ("field" in value || "op" in value) {
      const inner = Array.isArray(value.value) ? value.value.join("、") : String(value.value ?? "");
      return [value.label || value.field, value.op, inner].filter(Boolean).join(" · ");
    }
    if (TIERS.some(tier => tier in value)) return TIERS.map(tier => `${tier} ${Math.round((value[tier] || 0) * 100)}%`).join(" ");
    return JSON.stringify(value);
  }
  return String(value);
}

const SRC_CLASS = { 考生确认: "src-ok", OCR: "state-active", 对话录入: "state-active", 模型提取: "src-pending" };

function blankDialog() {
  return {
    mode: "create", memory: null, kind: "fact", slotKey: "fact.first_subject",
    subject: "语文", index: 0, label: "", text: "", electives: [],
    risk: { 冲: 20, 稳: 35, 保: 30, 垫: 15 },
    constraint: { label: "", field: "", op: "", value: "" },
    protected: false,
  };
}

// 编辑回填：按槽类型把记忆值展开为编辑字段。
function dialogOf(memory) {
  const dialog = { ...blankDialog(), mode: "edit", memory, kind: memory.kind, label: memory.label || "", protected: Boolean(memory.protected) };
  if (memory.kind === "note") { dialog.text = typeof memory.value === "string" ? memory.value : summarize(memory.value); return dialog; }
  const slot = slotOf(memory.memory_key);
  if (!slot) { dialog.text = summarize(memory.value); return dialog; }
  dialog.slotKey = slot.key;
  if (slot.dynamic === "subject") dialog.subject = memory.memory_key.slice(slot.key.length + 1) || "语文";
  if (slot.dynamic === "index") dialog.index = Number(memory.memory_key.slice(slot.key.length + 1)) || 0;
  const value = memory.value;
  switch (slot.type) {
    case "fact-number": case "fact-text": dialog.text = value?.value ?? ""; break;
    case "electives": dialog.electives = Array.isArray(value) ? [...value] : []; break;
    case "list": dialog.text = Array.isArray(value) ? value.join("、") : String(value ?? ""); break;
    case "risk":
      dialog.risk = Object.fromEntries(TIERS.map(tier => [tier, Math.round((value?.[tier] || 0) * 100)]));
      break;
    case "constraint":
      dialog.constraint = {
        label: value?.label || "", field: value?.field || "", op: value?.op || "",
        value: Array.isArray(value?.value) ? value.value.join("、") : String(value?.value ?? ""),
      };
      break;
    default: dialog.text = value == null ? "" : String(value);
  }
  return dialog;
}

// 编辑字段 → 记忆值（按类型）。
function buildValue(dialog, slot) {
  if (dialog.kind === "note" || !slot) return dialog.text.trim();
  switch (slot.type) {
    case "enum": case "text": return dialog.text.trim();
    case "int": return Number(dialog.text);
    case "fact-number": return { value: Number(dialog.text), source: "考生确认", confirmed: true };
    case "fact-text": return { value: dialog.text.trim(), source: "考生确认", confirmed: true };
    case "electives": return [...dialog.electives];
    case "list": return splitList(dialog.text);
    case "risk": return Object.fromEntries(TIERS.map(tier => [tier, (Number(dialog.risk[tier]) || 0) / 100]));
    case "constraint": {
      const raw = dialog.constraint.value.trim();
      const value = /[、,，]/.test(raw) ? splitList(raw) : raw;
      return { label: dialog.constraint.label.trim(), field: dialog.constraint.field.trim(), op: dialog.constraint.op.trim(), value };
    }
    default: return dialog.text.trim();
  }
}

export function MemoryPage({ profile, memories, loading, error, onRetry, onChanged, notify }) {
  const [dialog, setDialog] = useState(null);
  const [dialogError, setDialogError] = useState("");
  const [audit, setAudit] = useState(null);
  const [busy, setBusy] = useState(false);
  const [settings, setSettings] = useState(null);
  const [settingsError, setSettingsError] = useState("");

  useEffect(() => { setDialog(null); setAudit(null); }, [profile?.id]);
  function loadSettings() {
    setSettingsError("");
    client.memorySettings().then(setSettings).catch(err => setSettingsError(err.message || "读取失败"));
  }
  useEffect(() => { loadSettings(); }, []);

  const active = memories.filter(item => item.status === "active");
  const pending = memories.filter(item => item.status === "pending");
  const groups = [
    { id: "fact", title: "事实", items: active.filter(item => item.kind === "fact"), empty: "暂无事实记忆，可在档案面板补充或新建。" },
    { id: "preference", title: "偏好", items: active.filter(item => item.kind === "preference"), empty: "暂无偏好记忆。" },
    { id: "note", title: "笔记", items: active.filter(item => item.kind === "note"), empty: "暂无笔记。笔记仅注入模型上下文，不参与资格校验。" },
    { id: "pending", title: "待核对", items: pending, empty: "暂无待核对候选；开启自动学习后，模型提取的候选会出现在这里。" },
  ];

  const slot = dialog && dialog.kind !== "note" ? SLOTS.find(item => item.key === dialog.slotKey) : null;
  const set = (key, value) => setDialog(current => ({ ...current, [key]: value }));

  function openCreate() { setDialog(blankDialog()); setDialogError(""); }
  function openEdit(memory) { setDialog(dialogOf(memory)); setDialogError(""); }
  function closeDialog() { setDialog(null); setDialogError(""); }

  function changeKind(kind) {
    const first = SLOTS.find(item => item.kind === kind);
    setDialog(current => ({ ...current, kind, slotKey: first?.key || "", text: "", electives: [] }));
  }

  async function afterMutation(message) {
    await onChanged();
    notify(message, false);
  }

  async function submitDialog(event) {
    event.preventDefault();
    if (!dialog || busy) return;
    const currentSlot = dialog.kind === "note" ? null : SLOTS.find(item => item.key === dialog.slotKey);
    if (dialog.kind !== "note" && !currentSlot) { setDialogError("请选择记忆槽。"); return; }
    if (dialog.kind === "note" && !dialog.text.trim()) { setDialogError("请填写笔记内容。"); return; }
    if (currentSlot) {
      if (["enum", "text", "fact-number", "fact-text", "int"].includes(currentSlot.type) && String(dialog.text).trim() === "") {
        setDialogError("请填写值。"); return;
      }
      if (["fact-number", "int"].includes(currentSlot.type) && !Number.isFinite(Number(dialog.text))) {
        setDialogError("值须为数字。"); return;
      }
      if (currentSlot.type === "electives" && dialog.electives.length !== 2) {
        setDialogError("请选择两门再选科目。"); return;
      }
      if (currentSlot.type === "risk" && TIERS.reduce((sum, tier) => sum + (Number(dialog.risk[tier]) || 0), 0) !== 100) {
        setDialogError("风险比例合计须为 100%。"); return;
      }
      if (currentSlot.type === "constraint" && (!dialog.constraint.field.trim() || !dialog.constraint.op.trim())) {
        setDialogError("请填写约束的字段与操作。"); return;
      }
    }
    let memoryKey = null;
    if (currentSlot) {
      memoryKey = currentSlot.dynamic === "subject" ? currentSlot.key + "." + dialog.subject
        : currentSlot.dynamic === "index" ? currentSlot.key + "." + dialog.index
        : currentSlot.key;
    }
    const defaultLabel = currentSlot
      ? currentSlot.label + (currentSlot.dynamic === "subject" ? "·" + dialog.subject : currentSlot.dynamic === "index" ? " " + (dialog.index + 1) : "")
      : "笔记";
    const label = dialog.label.trim() || defaultLabel;
    const value = buildValue(dialog, currentSlot);
    setBusy(true); setDialogError("");
    try {
      if (dialog.mode === "edit") {
        await client.updateMemory(dialog.memory.id, { label, value, protected: dialog.protected });
        closeDialog();
        await afterMutation("记忆已更新。");
      } else {
        const input = {
          profile_id: profile.id, kind: dialog.kind, memory_key: memoryKey, label, value,
          protected: dialog.protected, source: "考生确认", confirmed: true,
        };
        try {
          await client.createMemory(input);
        } catch (conflict) {
          // 同槽活跃冲突 409：预览确认后携 confirm:true 走取代链。
          if (conflict.status === 409 && conflict.payload?.needs_confirmation) {
            const summary = conflict.payload.summary || conflict.message;
            if (!window.confirm(summary + "\n确认取代现有记忆？")) return;
            await client.createMemory({ ...input, confirm: true });
          } else throw conflict;
        }
        closeDialog();
        await afterMutation("记忆已创建。");
      }
    } catch (err) {
      setDialogError(err.message);
      notify(err.message, true);
    } finally { setBusy(false); }
  }

  async function toggleProtected(memory) {
    setBusy(true);
    try {
      await client.updateMemory(memory.id, { protected: !memory.protected });
      await afterMutation(memory.protected ? "已取消保护。" : "已保护：自动学习不再覆盖该槽。");
    } catch (err) { notify(err.message, true); }
    finally { setBusy(false); }
  }

  async function remove(memory) {
    if (!window.confirm(`确认删除记忆「${memory.label}」？此操作不可撤销。`)) return;
    setBusy(true);
    try {
      await client.deleteMemory(memory.id);
      await afterMutation("记忆已删除。");
    } catch (err) { notify(err.message, true); }
    finally { setBusy(false); }
  }

  async function confirmPending(memory, action) {
    setBusy(true);
    try {
      await client.confirmMemory(memory.id, action);
      await afterMutation(action === "confirm" ? "已确认生效。" : "已拒绝该候选。");
    } catch (err) { notify(err.message, true); }
    finally { setBusy(false); }
  }

  function openAudit(memory) {
    const current = { memory, events: [], loading: true, error: "" };
    setAudit(current);
    client.memoryAudit(memory.id).then(data => {
      setAudit(value => value?.memory.id === memory.id
        ? { ...value, events: data?.events || data?.audit || [], loading: false } : value);
    }).catch(err => {
      setAudit(value => value?.memory.id === memory.id ? { ...value, error: err.message, loading: false } : value);
    });
  }
  function retryAudit() { if (audit?.memory) openAudit(audit.memory); }

  async function toggleLearning(enabled) {
    const previous = settings;
    setSettings(current => ({ ...current, memory_learning_enabled: enabled }));
    try {
      const data = await client.saveMemorySettings({ ...(settings || {}), memory_learning_enabled: enabled });
      setSettings(data);
      notify(enabled ? "已开启自动学习：模型提取的候选进入待核对，确认后生效。" : "已关闭自动学习。", false);
    } catch (err) {
      setSettings(previous);
      notify(err.message, true);
    }
  }

  function valueEditor() {
    if (!dialog) return null;
    if (dialog.kind === "note") {
      return <label className="shell-field">笔记内容
        <textarea className="mem-note-input" rows={5} maxLength={2000} value={dialog.text} disabled={busy}
          placeholder="自由笔记：仅注入模型上下文与检索，不参与资格校验"
          onChange={event => set("text", event.target.value)} />
      </label>;
    }
    if (!slot) return null;
    switch (slot.type) {
      case "enum":
        return <label className="shell-field">值
          <select value={dialog.text} disabled={busy} aria-label="值" onChange={event => set("text", event.target.value)}>
            <option value="">请选择</option>
            {slot.options.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>;
      case "electives":
        return <fieldset className="mem-electives"><legend>再选科目（选 2 门）</legend>
          {ELECTIVES.map(item => <label key={item} className="check-label">
            <input type="checkbox" checked={dialog.electives.includes(item)} disabled={busy}
              onChange={event => {
                const next = event.target.checked
                  ? [...dialog.electives, item].slice(0, 2)
                  : dialog.electives.filter(entry => entry !== item);
                set("electives", next);
              }} />{item}
          </label>)}
        </fieldset>;
      case "fact-number": case "int":
        return <label className="shell-field">值（数字）
          <input type="number" value={dialog.text} disabled={busy} aria-label="值"
            onChange={event => set("text", event.target.value)} />
        </label>;
      case "risk":
        return <fieldset className="mem-risk"><legend>风险比例（%，合计 100）</legend>
          <div className="mem-risk-inputs">
            {TIERS.map(tier => <label key={tier} className="shell-field">{tier}
              <input type="number" min={0} max={100} value={dialog.risk[tier]} disabled={busy}
                aria-label={"风险比例 " + tier}
                onChange={event => set("risk", { ...dialog.risk, [tier]: Math.max(0, Math.min(100, Number(event.target.value) || 0)) })} />
            </label>)}
          </div>
        </fieldset>;
      case "constraint":
        return <fieldset className="mem-constraint"><legend>约束（字段 · 操作 · 值）</legend>
          <label className="shell-field">显示名
            <input value={dialog.constraint.label} maxLength={60} disabled={busy}
              onChange={event => set("constraint", { ...dialog.constraint, label: event.target.value })} />
          </label>
          <label className="shell-field">字段
            <input value={dialog.constraint.field} maxLength={60} disabled={busy} placeholder="如 tuition"
              onChange={event => set("constraint", { ...dialog.constraint, field: event.target.value })} />
          </label>
          <label className="shell-field">操作
            <input value={dialog.constraint.op} maxLength={20} disabled={busy} placeholder="如 ≤"
              onChange={event => set("constraint", { ...dialog.constraint, op: event.target.value })} />
          </label>
          <label className="shell-field">值（多值用顿号分隔）
            <input value={dialog.constraint.value} maxLength={200} disabled={busy}
              onChange={event => set("constraint", { ...dialog.constraint, value: event.target.value })} />
          </label>
        </fieldset>;
      case "list":
        return <label className="shell-field">值（多值用顿号分隔）
          <input value={dialog.text} maxLength={400} disabled={busy} placeholder="如 色弱、色盲"
            onChange={event => set("text", event.target.value)} />
        </label>;
      default:
        return <label className="shell-field">值
          <input value={dialog.text} maxLength={200} disabled={busy} aria-label="值"
            onChange={event => set("text", event.target.value)} />
        </label>;
    }
  }

  return <div className="panel-view mem-page" aria-label="记忆">
    <header className="panel-header">
      <div><h3>记忆</h3>
        <p className="muted">档案 {profile.label} · 事实/偏好与档案面板双向一致；待核对候选须本人确认后生效。</p></div>
      <button className="primary" type="button" disabled={loading || busy} onClick={openCreate}>新建记忆</button>
    </header>

    {loading && <div className="shell-loading" role="status">正在读取记忆…</div>}
    {error && <div className="shell-retry" role="alert">
      <span>读取记忆失败：{error}</span>
      <button type="button" onClick={onRetry}>重试</button>
    </div>}

    {!loading && !error && groups.map(group => <section key={group.id} className="shell-card mem-group" aria-label={group.title}>
      <header className="shell-card-header">
        <h3>{group.title}</h3>
        {group.id === "pending" && pending.length > 0 &&
          <span className="side-count mem-pending-count" aria-label={"待核对 " + pending.length + " 条"}>{pending.length}</span>}
      </header>
      {!group.items.length && <Empty>{group.empty}</Empty>}
      {group.items.length > 0 && <ul className="mem-list">
        {group.items.map(memory => <li key={memory.id} className="mem-row">
          <span className="mem-label">{memory.label}</span>
          <span className="mem-value" title={summarize(memory.value)}>{summarize(memory.value)}</span>
          <span className={"badge mem-src " + (SRC_CLASS[memory.source] || "state-active")}>{memory.source}</span>
          {memory.status === "pending" ? <>
            <button type="button" disabled={busy} onClick={() => confirmPending(memory, "confirm")}>确认</button>
            <button type="button" disabled={busy} onClick={() => confirmPending(memory, "reject")}>拒绝</button>
          </> : <>
            <label className="check-label mem-protect">
              <input type="checkbox" checked={Boolean(memory.protected)} disabled={busy}
                aria-label={"保护记忆 " + memory.label} onChange={() => toggleProtected(memory)} />保护
            </label>
            <button type="button" disabled={busy} onClick={() => openEdit(memory)}>编辑</button>
            <button type="button" className="danger" disabled={busy} onClick={() => remove(memory)}>删除</button>
          </>}
          <button type="button" className="quiet" disabled={busy} onClick={() => openAudit(memory)}>审计</button>
        </li>)}
      </ul>}
    </section>)}

    <section className="shell-card mem-settings" aria-label="记忆设置">
      <header className="shell-card-header"><h3>记忆设置</h3></header>
      {settingsError && <div className="shell-retry" role="alert">
        <span>读取记忆设置失败：{settingsError}</span>
        <button type="button" onClick={loadSettings}>重试</button>
      </div>}
      {settings && <label className="check-label">
        <input type="checkbox" checked={Boolean(settings.memory_learning_enabled)} disabled={busy}
          onChange={event => toggleLearning(event.target.checked)} />
        自动学习（模型提取候选进入待核对，本人确认后生效；protected 槽不覆盖）
      </label>}
      <p className="muted">记忆与笔记送模型前脱敏（身份证/考生号/联系方式剔除）；密钥不会出现在记忆内容中。</p>
    </section>

    <Drawer opened={Boolean(dialog)} onClose={closeDialog}
      title={dialog?.mode === "edit" ? "编辑记忆" : "新建记忆"} labelId="mem-dialog-title"
      subtitle={dialog?.kind === "note" ? "自由笔记：仅注入模型上下文，不参与资格校验" : "类型化槽：与档案面板同一字段，编辑会同步档案版本"}>
      {dialog && <form className="mem-dialog-form" onSubmit={submitDialog}>
        {dialog.mode === "create" ? <label className="shell-field">维度
          <select value={dialog.kind} disabled={busy} aria-label="维度" onChange={event => changeKind(event.target.value)}>
            <option value="fact">事实</option>
            <option value="preference">偏好</option>
            <option value="note">笔记</option>
          </select>
        </label> : <p className="muted">维度：{KIND_LABEL[dialog.kind] || dialog.kind}</p>}
        {dialog.kind !== "note" && <>
          <label className="shell-field">记忆槽
            <select value={dialog.slotKey} disabled={busy || dialog.mode === "edit"} aria-label="记忆槽"
              onChange={event => set("slotKey", event.target.value)}>
              {SLOTS.filter(item => item.kind === dialog.kind).map(item =>
                <option key={item.key} value={item.key}>{item.label}（{item.key}）</option>)}
            </select>
          </label>
          {slot?.dynamic === "subject" && <label className="shell-field">科目
            <select value={dialog.subject} disabled={busy || dialog.mode === "edit"} aria-label="科目"
              onChange={event => set("subject", event.target.value)}>
              {SUBJECTS.map(item => <option key={item} value={item}>{item}</option>)}
            </select>
          </label>}
          {slot?.dynamic === "index" && <label className="shell-field">序号（从 0 起）
            <input type="number" min={0} max={99} value={dialog.index} disabled={busy || dialog.mode === "edit"}
              aria-label="序号" onChange={event => set("index", Math.max(0, Number(event.target.value) || 0))} />
          </label>}
        </>}
        <label className="shell-field">显示名
          <input value={dialog.label} maxLength={80} disabled={busy} placeholder="留空使用槽默认名"
            onChange={event => set("label", event.target.value)} />
        </label>
        {valueEditor()}
        <label className="check-label">
          <input type="checkbox" checked={dialog.protected} disabled={busy}
            onChange={event => set("protected", event.target.checked)} />
          保护（自动学习不覆盖该槽）
        </label>
        {dialogError && <div className="shell-retry" role="alert"><span>{dialogError}</span></div>}
        <div className="model-actions">
          <button className="primary" type="submit" disabled={busy}>{busy ? "处理中…" : "保存"}</button>
          <button type="button" disabled={busy} onClick={closeDialog}>取消</button>
        </div>
      </form>}
    </Drawer>

    <Drawer opened={Boolean(audit)} onClose={() => setAudit(null)} title="记忆审计" labelId="mem-audit-title"
      subtitle={audit?.memory ? audit.memory.label + " · 事件链（不记录密钥）" : ""}>
      {audit?.loading && <div className="shell-loading" role="status">正在读取审计…</div>}
      {audit?.error && <div className="shell-retry" role="alert">
        <span>读取审计失败：{audit.error}</span>
        <button type="button" onClick={retryAudit}>重试</button>
      </div>}
      {audit && !audit.loading && !audit.error && <>
        {!audit.events.length && <Empty>暂无审计事件。</Empty>}
        <ul className="mem-audit-list">
          {audit.events.map(event => <li key={event.id} className="mem-audit-item">
            <span className="badge mem-audit-event">{event.event}</span>
            <span className="mem-audit-actor">{event.actor}</span>
            {event.reason && <span className="muted">{event.reason}</span>}
            <time className="muted" dateTime={event.created_at}>{fmtTime(event.created_at)}</time>
          </li>)}
        </ul>
      </>}
    </Drawer>
  </div>;
}