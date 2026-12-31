import {mixPercent} from "./experienceState.mjs";
// 方案长表（核心）：96 行容量、搜索与分段跳转、行操作、生成/复制/对比/恢复/审核（主按钮）。
// 长表使用 shell-table-wrap + shell-table（表头 sticky，窄窗容器内横向滚动）；
// 容器 <=700px 时院校/专业代号并入名称列（panels.css 容器查询），代号等宽保留前导零。
// 外部 jump prop（{row, nonce}）：nonce 变化时清空搜索后 rAF 滚动并聚焦 plan-row-{row-1}。
import { useEffect, useRef, useState } from "react";
import { client, confirmationNeeded } from "./api.js";
import { flags } from "./Experience.jsx";
import { DiffView } from "./Cards.jsx";
import { SourceLinks, Drawer, TierBadge, fmtTime } from "./shared.jsx";
import "./panels.css";

const TIERS = ["冲", "稳", "保", "垫"];
const SORTS = [{ value: "", label: "不重排" }, { value: "tier", label: "按档位" }, { value: "city", label: "按城市" }, { value: "tuition", label: "按学费" }, { value: "reference", label: "按参考比例" }];

// 方案为序列化 JSON（无类方法），按版本号取版本对象。
function versionOf(plan, number) {
  const target = number ?? plan.current_version;
  return plan.versions.find(item => item.version === target) || plan.versions[plan.versions.length - 1];
}

async function buildNameMap(plan) {
  const {items} = await client.resolveItems(plan.id, plan.current_version);
  return Object.fromEntries(items.map(row=>[row.plan_id,row]));
}

function PlanList({ plans, planId, onSelect, onDelete, onGenerate }) {
  if (!plans.length) return <div className="shell-empty">
    <span>暂无方案，先生成第一份志愿长表。</span>
    <button type="button" className="primary" onClick={onGenerate}>生成第一份方案</button>
  </div>;
  return <ul className="plan-list">
    {plans.map(item => <li key={item.id} className={item.id === planId ? "active" : ""}>
      <button type="button" className="plan-pick" onClick={() => onSelect(item.id)}>
        <strong>{item.name}</strong>
        <span className="muted">{item.batch} · {item.round} · 版本 {item.current_version} · {versionOf(item).items.length} 条</span>
      </button>
      <button type="button" className="icon-button" aria-label={"删除方案" + item.name} onClick={() => onDelete(item)}>🗑</button>
    </li>)}
  </ul>;
}

