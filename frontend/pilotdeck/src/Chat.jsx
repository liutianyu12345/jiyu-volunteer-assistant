import { ArrowUp, Bot, Check, Copy, Paperclip, Plus, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { copyTextToClipboard } from "./upstream/utils/clipboard";
import { isImeEnterEvent } from "./upstream/utils/ime";
import { StreamingScrollViewport } from "./upstream/view/StreamingScrollViewport";
import {
  ChangePreviewCard, ExportPreviewCard, TaskReadyCard, CandidatesMiniCard, ReviewMiniCard,
} from "./Cards.jsx";

// 胶囊输入条（目标形态）：左 + 菜单（上传成绩单/候选查询），中部自动增高输入框，
// 右侧批次/轮次与模型两个紧凑下拉 + 圆形发送按钮。浅色主题。
export function Composer({
  text, setText, onSend, onFile, onCandidates, canUpload, busy, disabled,
  context, onContext, rules, model, onModelChange, onOpenSettings,
}) {
  const picker = useRef(null);
  const area = useRef(null);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const node = area.current;
    if (!node) return;
    node.style.height = "auto";
    node.style.height = Math.min(node.scrollHeight, 160) + "px";
  }, [text]);

  function send(event) {
    event.preventDefault();
    if (!busy && !disabled && text.trim()) onSend();
  }

  const batches = rules?.batches || {
    本科批: { rounds: ["集中填报", "征集1", "征集2"] },
    专科批: { rounds: ["集中填报", "征集1", "征集2", "征集3"] },
  };
  const modelReady = Boolean(model?.has_key && model?.base_url && model?.model);
  const modelValue = model?.enabled && modelReady ? "model" : "local";

  return <form className="composer-pill" onSubmit={send}>
    <div className="pill-left">
      <button type="button" className="pill-icon" aria-label="附加操作" aria-haspopup="menu"
        aria-expanded={menuOpen} disabled={disabled} onClick={() => setMenuOpen(value => !value)}>
        <Plus size={18} aria-hidden="true" />
      </button>
      {menuOpen && <div className="pill-menu" role="menu" aria-label="附加操作菜单">
        <button type="button" role="menuitem" disabled={!canUpload || busy} onClick={() => {
          setMenuOpen(false); picker.current?.click();
        }}><Paperclip size={15} aria-hidden="true" /> 上传成绩单照片</button>
        <button type="button" role="menuitem" disabled={disabled || busy} onClick={() => {
          setMenuOpen(false); onCandidates();
        }}><Search size={15} aria-hidden="true" /> 候选查询</button>
      </div>}
      <input ref={picker} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="成绩单图片"
        onChange={event => {
          const file = event.target.files?.[0];
          event.target.value = "";
          if (file) onFile(file);
        }} />
    </div>
    <textarea
      ref={area} aria-label="给河北志愿助手发消息" rows={1} maxLength={2000}
      value={text} disabled={disabled} placeholder="询问河北志愿助手"
      onChange={event => setText(event.target.value)}
      onKeyDown={event => {
        if (event.key !== "Enter" || event.shiftKey || isImeEnterEvent(event)) return;
        send(event);
      }}
    />
    <div className="pill-right">
      <select className="pill-select" aria-label="批次与轮次" disabled={disabled}
        value={context.batch + "|" + context.round}
        onChange={event => {
          const [batch, round] = event.target.value.split("|");
          onContext({ batch, round });
        }}>
        {Object.entries(batches).map(([batch, info]) =>
          info.rounds.map(round =>
            <option key={batch + round} value={batch + "|" + round}>{batch}·{round}</option>))}
      </select>
      <select className="pill-select" aria-label="模型" disabled={disabled} value={modelValue}
        onChange={event => {
          if (event.target.value === "configure") onOpenSettings();
          else onModelChange(event.target.value === "model");
        }}>
        <option value="local">本地规则</option>
        {modelReady && <option value="model">{model.model}</option>}
        <option value="configure">配置模型…</option>
      </select>
      <button className="pill-send" type="submit" aria-label="发送"
        disabled={disabled || busy || !text.trim()}>
        <ArrowUp size={18} aria-hidden="true" />
      </button>
    </div>
  </form>;
}

