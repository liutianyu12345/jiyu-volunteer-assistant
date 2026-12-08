// 聊天胶囊内的模型选择器：触发按钮（当前模型名 + 服务商小字 + ChevronDown），
// 弹层 role=group：「本地规则」置顶 + 按服务商分组的模型行 + 选中 Check。
// Esc / 外部 pointerdown 关闭并把焦点还给触发按钮；disabled 随 busy。
// 选择值："local" 或 "<providerId>/<modelId>"（catalog 归一化见 api.js catalogModels）。
import { Check, ChevronDown } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import "./memory.css";

const LOCAL_ITEM = { value: "local", label: "本地规则", provider: "本地规则", local: true };

export function ModelPicker({ models, value, onChange, disabled, onOpenSettings }) {
  const [open, setOpen] = useState(false);
  const rootRef = useRef(null);
  const triggerRef = useRef(null);
  const popRef = useRef(null);

  const items = models?.length ? models : [LOCAL_ITEM];
  const current = items.find(item => item.value === value) || items.find(item => item.local) || LOCAL_ITEM;
  const groups = [];
  for (const item of items.filter(entry => !entry.local)) {
    const group = groups.find(entry => entry.provider === item.provider);
    if (group) group.items.push(item);
    else groups.push({ provider: item.provider, items: [item] });
  }

  function close(refocus) {
    setOpen(false);
    if (refocus) triggerRef.current?.focus();
  }

  useEffect(() => {
    if (!open) return undefined;
    function onKey(event) {
      if (event.key === "Escape") { event.stopPropagation(); close(true); }
    }
    function onPointer(event) {
      if (!rootRef.current?.contains(event.target)) {
        // 外部点击关闭；焦点原本在弹层内时归还触发按钮，避免焦点丢失。
        const inside = popRef.current?.contains(document.activeElement);
        close(Boolean(inside));
      }
    }
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", onPointer);
    };
  }, [open]);

  // 打开后聚焦当前选中项（无选中则第一项），保证键盘可达。
  useEffect(() => {
    if (!open) return undefined;
    const frame = requestAnimationFrame(() => {
      const node = popRef.current;
      if (!node) return;
      const target = node.querySelector('[data-model][aria-pressed="true"]') || node.querySelector("[data-model]");
      target?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [open]);

  function choose(next) {
    onChange(next);
    close(true);
  }

  function onListKey(event) {
    const keys = ["ArrowDown", "ArrowUp", "Home", "End"];
    if (!keys.includes(event.key)) return;
    const buttons = [...(popRef.current?.querySelectorAll("[data-model]") || [])];
    if (!buttons.length) return;
    event.preventDefault();
    const index = buttons.indexOf(document.activeElement);
    let next;
    if (event.key === "Home") next = 0;
    else if (event.key === "End") next = buttons.length - 1;
    else if (event.key === "ArrowDown") next = index < 0 ? 0 : (index + 1) % buttons.length;
    else next = index < 0 ? buttons.length - 1 : (index - 1 + buttons.length) % buttons.length;
    buttons[next]?.focus();
  }

  function optionRow(item) {
    const selected = item.value === current.value;
    return <button key={item.value} type="button" data-model={item.value}
      className={"mp-option" + (selected ? " selected" : "")} aria-pressed={selected}
      onClick={() => choose(item.value)}>
      <span className="mp-option-text">
        <span className="mp-option-label">{item.label}</span>
        {item.local && <span className="mp-option-sub">默认兜底 · 无需模型</span>}
      </span>
      {selected && <Check size={15} aria-hidden="true" />}
    </button>;
  }

  const triggerLabel = "选择模型，当前：" + current.label +
    (current.local ? "" : "（" + current.provider + "）");

  return <div className="mp-root" ref={rootRef}>
    <button ref={triggerRef} type="button" className="mp-trigger" disabled={disabled}
      aria-haspopup="true" aria-expanded={open} aria-label={triggerLabel} title={triggerLabel}
      onClick={() => setOpen(flag => !flag)}>
      <span className="mp-trigger-text">
        <span className="mp-current">{current.label}</span>
        <span className="mp-provider">{current.local ? "默认" : current.provider}</span>
      </span>
      <ChevronDown size={14} aria-hidden="true" />
    </button>
    {open && <div className="mp-pop" role="group" aria-label="选择模型" ref={popRef} onKeyDown={onListKey}>
      {items.filter(item => item.local).map(optionRow)}
      {groups.map(group => <div key={group.provider} className="mp-group">
        <div className="mp-group-title">{group.provider}</div>
        {group.items.map(optionRow)}
      </div>)}
      {onOpenSettings && <button type="button" className="mp-settings"
        onClick={() => { close(false); onOpenSettings(); }}>模型设置…</button>}
    </div>}
  </div>;
}