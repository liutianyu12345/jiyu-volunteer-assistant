// 审核清单面板：四级（阻断/待核验/风险/通过）文字+颜色分组、统计、绑定信息、行号跳转。
// 审核绑定方案版本/快照短码/规则版本；版本或快照变化时提示过期并可重新审核。
import { SeverityBadge, shortDigest, fmtTime, severityClass } from "./shared.jsx";
import "./panels.css";

// 分组固定顺序：阻断组置顶，条目内显示证据/建议/规则来源；语义色均带文字。
const ORDER = ["阻断", "待核验", "风险", "通过"];

function currentVersionOf(plan) {
  return plan.versions.find(item => item.version === plan.current_version) || plan.versions[plan.versions.length - 1];
}

export function ReviewPanel({ review, plan, onJumpRow, onRunReview, busy }) {
  const items = review?.items || [];
  const count = severity => items.filter(item => item.severity === severity).length;
  const planVersion = plan ? currentVersionOf(plan) : null;
  const versionStale = Boolean(review && plan && review.plan_version !== plan.current_version);
  const snapshotStale = Boolean(review && planVersion && planVersion.snapshot_id
    && review.snapshot_id !== planVersion.snapshot_id);
  const stale = versionStale || snapshotStale;

  return <div className="panel-view review-view" aria-label="审核清单">
    <section className="shell-card">
      <header className="shell-card-header">
        <div><h3>审核清单</h3>
          <p className="muted">{plan ? plan.name + " · 当前版本 " + plan.current_version : "未选择方案"}</p></div>
        <button className="primary" type="button" disabled={!plan || busy} onClick={onRunReview}>{busy ? "审核中…" : "重新审核"}</button>
      </header>
      {!review && <div className="shell-empty">
        <span>尚未审核。生成绑定当前方案版本与数据快照的审核报告。</span>
        <button type="button" className="primary" disabled={!plan || busy} onClick={onRunReview}>{busy ? "审核中…" : "去审核"}</button>
      </div>}
      {review && <>
        <div className="review-topline" aria-label="审核绑定与统计">
          <span className="pill">绑定版本 {review.plan_version}</span>
          <span className="pill">快照 {shortDigest(review.snapshot_id)}</span>
          <div className="review-stats" aria-label="审核统计">
            {ORDER.map(severity => <span key={severity} className={"stat sev-" + severityClass[severity]}>
              {severity} <strong>{count(severity)}</strong></span>)}
          </div>
        </div>
        <div className="binding-info">
          <span className="pill">档案版本 {review.profile_version}</span>
          <span className="pill">规则 {review.rules_version}</span>
          <span className="muted">{fmtTime(review.created_at)}</span>
        </div>
        {stale && <div className="error review-stale" role="alert">
          <span>审核已过期，请重新审核。
            {versionStale && `方案已更新到版本 ${plan.current_version}，此审核绑定版本 ${review.plan_version}。`}
            {snapshotStale && `数据快照已变化（当前短码 ${shortDigest(planVersion.snapshot_id)}，审核绑定 ${shortDigest(review.snapshot_id)}）。`}
          </span>
          <button type="button" disabled={!plan || busy} onClick={onRunReview}>{busy ? "审核中…" : "重新审核"}</button>
        </div>}
      </>}
    </section>

    {review && ORDER.map(severity => {
      const group = items.filter(item => item.severity === severity);
      if (!group.length) return null;
      return <section key={severity} className={"shell-card review-group group-" + severityClass[severity]}>
        <header className="shell-card-header"><h3><SeverityBadge value={severity} /> {severity}（{group.length}）</h3></header>
        <ul className="review-items">
          {group.map((item, index) => <li key={index} className="review-item">
            <div className="review-item-head">
              <strong>{item.check}</strong>
              {item.row != null && <button type="button" className="row-jump" onClick={() => onJumpRow(item.row)}>第 {item.row} 行 ↗</button>}
            </div>
            {item.evidence && <p className="evidence">{item.evidence}</p>}
            {item.suggestion && <p className="suggestion">建议：{item.suggestion}</p>}
            {item.rule_source && <p className="muted rule-source">规则来源：{item.rule_source}</p>}
          </li>)}
        </ul>
      </section>;
    })}
  </div>;
}
