import { ArrowUp, Bot, Check, Copy, Paperclip, Search } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { copyTextToClipboard } from "./upstream/utils/clipboard";
import { isImeEnterEvent } from "./upstream/utils/ime";
import { StreamingScrollViewport } from "./upstream/view/StreamingScrollViewport";

// Composer structure adapted from PilotDeck's chat/view/Composer.tsx.
export function Composer({ text, setText, onSend, onFile, onOfficial, canUpload, busy, disabled, official }) {
  const input = useRef(null);
  const picker = useRef(null);

  function send(event) {
    event.preventDefault();
    if (!busy && !disabled && text.trim()) onSend();
  }

  return <div className="pd-composer-surround">
    <form className="pd-composer-container" onSubmit={send}>
      <div className="pd-composer-input-surface">
        <textarea
          ref={input} aria-label="给志愿助手发消息" rows={2} maxLength={1600}
          value={text} disabled={disabled}
          placeholder={official ? "继续说你的选科、位次或想查的专业…" : "告诉我想报的院校，或者说说你的兴趣…"}
          onChange={event => setText(event.target.value)}
          onKeyDown={event => {
            if (event.key !== "Enter" || event.shiftKey || isImeEnterEvent(event)) return;
            send(event);
          }}
        />
        <div className="pd-composer-control-row">
          <div className="pd-composer-toolbar-left">
            <input ref={picker} type="file" accept="image/jpeg,image/png,image/webp" hidden aria-label="成绩单图片"
              onChange={event => {
                const file = event.target.files?.[0];
                event.target.value = "";
                if (file) onFile(file);
              }}/>
            <button className="quiet" type="button" disabled={!canUpload || busy} onClick={() => picker.current?.click()}>
              <Paperclip size={16} aria-hidden="true" /> 上传成绩单
            </button>
            <button className="quiet" type="button" disabled={disabled || busy} onClick={onOfficial}>
              <Search size={16} aria-hidden="true" /> 江苏官方数据
            </button>
          </div>
          <button className="pd-send-button primary" type="submit" aria-label="发送"
            disabled={disabled || busy || !text.trim()}>
            <ArrowUp size={20} aria-hidden="true" />
          </button>
        </div>
      </div>
    </form>
    <p className="composer-hint">Enter 发送 · Shift + Enter 换行</p>
  </div>;
}

// Message alignment, tool row and neutral bubble styling adapt PilotDeck's MessageRow.tsx.
function MessageRow({ turn }) {
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return undefined;
    const reset = setTimeout(() => setCopied(false), 1800);
    return () => clearTimeout(reset);
  }, [copied]);
  return <article className={"pd-message-row " + turn.role}>
    {turn.role === "assistant" && <span className="assistant-avatar" aria-hidden="true"><Bot size={18} /></span>}
    <div className="message-content">
      <p className="sr-only">{turn.role === "assistant" ? "志愿助手" : "你"}</p>
      <p className="message-text">{turn.text}</p>
      <div className="message-actions">
        <button className="icon-button" type="button" aria-label={copied ? "已复制消息" : "复制消息"}
          onClick={async () => {
            if (await copyTextToClipboard(turn.text)) setCopied(true);
          }}>
          {copied ? <Check size={15} /> : <Copy size={15} />}
        </button>
      </div>
    </div>
  </article>;
}

export function Conversation({ turns, busy, welcome, children }) {
  return <StreamingScrollViewport className="conversation-viewport" label="志愿对话">
    <div className="timeline">
      {welcome}
      <div className="message-list" role="log" aria-label="多轮对话消息">
        {turns.map(turn => <MessageRow key={turn.id} turn={turn} />)}
        {busy && <p className="loading-message" role="status">正在处理…</p>}
      </div>
      {children}
    </div>
  </StreamingScrollViewport>;
}
