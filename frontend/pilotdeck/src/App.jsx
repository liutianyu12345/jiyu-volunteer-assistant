import {validScope} from "./experienceState.mjs";
import { Home, Heart, BadgeCheck, Database, MessagesSquare } from "lucide-react";
import { RowAdvisor,HomePage, PersonalSettings, ExportOptions, flags } from "./Experience.jsx";
import { Favorites } from "./Favorites.jsx";
import "./experience.css";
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
    const saved = JSON.parse(sessionStorage.getItem(conversationKey+":"+id) || sessionStorage.getItem(conversationKey));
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
const BUSINESS_VIEWS = [
  VIEWS.find(v=>v.id==="profile"), VIEWS.find(v=>v.id==="candidates"),
  ...(flags.favorites ? [{id:"favorites",label:"我的收藏",icon:Heart}]:[]),
  VIEWS.find(v=>v.id==="plan"), {...VIEWS.find(v=>v.id==="review"),icon:BadgeCheck}
];
const titles={memory:"偏好与记忆",candidates:"院校与专业",plan:"我的志愿表",review:"志愿审核",snapshot:"数据与来源"};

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
  const [view, setView] = useState(flags.home?"home":"chat");
  const [large,setLarge]=useState(()=>localStorage.getItem("jiyu.font")==="large");
  const [sharing,setSharing]=useState(false);
  const [reviewPosition,setReviewPosition]=useState(null);
  const [advisor,setAdvisor]=useState(null);
  const [advice,setAdvice]=useState(null);
  const [favorites,setFavorites]=useState([]);
  const [favoriteError,setFavoriteError]=useState("");
  function toggleFont(){
    localStorage.setItem("jiyu.font",large?"normal":"large");
    setLarge(!large);
  }
  async function refreshFavorites(id){
    if(!flags.favorites)return;
    try{
      const data=await client.favorites(id);
      if(owner.current===id){setFavorites(data.items);setFavoriteError("")}
    }catch(e){if(owner.current===id)setFavoriteError(e.message)}
  }
  const [workbenchOpen, setWorkbenchOpen] = useState(false);
  const [modelOpen, setModelOpen] = useState(false);
  const [turns, setTurns] = useState([]);
  const [quickReplies, setQuickReplies] = useState([]);
  const [text, setText] = useState("");
  const [notice, setNotice] = useState(null);
  const [busy, setBusy] = useState(false);
  const [initError, setInitError] = useState("");
  const scopeEpoch=useRef(0);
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
  const owner = useRef(null);
  const rowContext = useRef(null);
  useEffect(()=>{rowContext.current=advisor;},[advisor]);
  useEffect(()=>{
    if(!profile)return;
    try{
      sessionStorage.setItem("scope:"+profile.id, JSON.stringify(context));
      sessionStorage.setItem("compose:"+profile.id, text);
    }catch{}
  },[profile?.id,text,context]);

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
  const navigation = useRef(null);
  const queryCache = useRef(new Map());
  function navigate(fn) {
    if(busy)return;
    if (navigation.current) navigation.current(fn);
    else fn();
  }
  function selectView(id) {
    if(busy && view==="profile")return;
    if(id==="plan" && view!=="review")setJump(null);
    if(id!=="review"&&id!=="plan")setReviewPosition(null);
    if(id!=="review" && id!=="plan"){setReviewPosition(null);setJump(null)}
    if (view !== id && navigation.current) return navigate(() => {setView(id);setSideOverride(null)});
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
    try { const response=await client.memories(profileId); if(profileId===owner.current)setMemories(memoryList(response)); }
    catch (error) { setMemoriesError(error.message); }
    finally { setMemoriesLoading(false); }
  }
  // 档案写入（档案面板/对话/OCR）后同步刷新记忆，保证双入口一致。
  function applyProfile(updated) {
    if (owner.current!==updated.id)return;
    setProfile(updated);
    if (updated?.id) void reloadMemories(updated.id);
  }
  async function reloadProfiles() { const data = await client.profiles(); setProfiles(data.profiles); return data.profiles; }
  async function reloadPlans(profileId) {
    setPlansLoading(true);
    setPlansError(null);
    try {
      const data = await client.plans(profileId);
      if(owner.current!==profileId)return [];
      setPlans(data.plans);
      return data.plans;
    } catch (error) {
      if(owner.current===profileId)setPlansError(error.message);
      return [];
    } finally {
      if(owner.current===profileId)setPlansLoading(false);
    }
  }
  async function loadPlan(id) {
    if (!id) { setPlan(null); setReview(null); return null; }
    const next = await client.plan(id);
    if(next.profile_id!==owner.current)return null;
    setPlan(next); setReview(next.latest_review||null); return next;
  }

  async function activateProfile(id, { keepPlan } = {}) {
    const nextProfile = await client.profile(id);
    owner.current=id;
    const conversation = savedConversation(id);
    setTurns(conversation?.turns || []); setQuickReplies(conversation?.quickReplies || []);
    setReview(null);
    let draftText="";
    try { draftText=sessionStorage.getItem("compose:"+id)||""; } catch { /* 仅保留内存状态 */ }
    setText(draftText);
    let priorScope;
    try { priorScope=JSON.parse(sessionStorage.getItem("scope:"+id)||"null"); } catch { priorScope=null; }
    setContext(validScope(priorScope,rules));
    setJump(null); setNotice(null); setPlan(null); setPlans([]); setMemories([]);
    setWorkbenchOpen(false);
    setProfile(nextProfile);
    setFavorites([]);setFavoriteError("");setSharing(false);setReviewPosition(null);setAdvisor(null);setAdvice(null);
    void refreshFavorites(id);
    setModelId(savedModelId(id));
    void reloadMemories(id);
    const list = await reloadPlans(id);
    const savedPlan = keepPlan ? localStorage.getItem(planKey) : null;
    const target = list.find(item => item.id === savedPlan) || list[0];
    const nextPlan = target ? await loadPlan(target.id) : null;
    if(owner.current!==id)return;
    setPlan(nextPlan);
    setReview(nextPlan?.latest_review || null);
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
      sessionStorage.setItem(conversationKey+":"+profile.id, JSON.stringify({ id: profile.id, turns, quickReplies }));
    } catch { /* 存储不可用时仅在内存中继续 */ }
  }, [profile?.id, plan?.id, turns, quickReplies]);

  // ----- 共享数据动作 -----
  function onPlanChanged(updated) {
    if(updated.profile_id!==owner.current)return;
    setPlan(updated);
    setPlans(current => current.some(item=>item.id===updated.id)?current.map(item => item.id === updated.id ? updated : item):[updated,...current]);
    if (review && review.plan_id !== updated.id) {setReviewPosition(null);setReview(updated.latest_review||null)}
  }
  async function selectPlan(id) {
    if(busy)return;
    setReviewPosition(null);setJump(null);
    try { const next=await loadPlan(id); setReview(next?.latest_review||null); return next; }
    catch (error) { notify(error.message, true); }
  }
  async function runReview() {
    if(plan && !versionOf(plan).items.length){notify("请先补充志愿。",true);return null}
    if (!plan) { notify("请先选择方案。", true); return null; }
    setBusy(true);
    try {
      const report = await client.review(plan.id, plan.current_version);
      if(owner.current!==profile.id)return null;
      await reloadMeta();
      if(owner.current!==profile.id)return null;
      setReviewPosition(null);setJump(null);setReview(report);
      notify(`审核完成：阻断 ${report.items.filter(i => i.severity === "阻断").length} · 待核验 ${report.items.filter(i => i.severity === "待核验").length}。`, false);
      return report;
    } catch (error) { notify(error.message, true); return null; }
    finally { setBusy(false); }
  }
  async function insertCandidate(candidate) {
    if (candidate.eligibility === "禁报") throw new Error(candidate.blocked_reasons.join("；"));
    if (candidate.eligibility === "待核验" && !window.confirm("仅加入讨论稿，需核验："+candidate.pending_reasons.join("；"))) return;
    if (!plan || plan.first_subject!==profile.first_subject || plan.batch!==context.batch || plan.round!==context.round) throw new Error("请先选择同批次方案。");
    const item = {
      plan_id: candidate.plan.plan_id, college_code: candidate.plan.college_code, major_code: candidate.plan.major_code,
      tier: candidate.tier, reason: (candidate.hit_conditions || []).join("；") || "人工选入合格草稿",
      reference: candidate.reference || null, source_ids: candidate.source_ids || [],
    };
    const result = await client.changes(plan.id, { expected_version: plan.current_version, actions: [{ op: "insert", item, accept_pending: candidate.eligibility==="待核验" }], confirm: candidate.eligibility==="待核验" });
    onPlanChanged(result.plan);
    notify("已加入方案第 " + versionOf(result.plan).items.length + " 位。", false);
  }
  function jumpRow(row,affected=null) {
    if(view==="review")setReviewPosition({scroll:document.querySelector(".panel-scroll")?.scrollTop||0,
      open:[...document.querySelectorAll(".ux-review-group[open]")].map(e=>e.dataset.key)});
    setView("plan");
    setJump({ row, affected, nonce: Date.now() });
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
    if(busy)return;
    setBusy(true);
    try { await activateProfile(id); setView(flags.home?"home":"chat"); }
    catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  async function createProfile(label) {
    if(busy)return;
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
      for(const key of ["compose:", "scope:", conversationKey+":", "editor:"])sessionStorage.removeItem(key+target.id);
      queryCache.current.delete(target.id);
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
    if(advisor && content){
      try{
        const info=await client.explain(advisor.plan_id,{version:advisor.version,row:advisor.row,question:content});
        if(owner.current===profile.id&&rowContext.current===advisor)setAdvice(info);
      }catch(e){notify(e.message,true)}
      return;
    }
    if (!content || !profile || active.current || busy) return;
    active.current = true;
    setBusy(true); setNotice(null); setText(""); setQuickReplies([]);
    addTurn("user", content);
    try {
      const sentScope = scopeEpoch.current;
      const result = await client.chat(profile.id, plan?.id || null, content, context, modelId);
      if(owner.current!==profile.id)return;
      if(result.scope && sentScope===scopeEpoch.current)chooseContext(result.scope);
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
      if(owner.current!==profile.id)return;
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
      if(owner.current!==profile.id)return;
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
        ? await client.restore(data.plan_id, { expected_version: data.expected_version, profile_version:data.profile_version, snapshot_id:data.snapshot_id, target_version: data.restore, confirm: true })
        : await client.changes(data.plan_id, { expected_version: data.expected_version, profile_version:data.profile_version, snapshot_id:data.snapshot_id, actions: data.actions || [], confirm: true });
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

  function chooseContext({batch,round}) {
    scopeEpoch.current++;
    setContext(validScope({batch,round},rules));
  }
  const scopeProps={context,onContext:chooseContext};
  useEffect(()=>{
    if (!plan || plan.profile_id!==profile?.id) return;
    let alive=true;
    const id=plan.id, version=plan.current_version;
    client.status(id).then(data=>{
      if(alive && data.review && data.review.plan_version===version) setReview(prev=>prev?.review_id===data.review.review_id?prev:data.review);
    }).catch(e=>{if(alive)notify(e.message,true)});
    return ()=>{alive=false};
  },[plan?.id,plan?.current_version,profile?.version,meta?.snapshot?.digest]);
  const planCount = versionOf(plan)?.items.length ?? 0;
  const pendingCount = memories.filter(item => item.status === "pending").length;
  const empty = view === "chat" && !turns.length;
  async function explainChoice(row){
    try{
      const current = await client.explain(plan.id,{version:plan.current_version,row});
      if(owner.current!==profile.id)return;
      setAdvisor(current);setAdvice(null);
      setView("chat");
    }catch(e){notify(e.message,true)}
  }
  const collectionProps={profile,context,onContext:chooseContext,sources,plan,plans,notify,favorites,
    snapshot:meta?.snapshot, refresh:()=>refreshFavorites(profile.id),
    onPlanChanged:result=>{onPlanChanged(result);void reloadPlans(profile.id)},
    openPlan:()=>setView("plan"),selectPlan};
  const composerProps = {
    text, setText, onSend: () => send(), onFile: upload,
    canUpload: Boolean(profile), busy, disabled: !profile,
    onCandidates: () => setView("candidates"),
    context, onContext: chooseContext, rules,
    models, modelId, onModelIdChange: setModelId, onOpenSettings: () => setModelOpen(true),
  };
  const attribution = <a className="attribution" href="https://github.com/OpenBMB/PilotDeck/tree/8492d17be5e497c9dc11b4b57191fa3448eb5984/ui"
    target="_blank" rel="noreferrer">前端基于 PilotDeck · AGPL-3.0</a>;

  return <div className={"app-shell"+(large?" ux-large":"")}>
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
        {flags.home&&<button className="side-row" type="button" aria-label="首页" aria-current={view==="home"?"page":undefined} onClick={()=>selectView("home")}>
          <Home size={17}/><span className="side-label">首页</span></button>}
        <button type="button" className="side-row side-chat" aria-current={view === "chat" ? "page" : undefined}
          aria-label="对话" onClick={() => selectView("chat")}>
          <MessagesSquare size={17} aria-hidden="true" /><span className="side-label">AI 志愿顾问</span>
        </button>
        <div className="side-group" aria-hidden="true">志愿规划</div>
        <nav className="side-nav" aria-label="志愿工作区">
          {BUSINESS_VIEWS.map(({ id, label, icon: Icon }) =>
            <div className="ux-nav" key={id}>
            {id==="review" && <div className="side-group">填报准备</div>}
            <button key={id} type="button" className="side-row" aria-current={view === id ? "page" : undefined}
              title={titles[id]||label} aria-label={label} onClick={() => selectView(id)}>
              <Icon size={17} aria-hidden="true" /><span className="side-label">{titles[id]||label}</span>
              {id === "memory" && pendingCount > 0 &&
                <span className="side-count" aria-label={"待核对记忆 " + pendingCount + " 条"}>{pendingCount}</span>}
            </button></div>)}
          <button ref={workbenchRowRef} type="button" className="side-row" onClick={() => navigate(()=>setWorkbenchOpen(true))}
            aria-label={`填报工作台，当前方案 ${planCount} 条有效志愿`}>
            <SquarePen size={17} aria-hidden="true" /><span className="side-label">模拟填报</span>
            <span className="side-count" aria-hidden="true">{planCount}</span>
          </button>
        </nav>
        <div className="side-bottom">
          {[["snapshot",Database,"数据快照"],["memory",Brain,"记忆"]].map(([id,Icon,label])=>
            <button type="button" key={id} title={titles[id]} aria-label={label} className="side-row" aria-current={view===id?"page":undefined} onClick={()=>selectView(id)}>
              <Icon size={17}/><span className="side-label">{titles[id]}</span>{id==="memory"&&pendingCount>0&&<span className="side-count">{pendingCount}</span>}
            </button>)}
          <button className="side-row" aria-label="系统设置" aria-current={view==="settings"?"page":undefined} onClick={()=>selectView("settings")}><Settings size={17}/><span className="side-label">系统设置</span></button>
          <SideProfile profiles={profiles} profile={profile} busy={busy} rail={sideRail}
            onSelect={id=>navigate(()=>selectProfile(id))} onCreate={name=>navigate(()=>createProfile(name))} onDelete={target=>navigate(()=>deleteProfile(target))} />
        </div>
      </aside>}

      <main className="shell-main view-main">
        {initError ? <div className="error" role="alert">{initError} <button onClick={() => location.reload()}>重试</button></div>
          : !profile ? <p role="status" className="muted">正在连接本地河北志愿助手…</p>
          : view === "home" ? <div className="panel-scroll">
            {notice && <div role="status" className={notice.error?"error":"notice"}>{notice.text}</div>}
            <HomePage key={profile.id} {...scopeProps} {...{profile,plan,review,selectView,selectPlan,plans,meta,rules}}
              error={plansError} loading={plansLoading} retry={()=>activateProfile(profile.id,{keepPlan:true})}
              exportPlan={()=>setSharing(true)} composer={<Composer {...composerProps} onSend={()=>{if(text.trim()){setView("chat");void send()}}}/>}/>
            </div>
          : view === "chat" && advisor ? <div className="panel-scroll">
            <RowAdvisor data={advisor} advice={advice} sources={sources} plan={plan} close={()=>{setAdvisor(null);setAdvice(null)}} onPlanChanged={onPlanChanged} notify={notify} back={()=>{setAdvisor(null);setAdvice(null);jumpRow(advisor.row)}}/>
            {notice&&<p role="alert">{notice.text}</p>}
            <Composer {...composerProps} canUpload={false} />
          </div>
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
          : <div className="panel-scroll" key={view}>
            {notice && <div className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>{notice.text}</div>}
            {view === "settings" && <PersonalSettings {...{profile,selectView,large}} toggle={toggleFont} openModel={()=>setModelOpen(true)} settingsRef={settingsRowRef}/>}
            {view === "favorites" && <Favorites key={profile.id+context.batch+context.round+profile.version} {...collectionProps} error={favoriteError} goCandidates={()=>setView("candidates")} />}
            {view === "profile" && <ProfilePanel key={profile.id} navigation={navigation} onNext={()=>setView("candidates")} profile={profile} rules={rules} notify={notify}
              onProfile={applyProfile} reloadProfile={async id => { const next = await client.profile(id); setProfile(next); void reloadMemories(id); }} />}
            {view === "memory" && <MemoryPage profile={profile} memories={memories} loading={memoriesLoading}
              error={memoriesError} onRetry={() => reloadMemories(profile.id)} notify={notify}
              onChanged={async () => {
                await reloadMemories(profile.id);
                // 类型化槽编辑会 bump 档案版本：同步刷新档案，保持双入口一致。
                try { setProfile(await client.profile(profile.id)); } catch { /* 刷新失败保留当前档案 */ }
              }} />}
            {view === "candidates" && <Candidates collection={collectionProps} key={[profile.id,context.batch,context.round].join("|")} {...scopeProps} cache={queryCache.current} goPlan={()=>setView("plan")} profile={profile} plan={plan} rules={rules} sources={sources}
              onInsert={insertCandidate} notify={notify} />}
            {view === "plan" && <PlanPanel answer={(item,row)=>explainChoice(row)} share={()=>setSharing(true)} backToReview={()=>{setJump(null);setView("review")}} snapshot={meta?.snapshot} key={profile.id} {...scopeProps} goCandidates={()=>setView("candidates")} profile={profile} plans={plans} plan={plan} rules={rules} sources={sources}
              onSelectPlan={selectPlan} onPlanChanged={onPlanChanged} onPlansChanged={() => reloadPlans(profile.id)}
              onReview={async () => { const report = await runReview(); if (report) setView("review"); }}
              notify={notify} reloadPlan={loadPlan} jump={jump} />}
            {view === "review" && <ReviewPanel back={reviewPosition} key={review?.review_id||"empty"} profile={profile} meta={meta} review={review} plan={plan} onJumpRow={(row,affected)=>planCount?jumpRow(row,affected):setView("plan")} onRunReview={runReview} busy={busy} />}
            {view === "snapshot" && <Snapshot meta={meta} onMetaChanged={reloadMeta} notify={notify} />}
          </div>}
      </main>
    </div>

    {plan && sharing && <ExportOptions plan={plan} onExport={onExport} notify={notify} opened={sharing} onClose={()=>setSharing(false)}/>}
    {profile && <Workbench key={profile.id} meta={meta} opened={workbenchOpen} onClose={() => { setWorkbenchOpen(false); workbenchRowRef.current?.focus(); }}
      profile={profile} plans={plans} plansLoading={plansLoading} plansError={plansError}
      onRetryPlans={() => reloadPlans(profile.id)} onGoPlans={goPlansFromWorkbench} notify={notify} />}
    <ModelSettings opened={modelOpen} onClose={() => { setModelOpen(false); void reloadModels(); settingsRowRef.current?.focus(); }} notify={notify} />
  </div>;
}