function LongTable({ sources,jump:externalJump,answer,plan, nameMap, namesLoading, namesError, onRetryNames, search, setSearch, onRow, busy }) {
  const version = versionOf(plan);
  const items = version.items;
  const [tier,setTier]=useState("");
  const [chosen,choose]=useState([]);
  const [inspect,show]=useState(null);
  const [position,setPosition]=useState(1);
  const [dragging,setDragging]=useState(null);
  const [affected,setAffected]=useState(null);
  const filtered=!!(search.trim()||tier||affected);
  const entry=items.find(x=>x.plan_id===inspect);
  useEffect(()=>{choose([]);show(null);setDragging(null);setAffected(null)},[plan.current_version]);
  useEffect(()=>{setAffected(externalJump?.affected||null);setTier("");show(externalJump?.affected?null:items[externalJump?.row-1]?.plan_id||null);setPosition(externalJump?.row||1)},[externalJump?.nonce]);
  const query = search.trim().toLowerCase();
  // 筛选/搜索时保留原始序号（index 为在未过滤列表中的位置）。
  const rows = items.map((item, index) => ({ item, index })).filter(({ item, index }) => {
    if(affected && !affected.includes(index+1))return false;
    if(tier && tier!==item.tier)return false;
    if (!query) return true;
    const names = nameMap[item.plan_id] || {};
    return String(index + 1).includes(query)
      || item.college_code.includes(query) || item.major_code.includes(query)
      || (names.college || "").toLowerCase().includes(query)
      || (names.major || "").toLowerCase().includes(query);
  });
  const segments = [];
  for (let start = 0; start < items.length; start += 20) segments.push(start);

  function jump(start) {
    const node = document.getElementById("plan-row-" + start);
    if (node) node.scrollIntoView({ block: "start", behavior: "smooth" });
  }

  return <section className="shell-card long-table-panel">
    <div className="shell-toolbar plan-toolbar">
      <input type="search" value={search} placeholder="搜索序号 / 代号 / 名称" aria-label="搜索方案条目"
        onChange={event => setSearch(event.target.value)} />
      <div className="ux-actions">
        {["",...TIERS].map(k=><button key={k} aria-pressed={tier===k} onClick={()=>setTier(k)}>
          {k||"全部"} {items.filter(row=>!k||row.tier===k).length}</button>)}
        {flags.editor && <button disabled={busy||!chosen.length} onClick={()=>onRow(chosen.map(plan_id=>({op:"remove",plan_id})))}>移除所选 {chosen.length||""}</button>}
        {affected&&<span role="status">该问题涉及 {affected.length} 条志愿</span>}
        {filtered && <button onClick={()=>{setAffected(null);setTier("");setSearch("")}}>清空筛选</button>}
      </div>
      <div className="segment-jump" aria-label="分段跳转">
        {segments.map(start => <button key={start} type="button" disabled={filtered} onClick={() => jump(start)}>{start + 1}–{Math.min(start + 20, items.length)}</button>)}
      </div>
      {namesLoading && <span className="muted plan-names-status" role="status">名称解析中…</span>}
      {!namesLoading && namesError && <span className="shell-retry plan-names-status" role="alert">
        名称解析失败
        <button type="button" onClick={onRetryNames}>重试</button>
      </span>}
    </div>
    {entry && <aside className="ux-inspect shell-card">
      <div className="ux-heading"><h3>第 {items.indexOf(entry)+1} 位　{nameMap[entry.plan_id]?.college} · {nameMap[entry.plan_id]?.major}</h3><button onClick={()=>show(null)}>关闭详情</button></div>
      <p>{entry.reason}</p><p>{entry.reference?.basis || "历史数据不足，暂无法分档"}</p>
      <p className="muted">{entry.reference?.volatility}</p>
      <SourceLinks ids={entry.source_ids} sources={sources}/>
      <div className="ux-actions">
        {flags.editor && <><label>个人优先级 <select value={entry.priority||"普通"} disabled={busy} onChange={e=>onRow({op:"priority",plan_id:entry.plan_id,priority:e.target.value})}>
          {["优先","普通","备选"].map(v=><option key={v}>{v}</option>)}</select></label>
        <label>移到第 <input aria-label="完整表格目标序号" type="number" min="1" max={items.length} value={position} onChange={e=>setPosition(e.target.value)}/> 位</label>
        <button disabled={busy||entry.locked||+position<1||+position>items.length||!Number.isInteger(+position)} onClick={()=>onRow({op:"move",plan_id:entry.plan_id,position:+position},null,true)}>预览移动</button></>}
        <button onClick={()=>answer(entry,items.indexOf(entry)+1)}>询问志愿顾问</button></div>
      {filtered&&<small>目标序号按完整志愿表计算。清空筛选后可拖拽。</small>}
    </aside>}
    <div className="shell-table-wrap plan-table-wrap">
      <table className="shell-table long-table">
        <thead><tr><th>序号</th><th className="col-college-code">院校代号</th><th className="col-major-code">专业代号</th><th>名称</th><th>档位</th><th>锁定</th><th>理由摘要</th><th>操作</th></tr></thead>
        <tbody>
          {rows.map(({ item, index }) => {
            const names = nameMap[item.plan_id] || {};
            return <tr draggable={flags.editor&&!filtered&&!busy&&!item.locked}
              onDragStart={e=>{setDragging(item.plan_id);e.dataTransfer.setData("text/plain",item.plan_id)}}
              onDragOver={e=>{if(dragging && !filtered)e.preventDefault()}} onDragEnd={()=>setDragging(null)}
              onDrop={e=>{e.preventDefault();if(dragging && dragging!==item.plan_id&&!filtered)onRow({op:"move",plan_id:dragging,position:index+1});setDragging(null)}}
              key={item.plan_id} id={"plan-row-" + index} tabIndex={-1} className={item.locked ? "locked" : ""}>
              <td><label><input hidden={!flags.editor} aria-label={"选择第"+(index+1)+"条"} type="checkbox" disabled={busy||item.locked}
                checked={chosen.includes(item.plan_id)} onChange={e=>choose(e.target.checked?[...chosen,item.plan_id]:chosen.filter(id=>id!==item.plan_id))}/> {index + 1}</label></td>
              <td className="col-college-code"><code>{item.college_code}</code></td>
              <td className="col-major-code"><code>{item.major_code}</code></td>
              <td className="name-cell">
                <span className="merged-codes"><code>{item.college_code}</code>·<code>{item.major_code}</code></span>
                <button className="ux-title" onClick={()=>{show(item.plan_id);setPosition(index+1)}}>
                  {names.college || "名称待核，展开查看"}<span className="muted">{names.major || ""}</span></button>
              </td>
              <td><TierBadge tier={item.tier} />{item.priority && item.priority!=="普通" && <small>个人{item.priority}</small>}</td>
              <td>{item.locked ? "🔒" : "—"}</td>
              <td className="reason-cell" title={item.reason}>
        {item.reason.includes("待核验")?<span className="badge sev sev-pending">待核验</span>:item.reason||"—"}</td>
              <td className="row-actions">
                <button type="button" aria-label={"查看第"+(index+1)+"条详情"} onClick={()=>{show(item.plan_id);setPosition(index+1)}}>详情</button>
                <button type="button" disabled={busy || item.locked || index === 0} aria-label={"上移第" + (index + 1) + "条"}
                  onClick={() => onRow({ op: "move", plan_id: item.plan_id, position: index })}>↑</button>
                <button type="button" disabled={busy || item.locked || index === items.length - 1} aria-label={"下移第" + (index + 1) + "条"}
                  onClick={() => onRow({ op: "move", plan_id: item.plan_id, position: index + 2 })}>↓</button>
                <button type="button" disabled={busy} aria-label={item.locked ? "解锁" : "锁定"}
                  onClick={() => onRow({ op: item.locked ? "unlock" : "lock", plan_id: item.plan_id })}>{item.locked ? "🔓" : "🔒"}</button>
                <button type="button" disabled={busy||item.locked} aria-label={"移除第" + (index + 1) + "条"}
                  onClick={() => onRow({ op: "remove", plan_id: item.plan_id })}>✕</button>
              </td>
            </tr>;
          })}
          {!rows.length && <tr><td colSpan={8}><div className="shell-empty">
            <span>无匹配条目。</span>
            <button type="button" onClick={() => setSearch("")}>清空搜索</button>
          </div></td></tr>}
        </tbody>
      </table>
    </div>
  </section>;
}

