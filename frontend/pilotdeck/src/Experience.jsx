import {useState,useEffect,useRef} from "react";
import {ArrowRight, ArrowUpRight, BookOpen} from "lucide-react";
import {client} from "./api.js";
import {reviewMessage} from "./experienceState.mjs";
import {shortDigest, fmtTime, Drawer,SourceLinks} from "./shared.jsx";

export const flags = Object.fromEntries(["home","favorites","editor","grouped"].map(id=>
  [id,localStorage.getItem("jiyu.ux."+id)!=="off"]));

export function Scope({context, onContext,rules}){
  const {batch,round}=context;
  return <div className="scope">
    <label>批次<select value={batch} onChange={e=>onContext({batch:e.target.value,round})}>
      {Object.keys(rules?.batches || {}).map(k=><option key={k}>{k}</option>)}</select></label>
    <label>轮次<select value={round} onChange={e=>onContext({batch,round:e.target.value})}>
      {rules?.batches?.[batch]?.rounds.map(r=><option key={r}>{r}</option>)}</select></label>
  </div>
}

export function ExportOptions({plan, onExport, notify, opened, onClose}){
  const [format,setFormat]=useState("xlsx");
  const [hide,setHide]=useState(true);
  const [draft,setDraft]=useState(true);
  const [preview,setPreview]=useState(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  useEffect(()=>{setPreview(null);setError("")},[opened,format,hide,draft,plan.id,plan.current_version]);
  async function prepare(){
    setBusy(true);setError("");
    try{
      setPreview(await client.exportPreview({plan_id:plan.id,version:plan.current_version,
        format,anonymized:true,hide_scores:hide,draft}));
    }catch(e){setError(e.message)}finally{setBusy(false)}
  }
  return <Drawer opened={opened} onClose={onClose} title="导出与家长讨论" labelId="share-title" subtitle="本地生成匿名文件，正式填报由本人复核并提交">
    <div className="ux-stack">
      <label>文件格式 <select disabled={busy} value={format} onChange={e=>setFormat(e.target.value)}>
        <option value="xlsx">Excel</option><option value="pdf">PDF</option><option value="both">Excel 和 PDF</option></select></label>
      <label><input disabled={busy} type="checkbox" checked={draft} onChange={e=>setDraft(e.target.checked)}/> 家长讨论稿标识</label>
      <label><input disabled={busy} type="checkbox" checked={hide} onChange={e=>setHide(e.target.checked)}/> 隐藏成绩和位次信息</label>
      <p className="muted">文件省略昵称、自定义名称和私人备注。保存前请核对版本。</p>
      {error&&<span role="alert">{error}</span>}
      {preview ? <section className="shell-card">
        <h3>{preview.discussion_draft?"匿名讨论稿":"匿名核对表"}　{preview.rows} 条</h3>
        <p>第 {preview.version} 版　{preview.status}　{preview.formats.join(" / ")}</p>
        <p className="muted">{plan.batch} · {plan.round} · {plan.first_subject}</p>
        <p>{preview.hide_scores?"隐藏总分与位次":"文件将包含本人已确认的总分与位次"}</p>
        {plan.versions.at(-1).items.slice(0,3).map((r,i)=><p key={r.plan_id}>{i+1}　{r.college_code} · {r.major_code}　{r.tier || "未分档"}</p>)}
        <button className="primary" disabled={busy} onClick={async()=>{setBusy(true);try{await onExport(preview);setPreview(null)}catch(e){notify(e.message,true)}finally{setBusy(false)}}}>选择保存位置</button>
      </section>:<button className="primary" disabled={busy} onClick={prepare}>{busy?"正在校验…":"预览匿名文件"}</button>}
    </div>
  </Drawer>
}

export function HomePage({profile,plan,review,selectView,plans,context,onContext,rules,meta,exportPlan,composer,loading,error,retry,selectPlan}){
  const [draft,setDraft]=useState(null);
  const [issue,setIssue]=useState("");
  const [attempt,refresh]=useState(0);
  useEffect(()=>{
    let live=true;
    client.draft(profile.id).then(x=>{if(live){setDraft(x.draft);setIssue("")}}).catch(e=>{if(live)setIssue(e.message)});
    return ()=>{live=false};
  },[profile.id,attempt]);
  const missing=[!profile.first_subject&&"首选科目",profile.electives.length!==2&&"两门再选科目",
    (!profile.score?.confirmed&&!profile.rank?.confirmed || profile.rank&&!profile.rank.confirmed || profile.score&&!profile.score.confirmed)&&"成绩或位次"].filter(Boolean);
  const version=plan?.versions.at(-1);
  const rows=version?.items||[];
  const blocked=review?.items.filter(i=>["阻断","待核验","风险"].includes(i.severity))||[];
  const impacted=new Set(blocked.map(x=>x.row).filter(Boolean)).size;
  const stale=reviewMessage(review,plan,profile,meta);
  const distribution=["冲","稳","保","垫"].map(t=>t+" "+rows.filter(r=>r.tier===t).length).join("　");
  const [title,detail,action,target]= draft?["继续上次的建档","还有草稿待本人核对","恢复考生档案","profile"]:
    missing.length?["先补齐考生档案","还需核对"+missing.join("、")+"。单科与体检可随后补充。","完善考生档案","profile"]:
    !rows.length?["挑选想读的院校与专业","可先收藏感兴趣的专业，也可以按档案偏好生成方案。","查询院校与专业","candidates"]:
    stale?["审核报告需要更新",stale,"重新审核","review"]:
    !review?["继续编辑志愿表",distribution+"　最近编辑 "+fmtTime(version.created_at),"继续编辑志愿表","plan"]:
    blocked.length?["核对审核结果",blocked.length+" 项提示，涉及 "+impacted+" 条志愿。全局检查单列。","处理问题","review"]:
    ["准备导出核对表","第 "+plan.current_version+" 版　已完成检查，请本人核对招生计划。","导出核对表","export"];
  return <div className="panel-view ux-home">
    <div className="ux-heading"><div><h2>{profile.label}的志愿规划</h2>
      <p className="muted">{[profile.year+" 年河北",profile.first_subject,...profile.electives,
        profile.score&&profile.score.value+" 分"+(!profile.score.confirmed?"（待确认）":""),
        profile.rank&&"位次 "+Number(profile.rank.value).toLocaleString()+(!profile.rank.confirmed?"（待确认）":"")].filter(Boolean).join("　")}</p></div>
      <Scope {...{context,onContext,rules}}/></div>
    <section className="shell-card ux-hero">
      <p className="ux-kicker">{plan?.name||"我的填报进度"}　{rows.length} / 96 条</p>
      <h2>{loading?"正在读取方案…":title}</h2>
      {error||issue?<div role="alert">{error||issue} <button onClick={()=>{refresh(n=>n+1);retry()}}>重试</button></div>:<>
        <p>{detail}</p>
        <div className="ux-actions">
          <button className="primary" disabled={loading} onClick={()=>target==="export"?exportPlan():selectView(target)}>{action} <ArrowRight size={16}/></button>
          {target==="candidates" && <button onClick={()=>selectView("plan")}>按偏好生成方案</button>}
        </div></>}
    </section>
    <section><h3>问志愿顾问</h3><div className="home-input">{composer}</div></section>
    {!!plans.length && <section><header className="ux-heading"><h3>最近方案</h3><button onClick={()=>selectView("plan")}>全部方案</button></header>
    {plans.slice(0,3).map(p=><button key={p.id} className="ux-recent" onClick={async()=>{if(await selectPlan(p.id))selectView("plan")}}>
      <BookOpen size={18}/><strong>{p.name}</strong><span>{p.batch} · {p.round}　{p.versions.at(-1).items.length} 条</span><ArrowUpRight size={16}/></button>)}</section>}
    <p className="muted">内置回放　{shortDigest(meta?.snapshot?.digest)}　{fmtTime(meta?.snapshot?.last_checked)}　模拟演练与正式填报分开进行。</p>
  </div>
}

export function PersonalSettings({settingsRef,profile, openModel, selectView, large, toggle}){
  const [options,setOptions] = useState(flags);
  return <div className="panel-view ux-stack"><h2>系统设置</h2>
    <section className="shell-card"><h3>阅读与显示</h3>
      <label><input type="checkbox" checked={large} onChange={toggle}/> 大字号模式</label>
      <p className="muted">本机保存，适用于 {profile.label} 的页面及对话。</p></section>
    <details className="shell-card"><summary>功能开关（重启应用后生效）</summary>
      {Object.entries({home:"进度首页",favorites:"收藏与对比",editor:"长表高级编辑",grouped:"按原因分组审核"}).map(([key,label])=>
        <label key={key} className="ux-actions"><input type="checkbox" checked={options[key]} onChange={e=>{
          localStorage.setItem("jiyu.ux."+key,e.target.checked?"on":"off");
          setOptions({...options,[key]:e.target.checked});
        }}/>{label}</label>)}
    </details>
    <section className="shell-card"><h3>志愿偏好</h3>
      <p>按城市、专业和学费预算筛选或排序。</p>
      <button onClick={()=>selectView("profile")}>编辑考生偏好</button></section>
    <section className="shell-card"><h3>志愿顾问</h3><p>当前默认使用本地规则，可在对话中切换已启用的模型。</p>
      <button ref={settingsRef} onClick={openModel}>管理模型与连接</button></section></div>
}

export function RowAdvisor({data,advice,sources,plan,onPlanChanged,notify,back,close}){
  const [preview,setPreview]=useState(null);
  const [busy,setBusy]=useState(false);
  const row=advice||data;
  const c=row.selected;
  const other=row.alternatives;
  const stale=plan?.id!==data.plan_id||plan.current_version!==data.version || row.version!==data.version;
  async function simulate(candidate,confirmed=false) {
    setBusy(true);
    try{
      const p=candidate?.plan;
      const actions=[{op:"remove",plan_id:c.plan.plan_id}];
      if(p)actions.push({op:"insert",position:row.row,item:{plan_id:p.plan_id,college_code:p.college_code,major_code:p.major_code},
        accept_pending:candidate.eligibility==="待核验"});
      const result=await client.changes(data.plan_id,{expected_version:data.version,actions,confirm:confirmed,preview_only:!confirmed,
        profile_version:data.profile_version,snapshot_id:data.snapshot_id});
      if(!confirmed){
        setPreview({candidate,summary:result.summary,diff:result.preview});return;
      }
      onPlanChanged(result.plan);notify("已更新到第 "+result.plan.current_version+" 版，请复审。");back();
    }catch(e){setPreview(null);notify(e.message,true)}
    finally{setBusy(false)}
  }
  const evidence=c.reference?.per_year||[];
  return <section className="panel-view ux-stack">
    <header className="ux-heading"><h2>第 {data.row} 条 · 志愿顾问</h2>
      <div className="ux-actions"><button onClick={back}>回到志愿表</button><button onClick={close}>回到普通对话</button></div></header>
    <article className="shell-card">
      <div className="ux-heading"><h3>{c.plan.college} · {c.plan.major}</h3><span className="pill">本地规则 · 第 {data.version} 版</span></div>
      {stale&&<strong role="alert">目标方案已更新，请返回列表重新预览。</strong>}
      <p>{c.eligibility}　{[...c.hit_conditions,...c.blocked_reasons,...c.pending_reasons,...c.matched_soft].join("；")}</p>
      <p>{c.reference?.basis||"缺少同口径参考资料"}　{c.reference?.volatility}</p>
      <p className="muted">{evidence.map(v=>v.year+" 年 "+v.level+" 位次 "+(v.rank??v.rank_low??"缺失")).join("，")}</p>
      <SourceLinks ids={[...c.source_ids,...(c.reference?.source_ids||[])]} sources={sources}/>
      <button disabled={busy||stale||data.locked} onClick={()=>simulate(null)}>预览删除</button>
    </article>
    <section className="shell-card">
      <h3>{row.focus==="替换"?"替换影响":"相近专业与备选方向"}</h3>
      <p className="muted">本地按专业名称、档位、城市依次匹配。历史位次仅供比较。</p>
      {other.length===0 && <p>当前筛选下没有其他可比较对象。</p>}
      {other.map(alt=><article className="ux-recent" key={alt.plan.plan_id}>
        <div><strong>{alt.plan.college}　{alt.plan.major}</strong>
        <p>{alt.eligibility}　{c.tier||"未分档"} → {alt.tier||"未分档"}　{alt.plan.city||"城市待查"}　{alt.plan.tuition==null?"学费待查":alt.plan.tuition+" 元/年"}</p>
        <p>{alt.reference?.basis}　{alt.pending_reasons.join("；")}</p>
        <SourceLinks ids={[...alt.source_ids,...(alt.reference?.source_ids||[])]} sources={sources}/></div>
        <button disabled={stale||busy||data.locked} onClick={()=>simulate(alt)}>预览替换</button>
      </article>)}
    </section>
    {preview&&<section className="shell-card" role="status"><h3>志愿变更预览</h3>
      <p>{preview.summary}　移除 {c.plan.college} · {c.plan.major}，{preview.candidate?"加入 "+preview.candidate.plan.college+" · "+preview.candidate.plan.major:"后续志愿前移"}。</p>
      <p>{preview.diff.before_count} → {preview.diff.after_count} 条，移动 {preview.diff.moved.length} 条，原审核将失效。</p>
      <button disabled={busy||stale} className="primary" onClick={()=>simulate(preview.candidate,true)}>{preview.candidate?.eligibility==="待核验"?"同意仅加入讨论稿":"确认修改"}</button>
      <button disabled={busy} onClick={()=>setPreview(null)}>取消</button>
    </section>}
  </section>
}