// 空态问候：每次会话随机一句，打字机逐字显示。
const GREETINGS = [
  "随时可以开始。",
  "今天想整理哪份志愿？",
  "把想法告诉我，一起排长表。",
  "先聊聊你的分数和位次吧。",
  "志愿这件事，我们慢慢理。",
];

export function TypewriterHeading({ sessionKey }) {
  const [full] = useState(() => {
    const key = "hebei-greeting:" + sessionKey;
    try {
      const saved = sessionStorage.getItem(key);
      if (saved) return saved;
    } catch { /* 存储不可用时仅内存 */ }
    const pick = GREETINGS[Math.floor(Math.random() * GREETINGS.length)];
    try { sessionStorage.setItem(key, pick); } catch { /* 忽略 */ }
    return pick;
  });
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (count >= full.length) return undefined;
    const timer = setTimeout(() => setCount(value => value + 1), 70);
    return () => clearTimeout(timer);
  }, [count, full]);
  return <h2 className="empty-heading" aria-label={full}>
    {full.slice(0, count)}
    <span className={"type-caret" + (count >= full.length ? " done" : "")} aria-hidden="true" />
  </h2>;
}

// 输入条下方的建议行：emoji + 单行文字（保留原有三个功能入口）。
export function SuggestionRows({ onProfile, onPlan, onMock }) {
  const items = [
    ["🗂️", "建档并补齐事实", onProfile],
    ["🧭", "生成河北志愿方案", onPlan],
    ["✍️", "体验模拟填报", onMock],
  ];
  return <div className="suggestion-rows" aria-label="建议操作">
    {items.map(([emoji, label, click]) =>
      <button key={label} type="button" className="suggestion-row" onClick={click}>
        <span className="suggestion-emoji" aria-hidden="true">{emoji}</span>{label}
      </button>)}
  </div>;
}

function TurnCards({ turn, handlers, busy }) {
  if (!turn.cards?.length) return null;
  return <div className="turn-cards">
    {turn.cards.map((card, index) => {
      const key = turn.id + "-" + index;
      switch (card.type) {
        case "change_preview": return <ChangePreviewCard key={key} data={card.data} busy={busy} onConfirm={handlers.onConfirmChange} />;
        case "export_preview": return <ExportPreviewCard key={key} data={card.data} busy={busy} onExport={handlers.onExport} />;
        case "task": return <TaskReadyCard key={key} data={card.data} busy={busy} onCreateTask={handlers.onCreateTask} />;
        case "candidates": return <CandidatesMiniCard key={key} data={card.data} onOpen={handlers.onOpenCandidates} />;
        case "review": return <ReviewMiniCard key={key} data={card.data} onOpen={handlers.onOpenReview} />;
        default: return null;
      }
    })}
  </div>;
}

// 消息对齐与中性气泡沿用 PilotDeck MessageRow.tsx。
function MessageRow({ turn, handlers, busy }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const reset = setTimeout(() => setCopied(false), 1800);
    return () => clearTimeout(reset);
  }, [copied]);
  return <article className={"pd-message-row " + turn.role}>
    {turn.role === "assistant" && <span className="assistant-avatar" aria-hidden="true"><Bot size={18} /></span>}
    <div className="message-content">
      <p className="sr-only">{turn.role === "assistant" ? "河北志愿助手" : "你"}</p>
      {turn.text && <p className="message-text">{turn.text}</p>}
      <TurnCards turn={turn} handlers={handlers} busy={busy} />
      {turn.text && <div className="message-actions">
        <button className="icon-button" type="button" aria-label={copied ? "已复制消息" : "复制消息"}
          onClick={async () => { if (await copyTextToClipboard(turn.text)) setCopied(true); }}>
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
      </div>}
    </div>
  </article>;
}

// 对话中：消息流居中窄栏；输入条由 App 放在底部居中悬浮。
export function Conversation({ turns, busy, children, handlers }) {
  return <StreamingScrollViewport className="conversation-viewport" label="河北志愿对话">
    <div className="timeline">
      <div className="message-list" role="log" aria-label="多轮对话消息">
        {turns.map(turn => <MessageRow key={turn.id} turn={turn} handlers={handlers} busy={busy} />)}
        {busy && <p className="loading-message" role="status">正在处理…</p>}
      </div>
      {children}
    </div>
  </StreamingScrollViewport>;
}