function GenerateDialog({ context,onContext,goCandidates,opened, onClose, rules, profile, onCreated, notify }) {
  const {batch,round}=context;
  const setBatch=batch=>onContext({batch,round});
  const setRound=round=>onContext({batch,round});
  const [pending,setPending]=useState(false);
  const [manual,setManual]=useState(false);
  const [failure,setFailure]=useState("");
  const [name, setName] = useState("");
  const [target, setTarget] = useState(96);
  const [mix, setMix] = useState({ 冲: 20, 稳: 35, 保: 30, 垫: 15 });
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState(null);
  useEffect(() => {
    const rounds = rules?.batches?.[batch]?.rounds || [];
    if (!rounds.includes(round)) setRound(rounds[0] || "集中填报");
  }, [batch, rules]);
  useEffect(() => {
    if(manual)return;
    setMix(mixPercent(profile.preferences?.risk_mix, rules?.default_mix, TIERS));
  }, [rules,profile.version,manual]);
  useEffect(()=>{setReport(null);setFailure("")},[opened,batch,round,name,target,mix,pending,profile.version]);
  const total = TIERS.reduce((sum, tier) => sum + (mix[tier] || 0), 0);

  async function submit(event) {
    event.preventDefault();
    if (total !== 100) { notify("风险比例合计须为 100%。", true); return; }
    setBusy(true); setFailure("");
    try {
      const params = {profile_id:profile.id,batch,round,name:name.trim(),target_count:Number(target),
        mix:Object.fromEntries(TIERS.map(tier=>[tier,mix[tier]/100])),include_pending:pending};
      if(!report?.generated) {
        const response=await client.previewPlan(params);
        setReport(response.report);
      } else {
        const result=await client.createPlan({...params,profile_version:report.profile_version,snapshot_id:report.snapshot_id});
        onCreated(result.plan,result.report);
        onClose();
      }
    } catch(error){setFailure(error.message);setReport(null)}
    finally { setBusy(false); }
  }

  return <Drawer opened={opened} onClose={onClose} title="生成方案" labelId="generate-title" subtitle="按批次/轮次与风险比例生成有序志愿长表">
    <form className="generate-form" onSubmit={submit}><fieldset disabled={busy} className="ux-fields">
      <label className="shell-field">批次<select value={batch} onChange={event => setBatch(event.target.value)}>
        {Object.keys(rules?.batches || { 本科批: {} }).map(item => <option key={item}>{item}</option>)}
      </select></label>
      <label className="shell-field">轮次<select value={round} onChange={event => setRound(event.target.value)}>
        {(rules?.batches?.[batch]?.rounds || ["集中填报"]).map(item => <option key={item}>{item}</option>)}
      </select></label>
      <label className="shell-field">方案名称<input value={name} maxLength={60} placeholder="留空自动命名" onChange={event => setName(event.target.value)} /></label>
      <label className="shell-field">目标条数<input type="number" min={1} max={96} value={target} onChange={event => setTarget(event.target.value)} /></label>
      <fieldset><legend>风险比例（合计 100%）</legend>
        <div className="risk-inputs">
          {TIERS.map(tier => <label key={tier}>{tier}
            <input type="number" min={0} max={100} value={mix[tier]} onChange={event => {setManual(true);setMix({ ...mix, [tier]: Number(event.target.value) || 0 })}} />
          </label>)}
          <span className={total === 100 ? "mix-ok" : "mix-bad"}>合计 {total}%</span>
        </div>
      </fieldset>
      <span>比例来源　{manual?"本次调整":profile.preferences?.risk_mix?"档案偏好":"规则默认值"}</span>
      <label><input type="checkbox" checked={pending} onChange={e=>setPending(e.target.checked)}/> 允许在讨论稿中纳入待核验条目</label>
      </fieldset>
      {failure && <p role="alert">{failure}</p>}
      <button className="primary" type="submit" disabled={busy || !profile.first_subject}>{busy ? "计算中…" : report?.generated ? (pending?"保存讨论稿":"保存方案") : pending?"预览讨论稿":"预览方案"}</button>
      {!profile.first_subject && <p className="muted">请先在档案确认首选科目。</p>}
    </form>
    {report && <div className="generate-report">
      <h4>{report.generated?"预览结果":"暂无可自动推荐的志愿"}</h4>
      {!report.generated && <div className="card-actions"><button onClick={()=>{onClose();goCandidates()}}>查看候选</button>
      {!pending && <button onClick={()=>setPending(true)}>纳入待核验项，准备预览讨论稿</button>}</div>}
      <p className="muted">目标 {report.target} · 实际 {report.generated} 条 · 档位分布 {TIERS.map(tier => `${tier}${report.tier_counts?.[tier] ?? 0}`).join(" ")}</p>
      {report.shortage && Object.keys(report.shortage).length > 0 && <div className="notice">
        缺额：{Object.entries(report.shortage).map(([tier, count]) => `${tier}缺${count}条`).join("、")}
      </div>}
      {report.main_limits?.length > 0 && <ul className="reason-list">{report.main_limits.map((limit, index) => <li key={index}>{limit}</li>)}</ul>}
      {report.insufficient_reference > 0 && <p className="muted">参考不足候选 {report.insufficient_reference} 条 · 待核验候选 {report.pending_candidates} 条</p>}
    </div>}
  </Drawer>;
}

