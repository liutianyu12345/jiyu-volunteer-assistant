import {useState} from "react";
import {client} from "./api.js";
import {SourceLinks, fmtTime} from "./shared.jsx";
import {flags} from "./Experience.jsx";

const tags=["优先考虑","可以接受","备选","不考虑"];
function favoriteBody(record){
  const {batch,round,snapshot_id,tag,note,plan_id}=record;
  return {batch,round,snapshot_id,tag,note,plan_id};
}
function scopeKey({profile,context,snapshot}) {
  return JSON.stringify([profile.year,profile.first_subject,context.batch,context.round,snapshot?.digest]);
}
export function Star({item,collection}){
  const [busy,setBusy]=useState(false);
  if(!flags.favorites)return null;
  const {profile,context,snapshot,favorites,refresh,notify}=collection;
  const existing=favorites.find(x=>x.key===scopeKey(collection)&&x.plan_id===item.plan.plan_id);
  async function toggle(){
    setBusy(true);
    try{
      if(existing){
        if(existing.note && !window.confirm("同时移除此收藏的私人备注？"))return;
        await client.unfavorite(profile.id,existing.key,existing.plan_id);
      }else await client.favorite(profile.id,{plan_id:item.plan.plan_id,...context,snapshot_id:snapshot.digest});
      await refresh();
    }catch(e){notify(e.message,true)}finally{setBusy(false)}
  }
  return <button aria-pressed={!!existing} type="button" disabled={busy} onClick={toggle}>{existing?"已收藏":"收藏"}</button>
}

export function candidateAction(item,plan,context) {
  if(item.eligibility==="禁报")return "禁止加入";
  if(!plan||plan.batch!==context.batch||plan.round!==context.round)return "选择同批次方案";
  const rows=plan.versions.at(-1).items;
  const i=rows.findIndex(r=>r.plan_id===item.plan.plan_id);
  if(i!==-1)return "已在第 "+(i+1)+" 位";
  return rows.length>=96?"方案已满":"";
}

function FavoriteEditor({entry,sources,stale,mutate,disabled,picked,toggle}) {
  const {candidate:c}=entry;
  const p=c.plan;
  const [note,setNote]=useState(entry.note);
  const [tag,setTag]=useState(entry.tag);
  return <article className="shell-card ux-save">
    <div className="ux-heading"><label><input type="checkbox" checked={picked} disabled={disabled||stale} onChange={toggle}/>
      <strong>{p.college}　{p.major}</strong></label><span className="pill">{stale?"历史记录 · 请重新查询":c.eligibility}</span></div>
    <p className="muted">{entry.year} {entry.first_subject} · {entry.batch} {entry.round}　{p.college_code} / {p.major_code}　{p.city || "城市待核"}　{p.tuition==null?"学费待核":p.tuition+" 元/年"}</p>
    <div className="ux-actions">
      <select aria-label="收藏标签" value={tag} onChange={e=>setTag(e.target.value)}>{tags.map(t=><option key={t}>{t}</option>)}</select>
      <input className="ux-note" aria-label="私人备注" maxLength={500} placeholder="添加私人备注" value={note} onChange={e=>setNote(e.target.value)}/>
      <button disabled={disabled||stale||tag===entry.tag&&note===entry.note} onClick={()=>mutate({...favoriteBody(entry),tag,note})}>保存备注</button>
      <button disabled={disabled} onClick={()=>mutate(null)}>取消收藏</button>
    </div>
    <SourceLinks sources={sources} ids={stale?[]:c.source_ids}/>
    <small className="muted">快照 {entry.snapshot_id.slice(0,8)}　收藏于 {fmtTime(entry.updated_at)}</small>
  </article>
}

