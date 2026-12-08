// 浏览器工作台（dialog）：内置模拟任务状态机 + SSE 进度 + 回读核对 + 代提交回执；
// 「圆梦志愿」标签页按 /api/hebei/adapters 显示待实测状态；
// 「河北正式（人工对照）」标签页仅指引，无自动执行，提交由考生本人完成。
import { useCallback, useEffect, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";
import { client } from "./api.js";
import { Drawer, StateBadge, TierBadge, fmtTime } from "./shared.jsx";
import "./panels.css";

// 状态顺序按 授权→填写→回读→确认→回执 组织（定位并核实/结果待核实为其中细分状态）。
const PIPELINE = ["待授权", "定位并核实", "填写", "回读", "待本人提交", "结果待核实", "已核实"];
const ACTIVE = ["等待本人登录", "定位并核实", "填写", "回读", "待本人提交", "结果待核实"];
const TERMINAL = ["已核实", "已停止"];

function versionOf(plan) {
  return plan.versions.find(item => item.version === plan.current_version) || plan.versions[plan.versions.length - 1];
}

function ReadbackTable({ rows }) {
  if (!rows?.length) return <div className="shell-empty">暂无回读数据，授权开始后逐行核对。</div>;
  return <div className="shell-table-wrap readback-wrap">
    <table className="shell-table readback-table">
      <thead><tr><th>序号</th><th>期望院校</th><th>期望专业</th><th>实际院校</th><th>实际专业</th><th>一致</th><th>站点反馈</th></tr></thead>
      <tbody>{rows.map(row => <tr key={row.order} className={row.matches ? "" : "mismatch"}>
        <td>{row.order}</td>
        <td><code>{row.expected_college || "空"}</code></td>
        <td><code>{row.expected_major || "空"}</code></td>
        <td><code>{row.actual_college || "空"}</code></td>
        <td><code>{row.actual_major || "空"}</code></td>
        <td>{row.matches ? "✓ 一致" : "✗ 不一致"}</td>
        <td className="muted">{row.site_feedback || "—"}</td>
      </tr>)}</tbody>
    </table>
  </div>;
}

function MockTaskTab({ profile, plans, plansLoading, plansError, onRetryPlans, onGoPlans, onTaskChange }) {
  const [tasks, setTasks] = useState([]);
  const [taskId, setTaskId] = useState(null);
  const [task, setTask] = useState(null);
  const [events, setEvents] = useState([]);
  const [checked, setChecked] = useState(false);
  const [busy, setBusy] = useState(false);
  const [loadingTasks, setLoadingTasks] = useState(true);
  const [feedDown, setFeedDown] = useState(false);
  const [selectedId, setSelectedId] = useState("");
  const [localReview, setLocalReview] = useState(null);
  const [localError, setLocalError] = useState("");
  const [localNote, setLocalNote] = useState("");
  const lastState = useRef(null);
  const feedDownRef = useRef(false);

  const selected = plans.find(item => item.id === selectedId) || null;
  const selectedVersion = selected ? versionOf(selected) : null;
  const selectedCount = selectedVersion?.items.length ?? 0;
  const reviewStale = Boolean(localReview && selected && (
    localReview.plan_id !== selected.id ||
    localReview.plan_version !== selected.current_version ||
    localReview.profile_version !== profile.version ||
    (selectedVersion.snapshot_id && localReview.snapshot_id !== selectedVersion.snapshot_id)
  ));
  const reviewBlocked = Boolean(localReview?.items.some(item => item.severity === "阻断"));
  const reviewUsable = Boolean(localReview && selected && !reviewStale && !reviewBlocked);

  // 换方案 / 换档案 / 版本修订：清理过期审核、勾选与提示。
  useEffect(() => {
    setLocalReview(null); setLocalError(""); setLocalNote(""); setChecked(false);
  }, [selectedId, profile.id, selected?.current_version]);

  const refreshTask = useCallback(async id => {
    try { setTask(await client.task(id)); } catch { /* 保留上次已知任务 */ }
  }, []);

  const loadTasks = useCallback(async () => {
    try {
      const data = await client.tasks(profile.id);
      setTasks(data.tasks);
      return data.tasks;
    } catch (error) { setLocalError(error.message); return []; }
  }, [profile.id]);

  useEffect(() => {
    let canceled = false;
    loadTasks().then(list => {
      if (canceled) return;
      setLoadingTasks(false);
      const initial = taskId || list[0]?.id;
      if (initial) { setTaskId(initial); refreshTask(initial); }
    });
    return () => { canceled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [profile.id]);

  // 向抽屉顶部信息条报告当前任务（模式与绑定方案版本）。
  useEffect(() => { onTaskChange?.(task); }, [task, onTaskChange]);

  // SSE：EventSource 自动携 Last-Event-ID 重连；断开时显示状态条，恢复后以任务详情校正进度。
  useEffect(() => {
    if (!taskId) return undefined;
    setEvents([]); lastState.current = null; setChecked(false);
    setFeedDown(false); feedDownRef.current = false;
    const feed = new EventSource(client.events(taskId));
    feed.onmessage = event => {
      let payload;
      try { payload = JSON.parse(event.data); } catch { return; }
      if (feedDownRef.current) {
        feedDownRef.current = false;
        setFeedDown(false);
        refreshTask(taskId);
      }
      setEvents(current => [...current, { id: event.lastEventId, text: payload.text }].slice(-40));
      if (payload.state && payload.state !== lastState.current) {
        lastState.current = payload.state;
        refreshTask(taskId);
      }
      setTask(current => current && current.id === taskId ? {
        ...current,
        state: payload.state || current.state,
        filled: payload.filled ?? current.filled,
        total: payload.total ?? current.total,
        current_row: payload.row ?? current.current_row,
      } : current);
    };
    feed.onerror = () => { feedDownRef.current = true; setFeedDown(true); };
    return () => feed.close();
  }, [taskId, refreshTask]);

  async function act(action) {
    if (!task) return;
    setBusy(true);
    setLocalError("");
    try {
      const result = await action(task.id);
      setTask(result.task);
      lastState.current = result.task.state;
      await loadTasks();
    } catch (error) { setLocalError(error.message); await refreshTask(task.id); }
    finally { setBusy(false); }
  }

  async function reviewSelected() {
    if (!selected) return;
    setBusy(true);
    setLocalError("");
    try {
      setLocalReview(await client.review(selected.id, selected.current_version));
      setLocalNote("审核完成，绑定所选方案当前版本。");
    } catch (error) { setLocalError(error.message); }
    finally { setBusy(false); }
  }

  async function createTask() {
    if (!selected || !reviewUsable) return;
    setBusy(true);
    setLocalError("");
    try {
      const created = await client.createTask({
        plan_id: selected.id, version: selected.current_version,
        review_id: localReview.review_id, mode: "内置模拟",
      });
      await loadTasks();
      setTaskId(created.id); setTask(created);
      setLocalNote("已创建模拟填报任务，请授权开始。");
    } catch (error) { setLocalError(error.message); }
    finally { setBusy(false); }
  }

  const state = task?.state;
  const canAuthorize = state === "待授权" || state === "已暂停";
  const canPause = ACTIVE.includes(state);
  const canResume = state === "已暂停";
  const canStop = state && !TERMINAL.includes(state);
  const canSubmit = state === "待本人提交" && checked;
  const progress = task && task.total ? Math.round((task.filled / task.total) * 100) : 0;

  return <div className="task-tab">
    <section className="shell-card">
      <header className="shell-card-header"><h3>创建模拟任务</h3><span className="pill">内置模拟</span></header>
      {plansLoading && <div className="shell-loading" role="status">正在读取方案…</div>}
      {!plansLoading && plansError && <div className="shell-retry" role="alert">
        <span>方案读取失败：{plansError}</span>
        <button type="button" onClick={onRetryPlans}>重试</button>
      </div>}
      {!plansLoading && !plansError && !plans.length && <div className="shell-empty">
        <span>还没有可用方案。先生成一份志愿长表，再回来创建模拟任务。</span>
        <button className="primary" type="button" onClick={onGoPlans}>去方案长表</button>
      </div>}
      {!plansLoading && !plansError && plans.length > 0 && <>
        <div className="add-row">
          <select value={selectedId} aria-label="选择方案" onChange={event => setSelectedId(event.target.value)}>
            <option value="">选择方案…</option>
            {plans.map(item => <option key={item.id} value={item.id}>
              {item.name}（{item.batch}·{item.round}·版本{item.current_version}·{versionOf(item).items.length}条）
            </option>)}
          </select>
          {selected && selectedCount === 0 &&
            <button type="button" onClick={onGoPlans}>去补充志愿</button>}
          {selected && selectedCount > 0 && !reviewUsable &&
            <button className="primary" type="button" disabled={busy} onClick={reviewSelected}>
              {busy ? "审核中…" : localReview && (reviewStale || reviewBlocked) ? "重新审核" : "审核所选方案"}
            </button>}
          {selected && reviewUsable && !tasks.some(item => item.plan_id === selected.id
            && item.plan_version === selected.current_version && !TERMINAL.includes(item.state)) &&
            <button className="primary" type="button" disabled={busy} onClick={createTask}>创建任务</button>}
          {selected && reviewUsable && tasks.some(item => item.plan_id === selected.id
            && item.plan_version === selected.current_version && !TERMINAL.includes(item.state)) &&
            <span className="muted">该方案版本已有进行中任务，请在下方任务列表继续。</span>}
        </div>
        {!selected && <p className="muted">选择一份方案后继续：将审核其当前版本并创建模拟任务。</p>}
        {selected && selectedCount === 0 && <p className="muted">所选方案暂无志愿条目，请先补充志愿。</p>}
        {localReview && selected && !reviewStale && <p className="muted">
          当前审核：版本 {localReview.plan_version} · {selectedCount} 条 · 阻断 {localReview.items.filter(i => i.severity === "阻断").length} · 待核验 {localReview.items.filter(i => i.severity === "待核验").length}
        </p>}
        {localReview && reviewStale && <div className="shell-retry" role="alert">
          <span>审核已过期（方案版本、档案或快照已变化），请重新审核。</span>
        </div>}
        {localReview && reviewBlocked && !reviewStale && <div className="shell-retry" role="alert">
          <span>审核存在阻断项，请先在审核清单处理后再创建任务。</span>
        </div>}
      </>}
      {localNote && <p className="muted" role="status">{localNote}</p>}
      {localError && <div className="shell-retry" role="alert"><span>{localError}</span></div>}
    </section>

    {tasks.length > 0 && <section className="shell-card">
      <header className="shell-card-header"><h3>任务列表</h3><span className="pill">{tasks.length}</span></header>
      <ul className="task-list">
        {tasks.map(item => <li key={item.id} className={item.id === taskId ? "active" : ""}>
          <button type="button" onClick={() => { setTaskId(item.id); refreshTask(item.id); }}>
            <StateBadge state={item.state} /><span className="muted">{item.mode} · 版本{item.plan_version} · {fmtTime(item.created_at)}</span>
          </button>
        </li>)}
      </ul>
    </section>}

    {loadingTasks && !task ? <div className="shell-loading" role="status">正在读取任务…</div>
      : task ? <section className="shell-card task-detail">
      <header className="shell-card-header"><div><h3>任务进度</h3>
        <p className="muted">{task.mode} · 方案版本 {task.plan_version}</p></div>
        <StateBadge state={task.state} /></header>
      {feedDown && <div className="feed-status" role="status">连接中断，正在重连…</div>}
      <ol className="workflow-steps pipeline" aria-label="任务状态机">
        {PIPELINE.map((name, index) => <li key={name} aria-current={name === state ? "step" : undefined}>
          <span>{index + 1}</span>{name}</li>)}
      </ol>
      {task.target_url && <p className="muted target-url">目标网址：<code>{task.target_url}</code></p>}
      {state === "已暂停" && <div className="error" role="alert">已暂停：{task.pause_reason || "未知原因"}
        <button type="button" disabled={busy} onClick={() => act(id => client.resume(id))}>恢复</button></div>}
      <div className="progress-block">
        <div className="progress-bar" role="progressbar" aria-valuenow={task.filled} aria-valuemin={0} aria-valuemax={task.total || 1} aria-label="填写进度">
          <div className="progress-fill" style={{ width: progress + "%" }} />
        </div>
        <span className="muted">{task.filled}/{task.total} 条{task.current_row ? " · 当前第 " + task.current_row + " 行" : ""}</span>
      </div>
      <div className="card-actions task-controls">
        {canAuthorize && <button className="primary" type="button" disabled={busy} onClick={() => act(id => client.authorize(id, task))}>授权开始</button>}
        {canPause && <button type="button" disabled={busy} onClick={() => act(id => client.pause(id))}>暂停</button>}
        {canResume && <button type="button" disabled={busy} onClick={() => act(id => client.resume(id))}>继续</button>}
        {canStop && <button type="button" disabled={busy} onClick={() => act(id => client.stop(id))}>停止</button>}
      </div>
      {state === "待本人提交" && <div className="confirmation">
        <label className="check-label"><input type="checkbox" checked={checked} disabled={busy} onChange={event => setChecked(event.target.checked)} />
          我已逐行核对志愿与顺序，同意由应用代提交到内置模拟站。</label>
        <button className="primary" type="button" disabled={!canSubmit || busy} onClick={() => act(id => client.confirmSubmit(id))}>确认并提交</button>
      </div>}
      {task.receipt && <div className="receipt card">
        <div className="receipt-head"><h4>模拟站已收件</h4><span className="pill">模拟回执</span></div>
        <p>回执号 <output aria-label="回执号">{task.receipt.number}</output></p>
        <p className="muted">{fmtTime(task.receipt.submitted_at)} · {task.receipt.rows.length} 条 · 方案版本 {task.receipt.plan_version}</p>
        <a href={client.mockPage(task.id)} target="_blank" rel="noreferrer">在模拟站查看已提交志愿 <ExternalLink size={13} aria-hidden="true" /></a>
      </div>}
      <details className="shell-details readback-details" open={state === "回读" || state === "待本人提交"}>
        <summary>回读核对表（{task.rows?.length || 0} 行）</summary>
        <ReadbackTable rows={task.rows} />
      </details>
      <div className="event-log">
        <h4>浏览器进度</h4>
        {events.length ? <ul className="activity" aria-live="polite">{events.map(item => <li key={item.id}>{item.text}</li>)}</ul>
          : <div className="shell-empty">等待任务事件。</div>}
      </div>
    </section> : <div className="shell-empty">创建或选择一个任务以查看进度；使用上方「创建任务」开始。</div>}
  </div>;
}

// 圆梦志愿：按 /api/hebei/adapters 显示适配器状态（未启用 → 待实测）与验收清单。
function YuanmengTab() {
  const [adapter, setAdapter] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  const ticket = useRef(0);

  function load() {
    const current = ++ticket.current;
    setLoading(true); setError("");
    client.adapters()
      .then(data => {
        if (current !== ticket.current) return;
        setAdapter((data.adapters || []).find(item => item.site_id === "yuanmeng") || null);
        setLoading(false);
      })
      .catch(failure => { if (current === ticket.current) { setError(failure.message || "读取失败"); setLoading(false); } });
  }
  useEffect(() => {
    load();
    return () => { ticket.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return <div className="task-tab yuanmeng-tab">
    <section className="shell-card" aria-label="圆梦志愿适配器状态">
      <header className="shell-card-header">
        <div><h3>圆梦志愿 · 第三方演练</h3>
          <p className="muted">自动执行未启用：进入已确认模拟页并完成实测验收后才启用适配器。</p></div>
        <span className="pill">第三方演练</span>
      </header>
      {loading && <div className="shell-loading" role="status">正在读取站点适配器状态…</div>}
      {!loading && error && <div className="shell-retry" role="alert">
        <span>读取适配器状态失败：{error}</span>
        <button type="button" onClick={load}>重试</button>
      </div>}
      {!loading && !error && !adapter && <div className="shell-empty">未注册圆梦志愿适配器，请稍后重试。</div>}
      {!loading && !error && adapter && <>
        <div className="binding-info">
          <strong>{adapter.label}</strong>
          <span className="pill">{adapter.data_env}</span>
          {adapter.enabled
            ? <span className="badge state state-ok">已启用</span>
            : <span className="badge state state-pending">待实测</span>}
        </div>
        {adapter.pending_verification?.length > 0 && <details className="shell-details" open>
          <summary>实测验收清单（{adapter.pending_verification.length}）</summary>
          <ul className="reason-list">{adapter.pending_verification.map((item, index) => <li key={index}>{item}</li>)}</ul>
        </details>}
        <p className="muted yuanmeng-note">实测完成前请使用「内置模拟任务」或「河北正式（人工对照）」。</p>
      </>}
    </section>
  </div>;
}

function OfficialTab({ plans, plansLoading, plansError, onRetryPlans, onGoPlans }) {
  const [planId, setPlanId] = useState("");
  const [guidance, setGuidance] = useState(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function load() {
    if (!planId) { setError("未选择方案"); return; }
    setBusy(true); setError("");
    try { setGuidance(await client.officialGuidance(planId)); }
    catch (failure) { setError(failure.message || "加载失败"); }
    finally { setBusy(false); }
  }

  return <div className="task-tab official-tab">
    <section className="shell-card">
      <header className="shell-card-header"><div><h3>河北正式 · 人工对照填写</h3>
        <p className="muted">正式站自动执行未启用，仅提供逐行对照指引；提交由考生本人完成。</p></div>
        <span className="pill">河北正式</span></header>
      {plansLoading && <div className="shell-loading" role="status">正在读取方案…</div>}
      {!plansLoading && plansError && <div className="shell-retry" role="alert">
        <span>方案读取失败：{plansError}</span>
        <button type="button" onClick={onRetryPlans}>重试</button>
      </div>}
      {!plansLoading && !plansError && !plans.length && <div className="shell-empty">
        <span>还没有可用方案。先生成一份志愿长表，再加载对照指引。</span>
        <button className="primary" type="button" onClick={onGoPlans}>去方案长表</button>
      </div>}
      {!plansLoading && !plansError && plans.length > 0 && <div className="add-row">
        <select value={planId} aria-label="选择方案" onChange={event => { setPlanId(event.target.value); setGuidance(null); }}>
          <option value="">未选择方案</option>
          {plans.map(item => <option key={item.id} value={item.id}>
            {item.name}（{item.batch}·{item.round}·版本{item.current_version}）
          </option>)}
        </select>
        <button className="primary" type="button" disabled={busy || !planId} onClick={load}>
          {busy ? "加载中…" : "加载对照指引"}
        </button>
      </div>}
      {error && <div className="shell-retry" role="alert">
        <span>加载对照指引失败：{error}</span>
        <button type="button" disabled={busy} onClick={load}>重试</button>
      </div>}
    </section>
    {guidance && <>
      <section className="shell-card">
        <header className="shell-card-header"><h4>{guidance.platform.name}</h4>
          <button type="button" onClick={() => window.open(guidance.platform.url, "_blank", "noopener")}>
            打开正式平台 <ExternalLink size={14} aria-hidden="true" /></button></header>
        <p className="muted">{guidance.platform.note}</p>
        <div className="binding-info">
          <span className="pill">{guidance.batch} · {guidance.round}</span>
          <span className="pill">{guidance.year} 年 · {guidance.first_subject}</span>
          <span className="pill">{guidance.mode}</span>
          <span className="pill">{guidance.plan_name} · 版本{guidance.plan_version}</span>
        </div>
        {guidance.warnings?.length > 0 && <ul className="reason-list warnings">{guidance.warnings.map((item, index) => <li key={index}>{item}</li>)}</ul>}
      </section>
      <section className="shell-card">
        <header className="shell-card-header"><h4>填写步骤</h4></header>
        <ol className="guidance-steps">{guidance.steps.map((item, index) => <li key={index}>{item}</li>)}</ol>
      </section>
      <section className="shell-card">
        <header className="shell-card-header"><h4>逐行对照表（{guidance.rows.length} 条）</h4></header>
        <div className="shell-table-wrap plan-table-wrap">
          <table className="shell-table long-table">
            <thead><tr><th>序号</th><th>院校代号</th><th>专业代号</th><th>档位</th></tr></thead>
            <tbody>{guidance.rows.map(row => <tr key={row.order}>
              <td>{row.order}</td><td><code>{row.college_code}</code></td><td><code>{row.major_code}</code></td><td><TierBadge tier={row.tier} /></td>
            </tr>)}</tbody>
          </table>
        </div>
      </section>
    </>}
  </div>;
}

export function Workbench({ opened, onClose, profile, plans, plansLoading, plansError, onRetryPlans, onGoPlans }) {
  const [tab, setTab] = useState("mock");
  const [taskInfo, setTaskInfo] = useState(null);
  const taskPlan = taskInfo ? plans.find(item => item.id === taskInfo.plan_id) : null;
  return <Drawer opened={opened} onClose={onClose} title="浏览器工作台" labelId="workbench-title"
    subtitle="内置模拟代填与河北正式人工对照" className="task-workbench">
    <div className="binding-info workbench-info" aria-label="工作台上下文">
      <span className="pill">模式 {tab === "mock" ? (taskInfo?.mode || "内置模拟") : tab === "official" ? "人工对照" : "第三方演练"}</span>
      <span className="pill">{taskPlan ? `${taskPlan.batch} · ${taskPlan.round}` : "未选择方案"}</span>
      <span className="pill">{taskInfo ? "任务绑定版本 " + taskInfo.plan_version : "未选择方案"}</span>
    </div>
    <div className="tab-row workbench-tabs" role="tablist" aria-label="工作台模式">
      <button type="button" role="tab" aria-selected={tab === "mock"} className={"tab" + (tab === "mock" ? " active" : "")} onClick={() => setTab("mock")}>内置模拟任务</button>
      <button type="button" role="tab" aria-selected={tab === "yuanmeng"} className={"tab" + (tab === "yuanmeng" ? " active" : "")} onClick={() => setTab("yuanmeng")}>圆梦志愿</button>
      <button type="button" role="tab" aria-selected={tab === "official"} className={"tab" + (tab === "official" ? " active" : "")} onClick={() => setTab("official")}>河北正式（人工对照）</button>
    </div>
    {tab === "mock"
      ? <MockTaskTab profile={profile} plans={plans} plansLoading={plansLoading} plansError={plansError}
        onRetryPlans={onRetryPlans} onGoPlans={onGoPlans} onTaskChange={setTaskInfo} />
      : tab === "yuanmeng" ? <YuanmengTab />
      : <OfficialTab plans={plans} plansLoading={plansLoading} plansError={plansError}
        onRetryPlans={onRetryPlans} onGoPlans={onGoPlans} />}
  </Drawer>;
}