function CopyDialog({ opened, onClose, plan, onCopied, notify }) {
  const [name, setName] = useState("");
  const [sortBy, setSortBy] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => { if (opened && plan) setName(plan.name + "副本"); }, [opened, plan?.id]);
  async function submit(event) {
    event.preventDefault();
    setBusy(true);
    try { const result = await client.copyPlan(plan.id, name.trim(), sortBy || null); onCopied(result.plan); }
    catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  return <Drawer opened={opened} onClose={onClose} title="复制方案" labelId="copy-title" subtitle="复制当前版本条目，可按城市/档位重排">
    <form className="generate-form" onSubmit={submit}>
      <label className="shell-field">新方案名称<input value={name} maxLength={60} onChange={event => setName(event.target.value)} /></label>
      <label className="shell-field">重排依据<select value={sortBy} onChange={event => setSortBy(event.target.value)}>
        {SORTS.map(item => <option key={item.value} value={item.value}>{item.label}</option>)}
      </select></label>
      <button className="primary" type="submit" disabled={busy}>{busy ? "复制中…" : "复制方案"}</button>
    </form>
  </Drawer>;
}

function CompareDialog({ opened, onClose, plans, notify }) {
  const options = plans.flatMap(item => item.versions.map(version => ({
    key: item.id + "@" + version.version, plan_id: item.id, version: version.version,
    label: `${item.name} · 版本${version.version}（${version.items.length}条）`,
  })));
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [result, setResult] = useState(null);
  const [busy, setBusy] = useState(false);
  const find = key => options.find(option => option.key === key);
  async function submit(event) {
    event.preventDefault();
    const left = find(a), right = find(b);
    if (!left || !right) { notify("请选择两个方案/版本。", true); return; }
    setBusy(true);
    try {
      const data = await client.compare({ plan_id: left.plan_id, version: left.version }, { plan_id: right.plan_id, version: right.version });
      setResult(data);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  return <Drawer opened={opened} onClose={onClose} title="对比方案" labelId="compare-title" subtitle="选择两个方案/版本查看差异">
    <form className="generate-form" onSubmit={submit}>
      <label className="shell-field">方案 A<select value={a} onChange={event => setA(event.target.value)}>
        <option value="">选择…</option>{options.map(option => <option key={option.key} value={option.key}>{option.label}</option>)}
      </select></label>
      <label className="shell-field">方案 B<select value={b} onChange={event => setB(event.target.value)}>
        <option value="">选择…</option>{options.map(option => <option key={option.key} value={option.key}>{option.label}</option>)}
      </select></label>
      <button className="primary" type="submit" disabled={busy}>{busy ? "对比中…" : "对比"}</button>
    </form>
    {result && <div className="compare-result">
      <p className="muted">{result.a_name}（版本{result.a_version}） ↔ {result.b_name}（版本{result.b_version}）</p>
      <DiffView diff={result.diff} />
    </div>}
  </Drawer>;
}

export function PlanPanel({ answer,share,backToReview,snapshot,context,onContext,goCandidates,profile, plans, plan, rules, sources, onSelectPlan, onPlanChanged, onPlansChanged, onReview, notify, reloadPlan, jump = null }) {
  const [search, setSearch] = useState("");
  const [retryIntent,setRetryIntent]=useState(null);
  useEffect(()=>setRetryIntent(null),[plan?.id]);
  const binding={profile_version:profile.version,snapshot_id:snapshot?.digest};
  const [changePreview,setChangePreview] = useState(null);
  const [undo,setUndo]=useState([]);
  const [redoStack,setRedoStack]=useState([]);
  const seenVersion=useRef("");
  useEffect(()=>{
    const key=plan?.id+"@"+plan?.current_version;
    if(seenVersion.current!==key){
      setUndo([]);setRedoStack([]);
      seenVersion.current=key;
    }
    setChangePreview(null);setRestorePreview(null);
  },[plan?.id,plan?.current_version]);
  function edited(updated,mode){
    seenVersion.current=updated.id+"@"+updated.current_version;
    const prev=plan.current_version;
    if(mode==="redo"){
      setUndo(stack=>[...stack,prev]);setRedoStack(stack=>stack.slice(0,-1));
    }else if(mode==="undo"){
      setUndo(stack=>stack.slice(0,-1));setRedoStack(stack=>[...stack,prev]);
    }else{
      setUndo(stack=>[...stack,prev]);setRedoStack([]);
    }
    onPlanChanged(updated);
  }
  const [nameMap, setNameMap] = useState({});
  const [namesLoading, setNamesLoading] = useState(false);
  const [namesError, setNamesError] = useState("");
  const [busy, setBusy] = useState(false);
  const [generateOpen, setGenerateOpen] = useState(false);
  const [wide,setWide]=useState(false);
  useEffect(()=>{
    if(!wide)return;
    const close=e=>{if(e.key==="Escape"&&!document.querySelector("dialog[open]"))setWide(false)};
    document.addEventListener("keydown",close);
    return()=>document.removeEventListener("keydown",close);
  },[wide]);
  const [copyOpen, setCopyOpen] = useState(false);
  const [compareOpen, setCompareOpen] = useState(false);
  const [restorePreview, setRestorePreview] = useState(null);
  const nameTicket = useRef(0);
  const lastJumpNonce = useRef(null);

  useEffect(() => () => { nameTicket.current += 1; }, []);

  // 外部行号跳转（审核清单 → 长表）：nonce 变化时先清空搜索/筛选，
  // 再经 rAF 等待重渲染后滚动到 plan-row-{row-1} 并静默聚焦（tabIndex=-1）。
  useEffect(() => {
    if (!jump || jump.nonce == null || jump.nonce === lastJumpNonce.current) return;
    lastJumpNonce.current = jump.nonce;
    setSearch("");
    const target = jump.row - 1;
    requestAnimationFrame(() => requestAnimationFrame(() => {
      const node = document.getElementById("plan-row-" + target);
      if (!node) return;
      node.scrollIntoView({ block: "center", behavior: "smooth" });
      node.focus({ preventScroll: true, focusVisible: true });
    }));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jump?.nonce]);

  // 名称解析：请求型操作带内联 busy 反馈；失败仅在长表工具栏区域提示重试。
  function fetchNames() {
    if (!plan || !profile) return;
    const current = ++nameTicket.current;
    setNamesLoading(true); setNamesError("");setNameMap({});
    buildNameMap(plan)
      .then(map => { if (current === nameTicket.current) { setNameMap(map); setNamesLoading(false); } })
      .catch(error => { if (current === nameTicket.current) { setNameMap({}); setNamesError(error.message || "名称解析失败"); setNamesLoading(false); } });
  }

  useEffect(() => {
    if (!plan || !profile) {++nameTicket.current;return;}

    fetchNames();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [plan?.id,plan?.current_version,profile?.id,snapshot?.digest]);

  async function rowAction(action,accepted=null,forcePreview=false) {
    if (!plan || busy) return;
    const actions=Array.isArray(action)?action:[action];
    const preview=!accepted && (forcePreview || Array.isArray(action)||["sort","remove","insert"].includes(action.op)
      || action.op==="move" && Math.abs(versionOf(plan).items.findIndex(i=>i.plan_id===action.plan_id)+1-action.position)>1);
    setBusy(true);
    try {
      const result=await client.changes(plan.id,{...(accepted?.binding||binding),expected_version:accepted?.version??plan.current_version,actions,preview_only:preview,confirm:!!accepted});
      if(confirmationNeeded(result)){
        setChangePreview({binding,version:plan.current_version,actions,summary:result.summary,diff:result.preview});return;
      }
      setRetryIntent(null);
      edited(result.plan);
      setChangePreview(null);
      notify(result.summary || "已更新方案。",false);
    }catch(e){
      setChangePreview(null);
      if(e.status===409){
        setRetryIntent({id:plan.id,actions});
        notify("版本已变化，请核对后重新预览。",true);
        await reloadPlan(plan.id);
      }else notify(e.message,true);
    }finally{setBusy(false)}
  }

  async function startRestore(targetVersion,mode="restore") {
    setBusy(true);
    try {
      const result = await client.restore(plan.id, { ...binding,expected_version: plan.current_version, target_version: targetVersion, confirm: false });
      setRestorePreview({mode,binding,version:plan.current_version,target_version: targetVersion, diff: result.preview, summary: result.summary });
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  async function confirmRestore() {
    setBusy(true);
    try {
      const result = await client.restore(plan.id, { ...restorePreview.binding,expected_version: restorePreview.version, target_version: restorePreview.target_version, confirm: true });
      edited(result.plan,restorePreview.mode);
      setRestorePreview(null);
      notify(result.summary || "已恢复版本。", false);
    } catch (error) {
      if (error.status === 409) { notify("版本冲突，已刷新。", true); await reloadPlan(plan.id); }
      else notify(error.message, true);
      setRestorePreview(null);
    } finally { setBusy(false); }
  }

  async function deletePlan(item) {
    if (!window.confirm(`确认删除方案「${item.name}」？此操作不可撤销。`)) return;
    try {
      await client.deletePlan(item.id);
      onPlansChanged();
      if (plan?.id === item.id) onSelectPlan(null);
      notify("方案已删除。", false);
    } catch (error) { notify(error.message, true); }
  }

  const versions = plan ? [...plan.versions].reverse() : [];

  return <div className={"panel-view plan-view"+(wide?" ux-full":"")} aria-label="方案长表">
    <section className="shell-card">
      <header className="shell-card-header"><div><h3>{plan?.name||"我的志愿表"}</h3></div>
        <div className="header-actions">
          {jump && <button onClick={backToReview}>返回审核清单</button>}
          <button className="primary" type="button" disabled={!plan || busy || !versionOf(plan).items.length} onClick={() => onReview()}>审核</button>
          {plan&&<button disabled={!versionOf(plan).items.length} onClick={share}>导出与讨论</button>}
          {plan&&flags.editor&&<button onClick={()=>setWide(!wide)}>{wide?"退出全屏":"全屏编辑"}</button>}
          <button type="button" id="plan-generate-entry" onClick={() => setGenerateOpen(true)}>生成方案</button>
          <button type="button" disabled={plans.length < 1} onClick={() => setCompareOpen(true)}>对比</button>
          <button type="button" disabled={!plan} onClick={() => setCopyOpen(true)}>复制方案</button>
        </div></header>
      {plan&&<p className="ux-current">{plan.year} 年 · {plan.first_subject} · {plan.batch} · {plan.round}　版本 {plan.current_version}　{versionOf(plan).items.length} / 96 条</p>}
      <details open={!plan}><summary>切换或管理方案（{plans.length}）</summary>
      <PlanList plans={plans} planId={plan?.id} onSelect={onSelectPlan} onDelete={deletePlan}
        onGenerate={() => setGenerateOpen(true)} /></details>
    </section>

    {plan ? <>
      {flags.editor && <div className="ux-actions ux-versionbar">
        <button disabled={busy||!undo.length} onClick={()=>startRestore(undo.at(-1),"undo")}>撤销</button>
        <button disabled={busy||!redoStack.length} onClick={()=>startRestore(redoStack.at(-1),"redo")}>重做</button>
        <button disabled={busy} onClick={()=>rowAction({op:"sort",by:"tier"})}>按档位重排</button>
        <span className="muted">每次确认生成一个新版本</span>
      </div>}
      {plan.id===retryIntent?.id && <div role="alert" className="ux-actions">原操作尚未执行
        <button disabled={busy} onClick={()=>rowAction(retryIntent.actions,null,true)}>按当前版本重新预览</button>
        <button onClick={()=>setRetryIntent(null)}>放弃修改</button></div>}
      <LongTable sources={sources} jump={jump} answer={answer} key={plan.id} plan={plan} nameMap={nameMap} namesLoading={namesLoading} namesError={namesError}
        onRetryNames={fetchNames} search={search} setSearch={setSearch} onRow={rowAction} busy={busy} />
      <section className="shell-card">
        <header className="shell-card-header"><h3>版本历史</h3><span className="pill">{versions.length} 个版本</span></header>
        <ul className="version-list">
          {versions.map(version => <li key={version.version} className={version.version === plan.current_version ? "current" : ""}>
            <div><strong>版本 {version.version}</strong><span className="muted">{fmtTime(version.created_at)} · {version.items.length} 条</span>
              <p className="muted">{version.change_summary || "无变更摘要"}</p></div>
            {version.version !== plan.current_version &&
              <button type="button" disabled={busy} onClick={() => startRestore(version.version)}>恢复此版本</button>}
          </li>)}
        </ul>
      </section>
    </> : plans.length > 0 ? <div className="shell-empty">
      <span>选择或生成一份方案以查看 96 行志愿长表。</span>
      <button type="button" className="primary" onClick={() => setGenerateOpen(true)}>生成新方案</button>
    </div> : null}

    <Drawer opened={!!(changePreview || restorePreview)} onClose={()=>{if(!busy){setChangePreview(null);setRestorePreview(null)}}} title="确认方案变更" labelId="ux-preview-title" subtitle="确认后生成一个新版本">
      {changePreview&&<section className="shell-card">
        <h3>{changePreview.summary}</h3><DiffView diff={changePreview.diff}/>
        <button className="primary" disabled={busy} onClick={()=>rowAction(changePreview.actions,changePreview)}>确认修改</button>
        <button disabled={busy} onClick={()=>setChangePreview(null)}>取消</button>
      </section>}
    {restorePreview && <section className="shell-card restore-preview">
      <header className="shell-card-header"><h3>恢复预览</h3><span className="pill">待确认</span></header>
      <p className="muted">{restorePreview.summary}</p>
      <DiffView diff={restorePreview.diff} />
      <div className="card-actions">
        <button className="primary" type="button" disabled={busy} onClick={confirmRestore}>确认恢复</button>
        <button type="button" disabled={busy} onClick={() => setRestorePreview(null)}>取消</button>
      </div>
    </section>}

    </Drawer>
    <GenerateDialog context={context} onContext={onContext} goCandidates={goCandidates} opened={generateOpen} onClose={() => setGenerateOpen(false)} rules={rules} profile={profile}
      notify={notify} onCreated={(newPlan, report) => { onPlansChanged(); onSelectPlan(newPlan.id); onPlanChanged(newPlan); notify(`已生成「${newPlan.name}」，共 ${report.generated} 条。`, false); }} />
    <CopyDialog opened={copyOpen} onClose={() => setCopyOpen(false)} plan={plan} notify={notify}
      onCopied={newPlan => { setCopyOpen(false); onPlansChanged(); onSelectPlan(newPlan.id); onPlanChanged(newPlan); notify("已复制方案。", false); }} />
    <CompareDialog opened={compareOpen} onClose={() => setCompareOpen(false)} plans={plans} notify={notify} />
  </div>;
}