function CompareTable({rows,sources,replace,options,remove}){
  const years=[...new Set(rows.flatMap(item=>item.reference?.per_year.map(y=>y.year)||[]))].sort();
  function trend(candidate) {
    const annual = candidate.reference?.per_year || [];
    return years.map((year,index)=>{
      const current = annual.find(x=>x.year===year);
      const prior = annual.find(x=>x.year===year-1);
      const change = current?.rank!=null && prior?.rank!=null ? current.rank-prior.rank : null;
      if(!index || year!==years[index-1]+1 || change==null)return null;
      return <p key={year}>{year-1}→{year}　位次{change===0?"持平":change<0?"前移 "+(-change):"后移 "+change}</p>;
    }).filter(Boolean);
  }
  const fields=[
    ["院校与专业",c=> <><strong>{c.plan.college}</strong><p>{c.plan.major}</p>{c.plan.college_code} · {c.plan.major_code}</>],
    ["地点与学制",c=>[c.plan.city,c.plan.campus,c.plan.duration].filter(Boolean).join(" · ")||"暂无数据"],
    ["选科要求",c=>[c.plan.first_subject,c.plan.elective_rule.type,...c.plan.elective_rule.subjects].join(" ")],
    ["资格",c=><>{c.eligibility}　{[...c.blocked_reasons,...c.pending_reasons].join("；")}</>],
    ["计划数",c=>c.plan.quota!=null?c.plan.quota+" 人":"暂无数据"],
    ["每年学费",c=>c.plan.tuition==null?"暂无数据":c.plan.tuition+" 元"],
    ...years.map(year=>[year+" 年专业参考", c=>{
      const e=c.reference?.per_year.find(v=>v.year===year);
      return e?<>{e.min_score!=null?e.min_score+" 分":"分数缺失"}<br/>位次 {e.rank??e.rank_low??"暂无数据"}<br/>{e.basis}<SourceLinks ids={[e.source_id,e.rank_source_id]} sources={sources}/></>:"暂无数据";
    }]),
    ["相邻年度专业位次",c=>{const moves=trend(c);return moves.length?moves:"缺少连续年度数据"}],
    ["院校级参考",c=>c.college_history.length===0?"暂无数据":c.college_history.map((h,i)=><p key={i}>{h.year} 年　{h.min_score??"—"} 分　位次 {h.rank??"—"}<SourceLinks ids={[h.source_id]} sources={sources}/></p>)],
    ["偏好和限制",c=><>{[...c.hit_conditions,...c.matched_soft].join("；")||"暂无匹配依据"}<SourceLinks ids={c.source_ids} sources={sources}/></>]
  ];
  const [column,setColumn]=useState(0);
  return <section className="shell-card">
    <div className="ux-heading"><h3>专业对比</h3><span className="muted">历史记录仅作参考，空缺年度不推算</span></div>
    <label className="compare-narrow">对比对象<select value={Math.min(column,rows.length-1)} onChange={e=>setColumn(Number(e.target.value))}>{rows.map((c,i)=><option key={c.plan.plan_id} value={i}>{c.plan.college} / {c.plan.major}</option>)}</select></label>
    <table className="ux-compare"><thead><tr><th>对比项目</th>{rows.map((c,i)=><th key={c.plan.plan_id} className={i===Math.min(column,rows.length-1)?"show-here":""}>
      <select aria-label={"替换第"+(i+1)+"列"} value={c.plan.plan_id} onChange={e=>replace(i,e.target.value)}>{options.filter(o=>o.plan_id===c.plan.plan_id||!rows.some(r=>r.plan.plan_id===o.plan_id)).map(o=><option key={o.plan_id} value={o.plan_id}>{o.candidate.plan.college} · {o.candidate.plan.major}</option>)}</select>
      <button onClick={()=>remove(i)}>移除</button></th>)}</tr></thead>
      <tbody>{fields.map(([label,cell])=><tr key={label}><th>{label}</th>{rows.map((r,i)=><td key={r.plan.plan_id} className={i===Math.min(column,rows.length-1)?"show-here":""}>{cell(r)}</td>)}</tr>)}</tbody>
    </table></section>
}

