// 河北候选查询面板：顶部一条筛选栏（批次/轮次/关键词/资格状态/结果数）、
// 共用加载/空/失败状态、分页、历史参考与来源详情、加入方案。
import { useEffect, useRef, useState } from "react";
import {Star,candidateAction} from "./Favorites.jsx";
import { Search } from "lucide-react";
import { client } from "./api.js";
import { EligibilityBadge, SourceLinks, TierBadge, fmt } from "./shared.jsx";
import "./panels.css";

function ratioText(ratio) {
  if (ratio == null) return "—";
  return (ratio >= 0 ? "+" : "") + (ratio * 100).toFixed(1) + "%";
}

// 列表行统一呈现：行内只留代号+名称+资格（可填/待核验/禁报）+档位；
// 资格理由、选科要求、位次参考与资料出处全部收进详情展开（.shell-details）。
function CandidateRow({ collection,why,item, sources, canAdd, adding, onInsert }) {
  const { plan, reference } = item;
  const reasons = [...(item.blocked_reasons || []), ...(item.pending_reasons || [])];
  const years = reference?.years || [];
  return <article className="candidate">
    <div className="candidate-head">
      <code className="codes">{plan.college_code}·{plan.major_code}</code>
      <div className="candidate-name"><strong>{plan.college}</strong><span>{plan.major}</span></div>
      <EligibilityBadge value={item.eligibility} />
      <TierBadge tier={item.tier} />
    </div>
    <div className="ux-metrics">
      <span>{plan.city||plan.province_of_college||"地点待核"}</span>
      <span>{plan.tuition==null?"学费待核":fmt(plan.tuition)+" 元/年"}</span>
      <span>{reference?.reference_rank?"历史参考位次 "+fmt(reference.reference_rank):"位次参考不足"}</span>
    </div>
    <details className="shell-details candidate-details">
      <summary>详情与资料出处</summary>
      {reasons.length > 0 && <ul className="reason-list">{reasons.map((reason, index) => <li key={index}>{reason}</li>)}</ul>}
      {reference && <div className="reference-line">
        <span className="rank-line">历史参考 {years.length ? years[0] + "–" + years[years.length - 1] : "无年度"}
          {reference.reference_rank != null && " · 参考位次 " + fmt(reference.reference_rank)}
          {reference.ratio != null && " · 比例 " + ratioText(reference.ratio)}</span>
        {!reference.sufficient && <span className="badge sev sev-risk">参考不足</span>}
      </div>}
      <p className="muted candidate-meta">
        {plan.city || plan.province_of_college || "—"} · {plan.plan_nature} · 计划 {plan.quota ?? "缺失"} 人
        {plan.tuition != null && " · 学费 " + fmt(plan.tuition) + " 元/年"} · {plan.duration}
        {plan.elective_rule && plan.elective_rule.type !== "无要求" && " · 选科 " + plan.elective_rule.type + "（" + (plan.elective_rule.subjects || []).join("、") + "）"}
      </p>
      {reference && <p className="muted">{reference.basis}{reference.volatility ? " · " + reference.volatility : ""}</p>}
      {item.matched_soft?.length > 0 && <p className="muted">命中偏好：{item.matched_soft.join("、")}</p>}
      {item.hit_conditions?.length > 0 && <p className="muted">{item.hit_conditions.join("；")}</p>}
      <div className="candidate-sources">
        <SourceLinks ids={[...(item.source_ids || []), ...(reference?.source_ids || [])]} sources={sources} />
      </div>
    </details>
    <div className="card-actions">
      <Star item={item} collection={collection}/>
      {why&&<small className="muted">{why}</small>}
      <button type="button" className="primary" disabled={!canAdd || adding || item.eligibility==="禁报"}
        onClick={() => onInsert(item)}>
        {adding ? "加入中…" : item.eligibility==="禁报"?"禁止加入":item.eligibility==="待核验"?"加入讨论稿":"加入方案"}
      </button>
      {item.eligibility!=="可填" && <span className="muted">{reasons.join("；").replace("资格能力未启用","暂无法核验资格")}</span>}
    </div>
  </article>;
}

