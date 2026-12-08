import { BookOpen, Brain, ChevronUp, ClipboardList, Compass, GraduationCap, PanelLeft, Plus, Settings, SquarePen, Trash2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { catalogModels, client, memoryList, needsOverwrite } from "./api.js";
import { Composer, Conversation, SuggestionRows, TypewriterHeading } from "./Chat.jsx";
import wordmarkUrl from "./assets/jiyu-wordmark.png";
import emblemUrl from "./assets/jiyu-emblem.png";
import { Candidates } from "./Candidates.jsx";
import { MemoryPage } from "./MemoryPage.jsx";
import { ModelSettings } from "./ModelSettings.jsx";
import { PlanPanel } from "./PlanPanel.jsx";
import { ProfilePanel } from "./ProfilePanel.jsx";
import { ReviewPanel } from "./ReviewPanel.jsx";
import { Snapshot } from "./Snapshot.jsx";
import { Workbench } from "./Workbench.jsx";

const profileKey = "hebei-pilotdeck-profile";
const planKey = "hebei-pilotdeck-plan";
const conversationKey = "hebei-pilotdeck-chat";
const keyOf = (role, text, cards, memoryTrace) => ({ id: crypto.randomUUID(), role, text, cards: cards || [], memoryTrace: memoryTrace || null });
const modelKeyOf = profileId => "hebei-model:" + profileId;
function savedModelId(profileId) {
  try { return sessionStorage.getItem(modelKeyOf(profileId)) || "local"; } catch { return "local"; }
}

function versionOf(plan) {
  if (!plan) return null;
  return plan.versions.find(item => item.version === plan.current_version) || plan.versions[plan.versions.length - 1];
}
function savedConversation(id) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(conversationKey));
    return saved?.id === id && Array.isArray(saved.turns) ? saved : null;
  } catch { return null; }
}

const VIEWS = [
  { id: "chat", label: "对话", icon: Compass },
  { id: "profile", label: "考生档案", icon: BookOpen },
  { id: "memory", label: "记忆", icon: Brain },
  { id: "candidates", label: "候选查询", icon: ClipboardList },
  { id: "plan", label: "方案长表", icon: SquarePen },
  { id: "review", label: "审核清单", icon: ClipboardList },
  { id: "snapshot", label: "数据快照", icon: BookOpen },
];
const BUSINESS_VIEWS = VIEWS.filter(item => item.id !== "chat");

function bandOf(width) {
  return width >= 1024 ? "wide" : width >= 641 ? "mid" : "narrow";
}

// 侧栏底部档案入口：菜单向上展开，长名称截断但 title 保留全名。
function SideProfile({ profiles, profile, busy, onSelect, onCreate, onDelete, rail }) {
  const [open, setOpen] = useState(false);
  const [label, setLabel] = useState("");
  const rootRef = useRef(null);
  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) { if (event.key === "Escape") setOpen(false); }
    function onClick(event) { if (!rootRef.current?.contains(event.target)) setOpen(false); }
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onClick);
    return () => { document.removeEventListener("keydown", onKey); document.removeEventListener("mousedown", onClick); };
  }, [open]);
  return <div className="side-profile" ref={rootRef}>
    <button type="button" className="side-row" aria-haspopup="menu" aria-expanded={open}
      aria-label={"当前档案：" + (profile?.label || "未选择")} title={profile?.label || ""}
      onClick={() => setOpen(value => !value)}>
      <GraduationCap size={17} aria-hidden="true" />
      <span className="side-label side-profile-name">{profile?.label || "选择档案"}</span>
      {!rail && <ChevronUp size={14} aria-hidden="true" style={{ marginLeft: "auto" }} />}
    </button>
    {open && <div className="side-profile-menu" role="menu" aria-label="档案切换">
      <ul>
        {profiles.map(item => <li key={item.id}>
          <button type="button" role="menuitem" className={item.id === profile?.id ? "active" : ""}
            title={item.label} onClick={() => { setOpen(false); onSelect(item.id); }}>
            <span className="side-profile-name">{item.label}</span>
            <span className="muted">版本{item.version}</span>
          </button>
        </li>)}
        {!profiles.length && <li className="muted" style={{ padding: "6px 9px" }}>暂无档案</li>}
      </ul>
      <form className="side-profile-create" onSubmit={event => {
        event.preventDefault();
        const value = label.trim();
        if (value) { onCreate(value); setLabel(""); setOpen(false); }
      }}>
        <input value={label} maxLength={40} placeholder="新档案昵称" aria-label="新档案昵称"
          onChange={event => setLabel(event.target.value)} />
        <button type="submit" disabled={busy || !label.trim()} aria-label="新建档案"><Plus size={15} /></button>
      </form>
      {profile && <button type="button" className="side-row side-profile-delete" disabled={busy}
        onClick={() => { setOpen(false); onDelete(profile); }}>
        <Trash2 size={15} aria-hidden="true" /><span className="side-label">删除当前档案</span>
      </button>}
    </div>}
  </div>;
}

