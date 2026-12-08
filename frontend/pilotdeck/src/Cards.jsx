// 对话内结构化卡片：差异预览、变更确认、导出、任务发起、候选与审核摘要。
import { FileDown, Play, ArrowRight } from "lucide-react";
import { diffCounts } from "./api.js";
import { TierBadge, fmt } from "./shared.jsx";

export function DiffView({ diff }) {
  const counts = diffCounts(diff);
  const d = diff || {};
  return <div className="diff-view">
    <div className="diff-counts" aria-label="变更条数统计">
      <span className="diff-pill added">新增 {counts.added}</span>
      <span className="diff-pill removed">删除 {counts.removed}</span>
      <span className="diff-pill moved">移动 {counts.moved}</span>
      <span className="diff-pill tier">档位变化 {counts.tier_changed}</span>
      <span className="muted">{counts.before_count} → {counts.after_count} 条</span>
    </div>
    {(d.added?.length || d.removed?.length) ? <details className="diff-detail">
      <summary>查看新增 / 删除明细</summary>
      <div className="diff-columns">
        <ul className="diff-list added">{(d.added || []).map(item =>
          <li key={"a" + item.plan_id}><code>{item.college_code}·{item.major_code}</code> 第 {item.position} 位 <TierBadge tier={item.tier} /></li>)}</ul>
        <ul className="diff-list removed">{(d.removed || []).map(item =>
          <li key={"r" + item.plan_id}><code>{item.college_code}·{item.major_code}</code> 原第 {item.position} 位</li>)}</ul>
      </div>
    </details> : null}
    {d.moved?.length ? <details className="diff-detail"><summary>查看移动明细（{d.moved.length}）</summary>
      <ul className="diff-list">{d.moved.map(item =>
        <li key={"m" + item.plan_id}><code>{item.plan_id}</code> 第 {item.from} → {item.to} 位</li>)}</ul>
    </details> : null}
    {d.tier_changed?.length ? <details className="diff-detail"><summary>查看档位变化（{d.tier_changed.length}）</summary>
      <ul className="diff-list">{d.tier_changed.map(item =>
        <li key={"t" + item.plan_id}><code>{item.plan_id}</code> {item.from || "无"} → {item.to || "无"}</li>)}</ul>
    </details> : null}
  </div>;
}

// 变更预览卡：edit_plan → /changes confirm；restore → /restore confirm；compare 仅展示。
export function ChangePreviewCard({ data, busy, onConfirm }) {
  const isCompare = Boolean(data.compare);
  const isRestore = data.restore != null;
  const title = isCompare ? `方案对比：${data.a_name || "A"} ↔ ${data.b_name || "B"}`
    : isRestore ? `恢复版本 ${data.restore}` : "方案变更预览";
  return <section className="card change-card" aria-label={title}>
    <header className="card-header"><h4>{title}</h4>
      {!isCompare && <span className="pill">待确认</span>}</header>
    {data.summary && <p className="muted">{data.summary}</p>}
    <DiffView diff={data.diff} />
    {!isCompare && <div className="card-actions">
      <button className="primary" type="button" disabled={busy} onClick={() => onConfirm(data)}>
        确认执行 <ArrowRight size={15} aria-hidden="true" />
      </button>
    </div>}
  </section>;
}

function previewList(data) {
  if (Array.isArray(data?.previews)) return data.previews;
  return data ? [data] : [];
}

export function ExportPreviewCard({ data, busy, onExport }) {
  const previews = previewList(data);
  if (!previews.length) return null;
  const formats = [...new Set(previews.flatMap(p => p.formats || []))];
  const rows = previews[0].rows;
  const draft = previews.some(p => p.discussion_draft);
  const anonymized = previews.every(p => p.anonymized);
  return <section className="card export-card" aria-label="导出预览">
    <header className="card-header"><h4>导出志愿表</h4>
      {draft && <span className="badge sev sev-risk">讨论稿</span>}</header>
    <p className="muted">格式 {formats.join(" + ").toUpperCase()} · {rows} 行 · {anonymized ? "已匿名" : "含个人资料"}</p>
    {draft && <p className="muted">未审核或含待核验项，文件将标注「讨论稿」。</p>}
    <div className="card-actions">
      <button className="primary" type="button" disabled={busy} onClick={() => onExport(data)}>
        <FileDown size={15} aria-hidden="true" /> 选择保存位置
      </button>
    </div>
  </section>;
}

export function TaskReadyCard({ data, busy, onCreateTask }) {
  if (!data?.ready_to_create) return null;
  return <section className="card task-card" aria-label="发起模拟填报">
    <header className="card-header"><h4>审核无阻断，可发起模拟填报</h4><span className="pill">{data.mode || "内置模拟"}</span></header>
    <p className="muted">方案版本 {data.plan_version} · 审核 {data.review_id?.slice(0, 8)}</p>
    <div className="card-actions">
      <button className="primary" type="button" disabled={busy} onClick={() => onCreateTask(data)}>
        <Play size={15} aria-hidden="true" /> 发起模拟填报
      </button>
    </div>
  </section>;
}

export function CandidatesMiniCard({ data, onOpen }) {
  if (!data?.items?.length) return null;
  return <section className="card candidates-card" aria-label="候选摘要">
    <header className="card-header"><h4>可查候选 {fmt(data.total)} 条</h4>
      <button type="button" className="quiet" onClick={onOpen}>查看完整列表</button></header>
    <ul className="mini-list">
      {data.items.slice(0, 5).map(item => <li key={item.plan.plan_id}>
        <code>{item.plan.college_code}·{item.plan.major_code}</code>
        <span>{item.plan.college} · {item.plan.major}</span>
        <TierBadge tier={item.tier} />
      </li>)}
    </ul>
  </section>;
}

export function ReviewMiniCard({ data, onOpen }) {
  if (!data?.items) return null;
  const count = sev => data.items.filter(item => item.severity === sev).length;
  return <section className="card review-card" aria-label="审核摘要">
    <header className="card-header"><h4>审核完成</h4>
      <button type="button" className="quiet" onClick={onOpen}>查看审核清单</button></header>
    <div className="diff-counts">
      <span className="diff-pill removed">阻断 {count("阻断")}</span>
      <span className="diff-pill tier">待核验 {count("待核验")}</span>
      <span className="diff-pill moved">风险 {count("风险")}</span>
      <span className="diff-pill added">通过 {count("通过")}</span>
    </div>
  </section>;
}