export function Candidates({ collection,context,onContext,cache,goPlan,profile, plan, rules, sources, onInsert, notify }) {
  const { batch, round } = context;
  const cacheKey = [batch,round].join("|");
  if(!cache.has(profile.id)) cache.set(profile.id, new Map());
  const saved = cache.get(profile.id);
  const previous = saved.get(cacheKey);
  const [keyword, setKeyword] = useState(previous?.keyword || "");
  const [eligibility, setEligibility] = useState(previous?.eligibility || "");
  const [page, setPage] = useState(previous?.page || 1);
  const scroll = useRef(previous?.top || 0);
  const setRound = round => onContext({batch,round});
  const setBatch = batch => onContext({batch,round});
  useEffect(()=>{
    const pane=document.querySelector(".panel-scroll");
    const track=()=>{scroll.current=pane.scrollTop};
    pane.addEventListener("scroll",track);
    return ()=>pane.removeEventListener("scroll",track);
  },[]);
  useEffect(()=>{saved.set(cacheKey,{keyword,eligibility,page,get top(){return scroll.current}})},[keyword,eligibility,page]);
  const [result, setResult] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [addingId, setAddingId] = useState(null);
  const ticket = useRef(0);

  useEffect(() => {
    const rounds = rules?.batches?.[batch]?.rounds || [];
    if (!rounds.includes(round)) setRound(rounds[0] || "集中填报");
  }, [batch, rules]);

  useEffect(() => () => { ticket.current += 1; }, []);

  const ready = Boolean(profile?.first_subject);

  // 查询：最新请求生效（ticket）；失败只在列表区域提示重试。
  async function search(nextPage = 1, overrides = {}) {
    if (!ready) return;
    const current = ++ticket.current;
    setPending(true); setError("");
    const kw = overrides.keyword !== undefined ? overrides.keyword : keyword;
    const elig = overrides.eligibility !== undefined ? overrides.eligibility : eligibility;
    try {
      const data = await client.candidates({
        profile_id: profile.id, batch, round, page: nextPage, page_size: 20,
        keyword: kw.trim(), eligibility: elig || null,
      });
      if (current === ticket.current) { setResult(data); setPage(nextPage); }
    } catch (failure) {
      if (current === ticket.current) setError(failure.message || "查询失败");
    } finally {
      if (current === ticket.current) setPending(false);
    }
  }

  // 进入/切换批次轮次/切换档案时内联加载首批结果。
  useEffect(() => {
    ticket.current=0;
    if (ready) void search(page).then(()=>requestAnimationFrame(()=>{if(ticket.current===1)document.querySelector(".panel-scroll")?.scrollTo({top:scroll.current})}));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ready, batch, round, profile?.id]);

  function clearFilters() {
    setKeyword(""); setEligibility("");
    void search(1, { keyword: "", eligibility: "" });
  }

  async function insert(item) {
    setAddingId(item.plan.plan_id);
    try { await onInsert(item); }
    catch (error) { notify(error.message, true); }
    finally { setAddingId(null); }
  }

  const totalPages = result ? Math.max(1, Math.ceil(result.total / result.page_size)) : 1;

  return <div className="panel-view candidates-view" aria-label="河北候选查询">
    <section className="shell-card">
      <header className="shell-card-header">
        <div><h3>候选查询</h3>
          <p className="muted">{profile?.year || 2026} 年 · 河北 · {profile?.first_subject || "未选科"}</p></div>
        <span className="pill">内置回放</span>
      </header>
      {!ready && <div className="shell-empty">请先在档案中确认首选科目（物理/历史），再查询候选。</div>}
      {collection.plans.length>0 && <label className="ux-target">目标方案
        <select value={plan?.id||""} onChange={e=>collection.selectPlan(e.target.value)}>
          <option value="" disabled>选择同批次方案</option>
          {collection.plans.map(p=><option key={p.id} value={p.id} disabled={p.round!==round||p.batch!==batch||p.first_subject!==profile.first_subject}>
            {p.name} · {p.batch} · {p.round} · 第 {p.current_version} 版</option>)}
        </select></label>}
      <form className="shell-toolbar candidate-toolbar" onSubmit={event => { event.preventDefault(); void search(1); }}>
        <select aria-label="批次" value={batch} onChange={event => { setBatch(event.target.value); setResult(null); }}>
          {Object.keys(rules?.batches || { 本科批: {} }).map(name => <option key={name}>{name}</option>)}
        </select>
        <select aria-label="轮次" value={round} onChange={event => { setRound(event.target.value); setResult(null); }}>
          {(rules?.batches?.[batch]?.rounds || ["集中填报"]).map(name => <option key={name}>{name}</option>)}
        </select>
        <input type="search" value={keyword} maxLength={80} placeholder="院校 / 专业 / 城市" aria-label="关键词"
          onChange={event => setKeyword(event.target.value)} />
        <select aria-label="资格状态" value={eligibility} onChange={event => setEligibility(event.target.value)}>
          <option value="">全部</option><option>可填</option><option>禁报</option><option>待核验</option>
        </select>
        <button className="primary" type="submit" disabled={!ready || pending}>
          <Search size={16} aria-hidden="true" /> {pending ? "查询中…" : "查询候选"}
        </button>
        <span className="shell-result-count" role="status">
          {result ? `已显示 ${fmt(result.items.length)} 项／共 ${fmt(result.total)} 项` : "暂无结果"}
        </span>
      </form>
      {ready && <p>{plan && plan.batch===batch && plan.round===round ? "加入到 "+plan.name+" · 版本 "+plan.current_version : <button onClick={goPlan}>选择同批次方案</button>}</p>}
      {result?.rank_basis && <p className="muted">位次口径：{result.rank_basis}</p>}
    </section>

    {!plan&&<p className="muted">先收藏感兴趣的专业，可从「我的收藏」创建自选方案。</p>}
    <section className="shell-card candidate-results" aria-label="候选结果">
      {pending && <div className="shell-loading" role="status">正在查询候选，请稍候…</div>}
      {!pending && error && <div className="shell-retry" role="alert">
        <span>查询失败：{error}</span>
        <button type="button" onClick={() => void search(page)}>重试</button>
      </div>}
      {!pending && !error && !result && <div className="shell-empty">
        <span>设置批次/轮次与关键词后查询候选。</span>
        <button type="button" className="primary" disabled={!ready} onClick={() => void search(1)}>立即查询</button>
      </div>}
      {!pending && !error && result && <>
        {result.items.length ? <div className="candidate-list">
          {result.items.map(item =>
            <CandidateRow collection={collection} why={candidateAction(item,plan,context)} key={item.plan.plan_id} item={item} sources={sources}
              canAdd={!candidateAction(item,plan,context) && plan?.first_subject===profile.first_subject && !addingId} adding={addingId === item.plan.plan_id} onInsert={insert} />)}
        </div> : <div className="shell-empty">
          <span>当前条件下暂无候选，可调整关键词或资格筛选。</span>
          <button type="button" onClick={clearFilters}>清空筛选并重新查询</button>
        </div>}
        {result.total > result.page_size && <nav className="pagination" aria-label="候选分页">
          <button type="button" disabled={pending || page <= 1} onClick={() => void search(page - 1)}>上一页</button>
          <span>{page} / {totalPages}</span>
          <button type="button" disabled={pending || page >= totalPages} onClick={() => void search(page + 1)}>下一页</button>
        </nav>}
      </>}
    </section>
  </div>;
}
