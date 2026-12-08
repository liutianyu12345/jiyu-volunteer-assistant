// 共享 UI 工具：格式化、来源链接、状态徽标、抽屉 dialog 钩子。
import { ExternalLink } from "lucide-react";
import { useEffect, useRef } from "react";

export const fmt = value => new Intl.NumberFormat("zh-CN").format(value);

export function shortDigest(digest) {
  return (digest || "").slice(0, 8);
}

export function fmtTime(iso) {
  if (!iso) return "—";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toLocaleString("zh-CN", { hour12: false });
}

// 受控 dialog（抽屉）：opened 变化时 showModal / close。
export function useDialog(opened, onClose) {
  const ref = useRef(null);
  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (opened && !node.open) node.showModal();
    if (!opened && node.open) node.close();
  }, [opened]);
  return ref;
}

export function Drawer({ opened, onClose, title, subtitle, labelId, className = "", children }) {
  const ref = useDialog(opened, onClose);
  // 遮罩与抽屉均从标题带下方开始，原生窗口按钮不被覆盖。
  return <>
    {opened && <div className="drawer-scrim" aria-hidden="true" />}
    <dialog ref={ref} className={"workbench " + className} aria-labelledby={labelId} onClose={onClose}>
      <header className="drawer-header">
        <div><h2 id={labelId}>{title}</h2>{subtitle && <p className="muted">{subtitle}</p>}</div>
        <button className="icon-button" aria-label={"关闭" + title} type="button" onClick={onClose}>✕</button>
      </header>
      <div className="drawer-body">{children}</div>
    </dialog>
  </>;
}

// 来源链接：source_ids → meta.snapshot.sources 映射。
export function SourceLinks({ ids, sources, label = "资料来源" }) {
  const unique = [...new Set((ids || []).filter(Boolean))];
  const resolved = unique.map(id => sources?.[id]).filter(Boolean);
  if (!resolved.length) return null;
  return <details className="source-details"><summary>{label}（{resolved.length}）</summary>
    <ul className="source-list">
      {resolved.map(source => <li key={source.id}>
        <a href={source.url} target="_blank" rel="noreferrer">
          {source.title} · {source.publisher} <ExternalLink size={13} aria-hidden="true" />
        </a>
        {source.locator && <span className="muted"> · {source.locator}</span>}
      </li>)}
    </ul>
  </details>;
}

export function TierBadge({ tier }) {
  if (!tier) return <span className="badge tier-none">未分档</span>;
  return <span className={"badge tier tier-" + tier} data-tier={tier}>{tier}</span>;
}

const eligibilityClass = { 可填: "ok", 禁报: "block", 待核验: "pending" };
export function EligibilityBadge({ value }) {
  return <span className={"badge elig elig-" + (eligibilityClass[value] || "pending")}>{value}</span>;
}

export const severityClass = { 阻断: "block", 待核验: "pending", 风险: "risk", 通过: "ok" };
export function SeverityBadge({ value }) {
  return <span className={"badge sev sev-" + (severityClass[value] || "pending")}>{value}</span>;
}

export function StateBadge({ state }) {
  const tone = state === "已核实" ? "ok"
    : state === "已停止" ? "stop"
    : state === "已暂停" ? "pending"
    : state === "待本人提交" || state === "结果待核实" ? "risk"
    : "active";
  return <span className={"badge state state-" + tone}>{state}</span>;
}

export function Empty({ children }) {
  return <p className="muted empty-hint">{children}</p>;
}

// 批次/轮次标签（来自 meta.rules.batches）。
export function BatchRoundTabs({ rules, batch, round, onBatch, onRound }) {
  const batches = rules?.batches || {};
  const names = Object.keys(batches);
  const rounds = batches[batch]?.rounds || [];
  return <div className="batch-tabs" role="tablist" aria-label="批次与轮次">
    <div className="tab-row">
      {names.map(name => <button key={name} type="button" role="tab"
        aria-selected={name === batch} className={"tab" + (name === batch ? " active" : "")}
        onClick={() => onBatch(name)}>{name}</button>)}
    </div>
    <div className="tab-row">
      {rounds.map(name => <button key={name} type="button" role="tab"
        aria-selected={name === round} className={"tab small" + (name === round ? " active" : "")}
        onClick={() => onRound(name)}>{name}</button>)}
    </div>
  </div>;
}
