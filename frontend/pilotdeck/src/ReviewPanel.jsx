// 审核清单面板：四级（阻断/待核验/风险/通过）文字+颜色分组、统计、绑定信息、行号跳转。
// 审核绑定方案版本/快照短码/规则版本；版本或快照变化时提示过期并可重新审核。
import {reviewMessage} from "./experienceState.mjs";
import {useLayoutEffect} from "react";
import { SeverityBadge, shortDigest, fmtTime, severityClass } from "./shared.jsx";
import "./panels.css";

// 分组固定顺序：阻断组置顶，条目内显示证据/建议/规则来源；语义色均带文字。
const ORDER = ["阻断", "待核验", "风险", "通过"];

function currentVersionOf(plan) {
  return plan.versions.find(item => item.version === plan.current_version) || plan.versions[plan.versions.length - 1];
}

export function ReviewPanel({ back,profile,meta,review, plan, onJumpRow, onRunReview, busy }) {
  useLayoutEffect(()=>{
    if(!back)return;
    for(const node of document.querySelectorAll(".ux-review-group"))node.open=back.open.includes(node.dataset.key);
    document.querySelector(".panel-scroll")?.scrollTo({top:back.scroll});
  },[]);
  const items = review?.items || [];
  const count = severity => items.filter(item => item.severity === severity).length;
  const planVersion = plan ? currentVersionOf(plan) : null;
  const empty = !planVersion?.items.length;
  const reason = reviewMessage(review,plan,profile,meta);
  const stale = !!reason;

  return <div className="panel-view review-view" aria-label="审核清单">
    <section className="shell-card">
      {empty && <button className="primary" onClick={()=>onJumpRow(1)}>补充志愿</button>}
      <header className="shell-card-header">
        <div><h3>审核清单</h3>
          <p className="muted">{plan ? plan.name + " · 当前版本 " + plan.current_version : "未选择方案"}</p></div>
        <button className="primary" type="button" disabled={empty || busy} onClick={onRunReview}>{busy ? "审核中…" : "重新审核"}</button>
      </header>
      {empty && <p role="status">请先在方案长表补充志愿。</p>}
      {!empty && !review && <div className="shell-empty">
        <span>尚未审核。生成绑定当前方案版本与数据快照的审核报告。</span>
        <button type="button" className="primary" disabled={empty || busy} onClick={onRunReview}>{busy ? "审核中…" : "去审核"}</button>
      </div>}
      {!empty && review && <>
        <div className="review-topline" aria-label="审核绑定与统计">
          <span className="pill">绑定版本 {review.plan_version}</span>
          <span className="pill">快照 {shortDigest(review.snapshot_id)}</span>
          {!stale && <div className="review-stats" aria-label="审核统计">
            {ORDER.map(severity => <span key={severity} className={"stat sev-" + severityClass[severity]}>
              {severity} <strong>{count(severity)}</strong></span>)}
          </div>}
        </div>
        <div className="binding-info">
          <span className="pill">档案版本 {review.profile_version}</span>
          <span className="pill">规则 {review.rules_version}</span>
          <span className="muted">{fmtTime(review.created_at)}</span>
        </div>
        {stale && <div className="error review-stale" role="alert">
          <span>审核已过期，请重新审核。
            {reason}
          </span>
          <button type="button" disabled={empty || busy} onClick={onRunReview}>{busy ? "审核中…" : "重新审核"}</button>
        </div>}
      </>}
    </section>

    {!empty && !stale && review && <section className="ux-verdict">
      <strong>{review.items.some(i=>i.severity==="阻断")?"优先处理阻断项":count("待核验")?"仅供讨论，仍需补充核验依据":count("风险")?"请核对风险提醒":"基础检查已完成"}</strong>
      <p>{planVersion.items.length} 条志愿，涉及 {new Set(items.filter(i=>i.severity!=="通过"&&i.row!=null).map(i=>i.row)).size} 条需关注，另有 {items.filter(i=>i.severity!=="通过"&&i.row==null).length} 项全局提醒</p>
    </section>}
    {!empty && !stale && review && ORDER.map(severity => {
      const group = items.filter(item => item.severity === severity);
      if (!group.length) return null;
      const grouped=new Map();
      group.forEach((item,n)=>{
        const code=localStorage.getItem("jiyu.ux.grouped")==="off"?n:item.reason_code||n;
        if(!grouped.has(code))grouped.set(code,[]);
        grouped.get(code).push(item);
      });
      const rows=new Set(group.filter(x=>x.row!=null).map(x=>x.row));
      const labels={plan_fields:"招生计划关键字段待核验",quota_missing:"缺少招生计划人数",annual_change:"单年位次变动大",volatility:"跨年位次波动",major_split:"专业类分流",history_missing:"历史参考不足"};
      return <section key={severity} className={"shell-card review-group group-" + severityClass[severity]}>
        <header className="shell-card-header"><h3><SeverityBadge value={severity} /> {severity}（{group.length} 项，涉及 {rows.size} 条志愿）</h3></header>
        <ul className="review-items">
          {[...grouped].map(([code,entries])=><li key={code}>
            <details className="ux-review-group" data-key={severity+code} open={severity==="阻断"||(!entries[0].reason_code&&severity!=="通过")}>
              <summary>{labels[code]||entries[0].check}　{entries.length} 项
                {entries[0].row==null?" · 全局检查":" · 涉及 "+new Set(entries.map(x=>x.row)).size+" 条志愿"}</summary>
              {entries.some(item=>item.row!=null)&&<button type="button" onClick={()=>{
                const affected=[...new Set(entries.map(i=>i.row).filter(n=>n!=null))];
                onJumpRow(affected[0],affected);
              }}>涉及的志愿</button>}
              {entries.map((item,index)=><article key={index} className="review-item">
            <div className="review-item-head">
              <strong>{item.check}</strong>
              {item.row != null && <button type="button" className="row-jump" onClick={() => onJumpRow(item.row)}>第 {item.row} 行 ↗</button>}
            </div>
            {item.evidence && <p className="evidence">{item.evidence}</p>}
            {item.suggestion && <p className="suggestion">建议：{item.suggestion}</p>}
            {item.rule_source && <details><summary>核验依据</summary><p>{item.rule_source}</p>
              {(meta?.snapshot?.sources||[]).filter(s=>item.rule_source.split("、").includes(s.id)).map(s=><a key={s.id} href={s.url} target="_blank" rel="noreferrer">{s.publisher} · {s.title}　{s.locator}</a>)}</details>}
          </article>)}</details></li>)}
        </ul>
      </section>;
    })}
  </div>;
}