export function Favorites(props) {
  const {profile,context,snapshot,notify,favorites,refresh,plans,plan,onPlanChanged,openPlan,goCandidates,error}=props;
  const [ids,choose]=useState([]);
  const [exclude,hide]=useState(false);
  const [comparison,show]=useState([]);
  const [busy,setBusy]=useState(false);
  const [target,setTarget]=useState(null);
  const [msg,setMsg]=useState("");
  const selected=ids.map(id=>favorites.find(x=>x.plan_id===id && isCurrent(x))).filter(Boolean);
  function isCurrent(x){return x.key===scopeKey(props)&&x.profile_version===profile.version}
  const options=favorites.filter(x=>isCurrent(x)&&(!exclude||x.tag!=="不考虑"));
  const targets=plans.filter(p=>p.batch===context.batch&&p.round===context.round&&p.first_subject===profile.first_subject);
  const dest=targets.find(p=>p.id===(target??plan?.id));
  const free=96-(dest?.versions.at(-1).items.length||0);
  const duplicate=selected.filter(x=>dest?.versions.at(-1).items.some(r=>r.plan_id===x.plan_id));
  function change(next){choose(next);show([]);setMsg("")}
  async function perform(fn){
    if(busy)return;
    setBusy(true);setMsg("");
    try{await fn()}catch(e){setMsg(e.message)}finally{setBusy(false)}
  }
  async function compare(next=selected){
    const result=await client.compareCandidates(profile.id,next.map(favoriteBody));
    choose(next.map(x=>x.plan_id));show(result.items);
  }
  async function add(create){
    if(selected.some(x=>!isCurrent(x)||x.candidate.eligibility==="禁报"))throw Error("请移除不符合条件的项目或重新核验。");
    const pending=selected.some(x=>x.candidate.eligibility==="待核验");
    const list=selected.map(x=>x.candidate.plan);
    const items=list.map(({plan_id,college_code,major_code})=>({plan_id,college_code,major_code}));
    const actions=items.map(item=>({op:"insert",item,accept_pending:pending}));
    const body={actions,profile_version:profile.version,snapshot_id:snapshot.digest,expected_version:dest?.current_version,confirm:pending};
    if(!create)await client.changes(dest.id,{...body,preview_only:true});
    const summary=list.map((v,i)=>((create?0:96-free)+1+i)+"　"+v.college+" · "+v.major).join("\n");
    if(!window.confirm((create?"创建自选方案":dest.name+" 第 "+dest.current_version+" 版")+"\n"+summary+
       (pending?"\n确认将待核验条目仅用于讨论？":"\n确认加入？")))return;
    const result=create?await client.manualPlan({...context,profile_id:profile.id,profile_version:profile.version,
      snapshot_id:snapshot.digest,items,accept_pending:pending}):await client.changes(dest.id,{...body,confirm:true});
    onPlanChanged(result.plan);openPlan();
  }
  return <div className="panel-view ux-stack">
    <div className="ux-heading"><h2>我的收藏 <small>{favorites.length}</small></h2><button onClick={goCandidates}>继续选校</button></div>
    {error&&<p role="alert">{error} <button onClick={refresh}>重试</button></p>}
    <section className="shell-card"><div className="ux-heading"><strong>{profile.first_subject}　{context.batch} · {context.round}</strong>
      <label><input type="checkbox" checked={exclude} onChange={e=>{hide(e.target.checked);change([])}}/> 隐藏“不考虑”</label></div>
      <div className="ux-actions">
        <select aria-label="加入目标" value={dest?.id||""} onChange={e=>setTarget(e.target.value)}><option value="" disabled>选择同批次方案</option>
          {targets.map(p=><option key={p.id} value={p.id}>{p.name} · 第 {p.current_version} 版</option>)}</select>
        <button disabled={busy||selected.length<2||selected.length>4} onClick={()=>perform(()=>compare())}>对比（{selected.length}/4）</button>
        <button disabled={busy||!selected.length||selected.length>96} onClick={()=>perform(()=>add(true))}>从所选新建</button>
        <button className="primary" disabled={busy||!dest||!selected.length||selected.length>free||!!duplicate.length} onClick={()=>perform(()=>add(false))}>加入目标方案</button></div>
      <p className="muted">{dest?"还可加入 "+free+" 条，已在表内 "+duplicate.length+" 条。":"可先从收藏新建方案。"} 勾选同批次、同轮次的 2–4 项对比。</p>
      {msg&&<p role="alert">{msg}</p>}
    </section>
    {comparison.length>=2&&<CompareTable rows={comparison} sources={props.sources} options={options}
      replace={(i,id)=>perform(()=>compare(selected.map((x,j)=>j===i?options.find(v=>v.plan_id===id):x)))}
      remove={i=>{choose(ids.filter((_,j)=>i!==j));show(comparison.filter((_,j)=>j!==i))}}/>}
    {!favorites.length&&!error&&<div className="shell-empty"><h3>先把感兴趣的专业放在这里</h3><button onClick={goCandidates}>去查院校与专业</button></div>}
    {favorites.filter(x=>!exclude||x.tag!=="不考虑").map(entry=>{
      const key=entry.key+entry.plan_id;
      return <div key={key}>
        <FavoriteEditor entry={entry} sources={props.sources} stale={!isCurrent(entry)} disabled={busy} picked={isCurrent(entry)&&ids.includes(entry.plan_id)}
          toggle={()=>change(ids.includes(entry.plan_id)?ids.filter(v=>v!==entry.plan_id):[...ids,entry.plan_id])}
          mutate={value=>perform(async()=>{if(value)await client.favorite(profile.id,value);
            else {await client.unfavorite(profile.id,entry.key,entry.plan_id);change(ids.filter(id=>id!==entry.plan_id))}
            await refresh();
          })}/>
        {!isCurrent(entry)&&<button onClick={()=>{props.onContext(entry);goCandidates()}}>切换范围，重新查询</button>}
      </div>})}
  </div>
}