export function App() {
  const [meta, setMeta] = useState(null);
  const [profiles, setProfiles] = useState([]);
  const [profile, setProfile] = useState(null);
  const [plans, setPlans] = useState([]);
  const [plan, setPlan] = useState(null);
  const [review, setReview] = useState(null);
  const [view, setView] = useState("chat");
  const [workbenchOpen, setWorkbenchOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [turns, setTurns] = useState([]);
  const [quickReplies, setQuickReplies] = useState([]);
  const [text, setText] = useState("");
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const [initError, setInitError] = useState("");
  const [context, setContext] = useState({ batch: "本科批", round: "集中填报" });
  const [models, setModels] = useState(() => catalogModels(null));
  const [modelsReady, setModelsReady] = useState(false);
  const [modelId, setModelId] = useState("local");
  const [memories, setMemories] = useState([]);
  const [memoriesLoading, setMemoriesLoading] = useState(false);
  const [memoriesError, setMemoriesError] = useState(null);
  const [widthBand, setWidthBand] = useState(() => bandOf(window.innerWidth));
  const [sideOverride, setSideOverride] = useState(null);
  const [plansLoading, setPlansLoading] = useState(false);
  const [plansError, setPlansError] = useState(null);
  const [jump, setJump] = useState(null);
  const toggleRef = useRef(null);
  const workbenchRowRef = useRef(null);
  const settingsRowRef = useRef(null);
  const active = useRef(false);

  useEffect(() => {
    const wide = matchMedia("(min-width: 1024px)");
    const mid = matchMedia("(min-width: 641px)");
    const update = () => setWidthBand(wide.matches ? "wide" : mid.matches ? "mid" : "narrow");
    update(); // 挂载后立即校准，避免 resize 发生在监听注册前而丢失
    wide.addEventListener("change", update);
    mid.addEventListener("change", update);
    window.addEventListener("resize", update);
    return () => {
      wide.removeEventListener("change", update);
      mid.removeEventListener("change", update);
      window.removeEventListener("resize", update);
    };
  }, []);

  const sideOverlay = sideOverride === "overlay";
  const sideRail = !sideOverlay && (widthBand === "mid" || (widthBand === "wide" && sideOverride === "rail"));
  const sideHidden = widthBand === "narrow" && !sideOverlay;
  function closeOverlay() {
    setSideOverride(null);
    toggleRef.current?.focus();
  }
  function toggleSide() {
    if (sideOverlay) { closeOverlay(); return; }
    if (widthBand === "wide") setSideOverride(sideRail ? null : "rail");
    else setSideOverride("overlay");
  }
  useEffect(() => {
    if (!sideOverlay) return undefined;
    function onKey(event) { if (event.key === "Escape") closeOverlay(); }
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sideOverlay]);
  function selectView(id) {
    setView(id);
    if (sideOverlay) setSideOverride(null);
  }
  // 切换业务页时聚焦页面标题（可聚焦但不进入 Tab 序）。
  useEffect(() => {
    const frame = requestAnimationFrame(() => {
      const heading = document.querySelector(".view-main h2, .view-main h3");
      if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true, focusVisible: false }); }
    });
    return () => cancelAnimationFrame(frame);
  }, [view, profile?.id]);

  const sources = useMemo(() => {
    const map = {};
    for (const source of meta?.snapshot?.sources || []) map[source.id] = source;
    return map;
  }, [meta]);
  const rules = meta?.rules;

  function notify(message, error = false) { setNotice({ text: message, error }); }
  function addTurn(role, value, cards, memoryTrace) {
    if (value || cards?.length) setTurns(current => [...current, keyOf(role, value, cards, memoryTrace)].slice(-40));
  }

  async function reloadMeta() { setMeta(await client.meta()); }
  // 模型 catalog：local + 启用服务商展开；失败时保留「本地规则」兜底。
  async function reloadModels() {
    try { setModels(catalogModels(await client.models())); } catch { setModels(catalogModels(null)); }
    finally { setModelsReady(true); }
  }
  useEffect(() => { void reloadModels(); }, []);
  // 已选模型失效（服务商被删/停用）时回退本地规则；catalog 就绪前不误伤会话保存的选择。
  useEffect(() => {
    if (modelsReady && modelId !== "local" && !models.some(item => item.value === modelId)) setModelId("local");
  }, [models, modelId, modelsReady]);
  // 选择按会话保存（key hebei-model:<profileId>，默认 local）。
  useEffect(() => {
    if (!profile) return;
    try { sessionStorage.setItem(modelKeyOf(profile.id), modelId); } catch { /* 存储不可用时仅内存 */ }
  }, [profile?.id, modelId]);

  async function reloadMemories(profileId) {
    if (!profileId) return;
    setMemoriesLoading(true);
    setMemoriesError(null);
    try { setMemories(memoryList(await client.memories(profileId))); }
    catch (error) { setMemoriesError(error.message); }
    finally { setMemoriesLoading(false); }
  }
  // 档案写入（档案面板/对话/OCR）后同步刷新记忆，保证双入口一致。
  function applyProfile(updated) {
    setProfile(updated);
    if (updated?.id) void reloadMemories(updated.id);
  }
  async function reloadProfiles() { const data = await client.profiles(); setProfiles(data.profiles); return data.profiles; }
  async function reloadPlans(profileId) {
    setPlansLoading(true);
    setPlansError(null);
    try {
      const data = await client.plans(profileId);
      setPlans(data.plans);
      return data.plans;
    } catch (error) {
      setPlansError(error.message);
      return [];
    } finally {
      setPlansLoading(false);
    }
  }
  async function loadPlan(id) {
    if (!id) { setPlan(null); return null; }
    const next = await client.plan(id);
    setPlan(next); return next;
  }

  async function activateProfile(id, { keepPlan } = {}) {
    const nextProfile = await client.profile(id);
    setProfile(nextProfile);
    setModelId(savedModelId(id));
    void reloadMemories(id);
    const list = await reloadPlans(id);
    const savedPlan = keepPlan ? localStorage.getItem(planKey) : null;
    const target = list.find(item => item.id === savedPlan) || list[0];
    const nextPlan = target ? await loadPlan(target.id) : null;
    setPlan(nextPlan);
    setReview(null);
    const conversation = savedConversation(id);
    setTurns(conversation?.turns || []);
    setQuickReplies(conversation?.quickReplies || []);
    return { profile: nextProfile, plan: nextPlan };
  }

  useEffect(() => {
    let canceled = false;
    async function load() {
      try {
        const [metaData, profileData] = await Promise.all([client.meta(), client.profiles()]);
        if (canceled) return;
        setMeta(metaData);
        let list = profileData.profiles;
        if (!list.length) {
          const created = await client.createProfile("我的档案");
          list = [created];
        }
        if (canceled) return;
        setProfiles(list);
        const saved = localStorage.getItem(profileKey);
        const target = list.find(item => item.id === saved) || list[0];
        await activateProfile(target.id, { keepPlan: true });
      } catch (error) {
        if (!canceled) setInitError(error.message);
      }
    }
    void load();
    return () => { canceled = true; };
  }, []);

  useEffect(() => {
    if (!profile) return;
    try {
      localStorage.setItem(profileKey, profile.id);
      if (plan) localStorage.setItem(planKey, plan.id);
      sessionStorage.setItem(conversationKey, JSON.stringify({ id: profile.id, turns, quickReplies }));
    } catch { /* 存储不可用时仅在内存中继续 */ }
  }, [profile?.id, plan?.id, turns, quickReplies]);

  // ----- 共享数据动作 -----
  function onPlanChanged(updated) {
    setPlan(updated);
    setPlans(current => current.map(item => item.id === updated.id ? updated : item));
    if (review && review.plan_version !== updated.current_version) setReview(null);
  }
  async function selectPlan(id) {
    try { await loadPlan(id); setReview(null); }
    catch (error) { notify(error.message, true); }
  }
  async function runReview() {
    if (!plan) { notify("请先选择方案。", true); return null; }
    setBusy(true);
    try {
      const report = await client.review(plan.id, plan.current_version);
      setReview(report);
      notify(`审核完成：阻断 ${report.items.filter(i => i.severity === "阻断").length} · 待核验 ${report.items.filter(i => i.severity === "待核验").length}。`, false);
      return report;
    } catch (error) { notify(error.message, true); return null; }
    finally { setBusy(false); }
  }
  async function insertCandidate(candidate) {
    if (!plan) throw new Error("请先生成或选择一份方案。");
    const item = {
      plan_id: candidate.plan.plan_id, college_code: candidate.plan.college_code, major_code: candidate.plan.major_code,
      tier: candidate.tier, reason: (candidate.hit_conditions || []).join("；") || "人工选入合格草稿",
      reference: candidate.reference || null, source_ids: candidate.source_ids || [],
    };
    const result = await client.changes(plan.id, { expected_version: plan.current_version, actions: [{ op: "insert", item }], confirm: false });
    onPlanChanged(result.plan);
    notify("已加入方案第 " + versionOf(result.plan).items.length + " 位。", false);
  }
  function jumpRow(row) {
    setView("plan");
    setJump({ row, nonce: Date.now() });
  }
  function goPlansFromWorkbench() {
    setWorkbenchOpen(false);
    setView("plan");
    requestAnimationFrame(() => {
      const entry = document.getElementById("plan-generate-entry");
      if (entry) { entry.tabIndex = -1; entry.focus({ preventScroll: true, focusVisible: false }); }
    });
  }

  // ----- 档案切换 -----
  async function selectProfile(id) {
    setBusy(true);
    try { await activateProfile(id); setView("chat"); }
    catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  async function createProfile(label) {
    setBusy(true);
    try {
      const created = await client.createProfile(label);
      await reloadProfiles();
      await activateProfile(created.id);
      setView("profile");
      notify("已新建档案「" + created.label + "」。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  async function deleteProfile(target) {
    if (!window.confirm(`确认删除档案「${target.label}」及其方案？此操作不可撤销。`)) return;
    setBusy(true);
    try {
      await client.deleteProfile(target.id);
      const list = await reloadProfiles();
      if (list.length) await activateProfile(list[0].id);
      else {
        const created = await client.createProfile("我的档案");
        await reloadProfiles(); await activateProfile(created.id);
      }
      notify("档案已删除。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  // ----- 对话 -----
  async function send(message = text) {
    const content = message.trim();
    if (!content || !profile || active.current) return;
    active.current = true;
    setBusy(true); setNotice(null); setText(""); setQuickReplies([]);
    addTurn("user", content);
    try {
      const result = await client.chat(profile.id, plan?.id || null, content, context, modelId);
      const cards = [];
      if (result.change_preview) cards.push({ type: "change_preview", data: result.change_preview });
      if (result.export_preview) cards.push({ type: "export_preview", data: result.export_preview });
      if (result.task) cards.push({ type: "task", data: result.task });
      if (result.candidates) cards.push({ type: "candidates", data: result.candidates });
      if (result.review) cards.push({ type: "review", data: result.review });
      addTurn("assistant", result.reply, cards, result.memory_trace);
      setQuickReplies(result.pending_questions || []);
      if (result.profile) applyProfile(result.profile);
      if (result.review) setReview(result.review);
      if (result.plan) { onPlanChanged(result.plan); }
      if (result.plan || result.plans) await reloadPlans(profile.id);
    } catch (error) {
      setText(content);
      notify(error.message, true);
    } finally {
      active.current = false;
      setBusy(false);
    }
  }

  async function upload(file) {
    if (!file || !profile) return;
    if (file.size > 8 * 1024 * 1024) { notify("成绩单照片不能超过 8 MB。", true); return; }
    setBusy(true);
    try {
      const result = await client.scorecard(profile.id, file);
      applyProfile(result.profile);
      addTurn("user", "上传成绩单照片");
      addTurn("assistant", result.reply + "\n可在「考生档案」核对并确认。");
      notify(result.reply, false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  // ----- 卡片动作 -----
  async function onConfirmChange(data) {
    setBusy(true);
    try {
      const result = data.restore != null
        ? await client.restore(data.plan_id, { expected_version: data.expected_version, target_version: data.restore, confirm: true })
        : await client.changes(data.plan_id, { expected_version: data.expected_version, actions: data.actions || [], confirm: true });
      onPlanChanged(result.plan);
      await reloadPlans(profile.id);
      addTurn("assistant", "已执行：" + (result.summary || "变更已落库") + "（版本 " + result.plan.current_version + "）。");
      notify("变更已执行。", false);
    } catch (error) {
      if (error.status === 409) { notify("版本冲突，已刷新方案。", true); await loadPlan(data.plan_id); }
      else notify(error.message, true);
    } finally { setBusy(false); }
  }

  async function writeWithOverwrite(requestId, path) {
    try {
      const result = await client.exportWrite(requestId, path, false);
      notify("已导出：" + (result.paths || [path]).join("、"), false);
    } catch (error) {
      if (needsOverwrite(error)) {
        if (window.confirm("目标文件已存在，确认覆盖？")) {
          const result = await client.exportWrite(requestId, path, true);
          notify("已覆盖导出：" + (result.paths || [path]).join("、"), false);
        }
      } else throw error;
    }
  }
  async function onExport(data) {
    const previews = Array.isArray(data?.previews) ? data.previews : [data];
    for (const preview of previews.filter(Boolean)) {
      const format = (preview.formats || ["xlsx"])[0];
      const defaultName = `${preview.plan_name}-v${preview.version}${preview.discussion_draft ? "-讨论稿" : ""}.${format}`;
      try {
        if (window.hebeiDesktop?.saveFile) {
          const choice = await window.hebeiDesktop.saveFile({ defaultName, filters: [{ name: format.toUpperCase(), extensions: [format] }] });
          if (choice?.canceled || !choice?.path) continue;
          await writeWithOverwrite(preview.request_id, choice.path);
        } else {
          window.open(client.exportDownload(preview.request_id), "_blank", "noopener");
          notify("已开始浏览器下载（默认匿名）。", false);
        }
      } catch (error) { notify(error.message, true); }
    }
  }
  async function onCreateTask(data) {
    setBusy(true);
    try {
      await client.createTask({ plan_id: data.plan_id, version: data.plan_version, review_id: data.review_id, mode: data.mode || "内置模拟" });
      setWorkbenchOpen(true);
      notify("已创建模拟填报任务，请在工作台授权开始。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  const handlers = {
    onConfirmChange, onExport, onCreateTask,
    onOpenCandidates: () => setView("candidates"),
    onOpenReview: () => setView("review"),
  };

  const planCount = versionOf(plan)?.items.length ?? 0;
  const pendingCount = memories.filter(item => item.status === "pending").length;
  const empty = view === "chat" && !turns.length;
  const composerProps = {
    text, setText, onSend: () => send(), onFile: upload,
    canUpload: Boolean(profile), busy, disabled: !profile,
    onCandidates: () => setView("candidates"),
    context, onContext: setContext, rules,
    models, modelId, onModelIdChange: setModelId, onOpenSettings: () => setModelOpen(true),
  };
  const attribution = <a className="attribution" href="https://github.com/OpenBMB/PilotDeck/tree/8492d17be5e497c9dc11b4b57191fa3448eb5984/ui"
    target="_blank" rel="noreferrer">前端基于 PilotDeck · AGPL-3.0</a>;

  return <div className="app-shell">
    <div className="shell-titlebar">
      <div className="shell-titlebar-drag" aria-hidden="true" />
      <button ref={toggleRef} type="button" className="shell-toggle" onClick={toggleSide}
        aria-label={sideOverlay ? "收起侧栏" : sideRail ? "展开侧栏" : "切换侧栏"}
        aria-expanded={sideOverlay || (!sideRail && !sideHidden)}>
        <PanelLeft size={18} aria-hidden="true" />
      </button>
      <span className="shell-title-text">
        <span className="shell-title-full">河北高考志愿助手</span>
        <span className="shell-title-short">河北志愿助手</span>
      </span>
      <img className="shell-title-emblem" src={emblemUrl} alt="冀遇" />
    </div>

    <div className="shell-body">
      {sideOverlay && <button type="button" className="shell-scrim" tabIndex={-1} aria-label="收起侧栏" onClick={closeOverlay} />}
      {!sideHidden && <aside className={"shell-side" + (sideRail ? " rail" : "") + (sideOverlay ? " overlay" : "")} aria-label="主导航">
        <div className="shell-brand">
          <img className="shell-wordmark" src={wordmarkUrl} alt="冀遇 JiYu" />
          <span className="shell-brand-mark" role={sideRail ? "img" : undefined} aria-label={sideRail ? "冀遇" : undefined}>
            <img src={emblemUrl} alt="" aria-hidden="true" />
          </span>
        </div>
        <button type="button" className="side-row side-chat" aria-current={view === "chat" ? "page" : undefined}
          aria-label="对话" onClick={() => selectView("chat")}>
          <Compass size={17} aria-hidden="true" /><span className="side-label">对话</span>
        </button>
        <div className="side-group" aria-hidden="true">志愿工作区</div>
        <nav className="side-nav" aria-label="志愿工作区">
          {BUSINESS_VIEWS.map(({ id, label, icon: Icon }) =>
            <button key={id} type="button" className="side-row" aria-current={view === id ? "page" : undefined}
              aria-label={label} onClick={() => selectView(id)}>
              <Icon size={17} aria-hidden="true" /><span className="side-label">{label}</span>
              {id === "memory" && pendingCount > 0 &&
                <span className="side-count" aria-label={"待核对记忆 " + pendingCount + " 条"}>{pendingCount}</span>}
            </button>)}
          <button ref={workbenchRowRef} type="button" className="side-row" onClick={() => setWorkbenchOpen(true)}
            aria-label={`填报工作台，当前方案 ${planCount} 条有效志愿`}>
            <SquarePen size={17} aria-hidden="true" /><span className="side-label">填报工作台</span>
            <span className="side-count" aria-hidden="true">{planCount}</span>
          </button>
        </nav>
        <div className="side-bottom">
          <button ref={settingsRowRef} type="button" className="side-row" aria-label="模型设置"
            onClick={() => setModelOpen(true)}>
            <Settings size={17} aria-hidden="true" /><span className="side-label">模型设置</span>
          </button>
          <SideProfile profiles={profiles} profile={profile} busy={busy} rail={sideRail}
            onSelect={selectProfile} onCreate={createProfile} onDelete={deleteProfile} />
        </div>
      </aside>}

      <main className="shell-main view-main">
        {initError ? <div className="error" role="alert">{initError} <button onClick={() => location.reload()}>重试</button></div>
          : !profile ? <p role="status" className="muted">正在连接本地河北志愿助手…</p>
          : view === "chat" ? (empty ? <div className="chat-empty">
            <TypewriterHeading sessionKey={profile.id} />
            {notice && <div className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>{notice.text}</div>}
            <Composer {...composerProps} />
            <SuggestionRows onProfile={() => setView("profile")} onPlan={() => setView("plan")}
              onMock={() => setWorkbenchOpen(true)} />
          </div>
          : <div className="chat-shell">
            <Conversation turns={turns} busy={busy} handlers={handlers}>
              {quickReplies.length > 0 && <div className="quick-replies" aria-label="快捷回复">
                {quickReplies.map(reply => <button key={reply} type="button" disabled={busy} onClick={() => send(reply)}>{reply}</button>)}
              </div>}
            </Conversation>
            <div className="composer-slot">
              {notice && <div className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>{notice.text}</div>}
              <Composer {...composerProps} />
              <p className="composer-hint">Enter 发送 · Shift + Enter 换行</p>
              {attribution}
            </div>
          </div>)
          : <div className="panel-scroll">
            {notice && <div className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>{notice.text}</div>}
            {view === "profile" && <ProfilePanel profile={profile} rules={rules} notify={notify}
              onProfile={applyProfile} reloadProfile={async id => { const next = await client.profile(id); setProfile(next); void reloadMemories(id); }} />}
            {view === "memory" && <MemoryPage profile={profile} memories={memories} loading={memoriesLoading}
              error={memoriesError} onRetry={() => reloadMemories(profile.id)} notify={notify}
              onChanged={async () => {
                await reloadMemories(profile.id);
                // 类型化槽编辑会 bump 档案版本：同步刷新档案，保持双入口一致。
                try { setProfile(await client.profile(profile.id)); } catch { /* 刷新失败保留当前档案 */ }
              }} />}
            {view === "candidates" && <Candidates profile={profile} plan={plan} rules={rules} sources={sources}
              onInsert={insertCandidate} notify={notify} />}
            {view === "plan" && <PlanPanel profile={profile} plans={plans} plan={plan} rules={rules} sources={sources}
              onSelectPlan={selectPlan} onPlanChanged={onPlanChanged} onPlansChanged={() => reloadPlans(profile.id)}
              onReview={async () => { const report = await runReview(); if (report) setView("review"); }}
              notify={notify} reloadPlan={loadPlan} jump={jump} />}
            {view === "review" && <ReviewPanel review={review} plan={plan} onJumpRow={jumpRow} onRunReview={runReview} busy={busy} />}
            {view === "snapshot" && <Snapshot meta={meta} onMetaChanged={reloadMeta} notify={notify} />}
          </div>}
      </main>
    </div>

    {profile && <Workbench opened={workbenchOpen} onClose={() => { setWorkbenchOpen(false); workbenchRowRef.current?.focus(); }}
      profile={profile} plans={plans} plansLoading={plansLoading} plansError={plansError}
      onRetryPlans={() => reloadPlans(profile.id)} onGoPlans={goPlansFromWorkbench} notify={notify} />}
    <ModelSettings opened={modelOpen} onClose={() => { setModelOpen(false); void reloadModels(); settingsRowRef.current?.focus(); }} notify={notify} />
  </div>;
}
