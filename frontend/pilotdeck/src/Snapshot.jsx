// 数据快照：同系列 shell-card 组（当前快照 / 覆盖单位 / 来源列表 / 站点与验收）。
// 顶部摘要行集中显示年份、digest 短码、覆盖度摘要、待核验总数与更新时间；
// 刷新与回滚结果内联反馈；缺项与来源 .shell-details 可展开；部分覆盖/待核验明确标记。
import { useEffect, useRef, useState } from "react";
import { ExternalLink, RefreshCw } from "lucide-react";
import { client } from "./api.js";
import { fmt, fmtTime, shortDigest } from "./shared.jsx";
import "./panels.css";

function AdaptersCard() {
  const [adapters, setAdapters] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const ticket = useRef(0);

  function load() {
    const current = ++ticket.current;
    setLoading(true); setError("");
    client.adapters()
      .then(data => { if (current === ticket.current) { setAdapters(data.adapters); setLoading(false); } })
      .catch(failure => { if (current === ticket.current) { setError(failure.message || "读取失败"); setLoading(false); } });
  }
  useEffect(() => {
    load();
    return () => { ticket.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <section className="shell-card adapters-card" aria-label="站点与验收">
    <header className="shell-card-header"><h3>站点与验收</h3><span className="pill">数据环境标识</span></header>
    {loading && <div className="shell-loading" role="status">正在读取站点适配器…</div>}
    {!loading && error && <div className="shell-retry" role="alert">
      <span>读取站点适配器失败：{error}</span>
      <button type="button" onClick={load}>重试</button>
    </div>}
    {!loading && !error && <ul className="adapter-list">
      {(adapters || []).map(adapter => <li key={adapter.site_id} className="adapter">
        <div className="adapter-head">
          <strong>{adapter.label}</strong>
          <span className="pill">{adapter.data_env}</span>
          {adapter.enabled
            ? <span className="badge state state-ok">已启用</span>
            : <span className="badge state state-pending">待验证</span>}
        </div>
        {!adapter.enabled && adapter.pending_verification?.length > 0 && <details className="shell-details">
          <summary>验收清单（{adapter.pending_verification.length}）</summary>
          <ul className="reason-list">{adapter.pending_verification.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </details>}
      </li>)}
    </ul>}
  </section>;
}

export function Snapshot({ meta, onMetaChanged, notify }) {
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState(null);
  const snapshot = meta?.snapshot;

  async function refresh() {
    setBusy(true); setFeedback(null);
    try {
      const result = await client.refreshSnapshot();
      await onMetaChanged();
      const text = result.changed ? "快照已更新（" + shortDigest(result.digest) + "）。" : "快照无变化（" + shortDigest(result.digest) + "）。";
      setFeedback({ text, error: false });
      notify(text, false);
    } catch (error) {
      setFeedback({ text: error.message || "刷新失败", error: true });
      notify(error.message, true);
    } finally { setBusy(false); }
  }
  async function rollback() {
    if (!window.confirm("确认回滚到上一份招生快照？")) return;
    setBusy(true); setFeedback(null);
    try {
      const result = await client.rollbackSnapshot();
      await onMetaChanged();
      const text = "已回滚快照（" + shortDigest(result.digest) + "）。";
      setFeedback({ text, error: false });
      notify(text, false);
    } catch (error) {
      setFeedback({ text: error.message || "回滚失败", error: true });
      notify(error.message, true);
    } finally { setBusy(false); }
  }

  const units = snapshot?.units || {};
  const unitList = Object.values(units);
  const completeCount = unitList.filter(unit => unit.complete).length;
  const planTotal = unitList.reduce((sum, unit) => sum + (unit.plan_count || 0), 0);
  const pendingTotal = unitList.reduce((sum, unit) => sum + (unit.pending_count || 0), 0);
  return <div className="panel-view snapshot-view" aria-label="数据快照">
    <section className="shell-card" aria-label="当前快照">
      <header className="shell-card-header">
        <div><h3>河北招生数据快照</h3>
          <p className="muted">{meta?.data_env || "内置回放"} · 规则 {meta?.rules?.rules_version || "—"}</p></div>
        <div className="header-actions">
          <button className="primary" type="button" disabled={busy} onClick={refresh}><RefreshCw size={15} aria-hidden="true" /> {busy ? "处理中…" : "刷新快照"}</button>
          <button type="button" disabled={busy} onClick={rollback}>回滚</button>
        </div>
      </header>
      {feedback && (feedback.error
        ? <div className="shell-retry snapshot-feedback-error" role="alert">
            <span>{feedback.text}</span>
            <button type="button" disabled={busy} onClick={refresh}>重试</button>
          </div>
        : <p className="snapshot-ok" role="status">{feedback.text}</p>)}
      {!snapshot && <div className="shell-empty">
        <span>河北招生快照尚未导入，请先准备数据文件。</span>
        <button type="button" disabled={busy} onClick={refresh}>刷新快照</button>
      </div>}
      {snapshot && <div className="binding-info snapshot-topline" aria-label="当前快照摘要">
        <span className="pill">年份 {snapshot.year}</span>
        <span className="pill">digest {shortDigest(snapshot.digest)}</span>
        <span className="pill">覆盖 {completeCount}/{unitList.length} 单元完整 · 计划 {fmt(planTotal)}</span>
        {pendingTotal > 0 && <span className="badge state state-pending">待核验 {fmt(pendingTotal)} 条</span>}
        <span className="pill">更新 {fmtTime(snapshot.last_checked)}</span>
        {snapshot.label && <span className="muted">{snapshot.label}</span>}
      </div>}
    </section>

    {snapshot && <section className="shell-card" aria-label="覆盖单位">
      <header className="shell-card-header"><h3>覆盖单位</h3><span className="pill">{Object.keys(units).length} 个单元</span></header>
      <div className="coverage-units">
        {Object.entries(units).map(([name, unit]) => <div key={name} className="coverage-unit">
          <strong>{name}</strong>
          <span className="muted">计划 {fmt(unit.plan_count)} · 院校 {fmt(unit.college_count)}</span>
          <span className="coverage-counts">有效 {fmt(unit.active_count ?? 0)} 条</span>
          <span className="muted">历史年度 {unit.history_years?.join("、") || "无"} · 分段 {unit.segment_year || "无"}（{unit.segment_rows} 行）</span>
          <span className="coverage-badges">
            <span className={"badge " + (unit.complete ? "state state-ok" : "state state-pending")}>{unit.complete ? "完整覆盖" : "部分覆盖"}</span>
            {(unit.pending_count ?? 0) > 0 && <span className="badge state state-pending">待核验 {fmt(unit.pending_count)} 条</span>}
          </span>
        </div>)}
      </div>
      {snapshot.gaps?.length > 0 && <details className="shell-details gaps-details">
        <summary>数据缺口（{snapshot.gaps.length}）</summary>
        <ul className="reason-list">{snapshot.gaps.map((gap, index) => <li key={index}>{gap}</li>)}</ul>
      </details>}
    </section>}

    {snapshot && <section className="shell-card" aria-label="来源列表">
      <header className="shell-card-header"><h3>来源列表</h3><span className="pill">{snapshot.sources?.length || 0} 条</span></header>
      {snapshot.sources?.length > 0
        ? <details className="shell-details snapshot-sources"><summary>展开资料来源（{snapshot.sources.length}）</summary>
            <ul className="source-list">{snapshot.sources.map(source => <li key={source.id}>
              <a href={source.url} target="_blank" rel="noreferrer">{source.title} · {source.publisher} <ExternalLink size={13} aria-hidden="true" /></a>
            </li>)}</ul>
          </details>
        : <p className="muted">暂无资料来源记录。</p>}
    </section>}

    <AdaptersCard />
  </div>;
}
