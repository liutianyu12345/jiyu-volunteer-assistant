// 模型设置（dialog）：同主题 shell-card 分组（服务与模型 / Key 与连接状态 / 开关）。
// provider/base_url/model/api_key（掩码）/enabled/send_minimal_context；测试与清除。
// 测试连接成功/失败反馈放在 Key 与连接状态组内，不清空表单。
import { useEffect, useRef, useState } from "react";
import { client } from "./api.js";
import { Drawer } from "./shared.jsx";
import "./panels.css";

export function ModelSettings({ opened, onClose, notify }) {
  const [settings, setSettings] = useState(null);
  const [form, setForm] = useState({ provider: "openai-compat", base_url: "", model: "", enabled: false, send_minimal_context: true });
  const [apiKey, setApiKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [test, setTest] = useState(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const ticket = useRef(0);

  function load() {
    const current = ++ticket.current;
    setLoading(true); setLoadError("");
    client.modelSettings().then(data => {
      if (current !== ticket.current) return;
      setSettings(data);
      setForm({ provider: data.provider, base_url: data.base_url, model: data.model, enabled: data.enabled, send_minimal_context: data.send_minimal_context });
      setLoading(false);
    }).catch(error => {
      if (current !== ticket.current) return;
      setLoadError(error.message || "读取失败");
      setLoading(false);
    });
  }

  useEffect(() => {
    if (!opened) return undefined;
    setTest(null); setApiKey("");
    load();
    return () => { ticket.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened]);

  const set = (key, value) => setForm(current => ({ ...current, [key]: value }));
  const disabled = busy || loading;

  async function save() {
    setBusy(true);
    try {
      // api_key 留空 → null（不动）；输入新值 → 更新。绝不回显明文。
      const data = await client.saveModelSettings({ ...form, api_key: apiKey === "" ? null : apiKey });
      setSettings(data); setApiKey("");
      notify("模型设置已保存。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }
  async function runTest() {
    setBusy(true); setTest(null);
    try { setTest(await client.testModelSettings()); }
    catch (error) { setTest({ ok: false, error: error.message }); }
    finally { setBusy(false); }
  }
  async function clear() {
    if (!window.confirm("确认清除模型设置（含已保存的 Key）？")) return;
    setBusy(true);
    try {
      const data = await client.clearModelSettings();
      setSettings(data); setApiKey(""); setTest(null);
      setForm({ provider: data.provider, base_url: data.base_url, model: data.model, enabled: data.enabled, send_minimal_context: data.send_minimal_context });
      notify("模型设置已清除。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  return <Drawer opened={opened} onClose={onClose} title="模型设置" labelId="model-title" subtitle="OpenAI 兼容接口；Key 仅保存掩码，绝不回显明文">
    <div className="model-form">
      {loading && <div className="shell-loading" role="status">正在读取模型设置…</div>}
      {loadError && <div className="shell-retry" role="alert">
        <span>读取模型设置失败：{loadError}</span>
        <button type="button" onClick={load}>重试</button>
      </div>}
      <section className="shell-card" aria-label="服务与模型">
        <header className="shell-card-header"><h3>服务与模型</h3></header>
        <label className="shell-field">Provider<input value={form.provider} maxLength={40} disabled={disabled} onChange={event => set("provider", event.target.value)} /></label>
        <label className="shell-field">Base URL<input value={form.base_url} maxLength={300} placeholder="https://…/v1" disabled={disabled} onChange={event => set("base_url", event.target.value)} /></label>
        <label className="shell-field">Model<input value={form.model} maxLength={120} placeholder="模型名称" disabled={disabled} onChange={event => set("model", event.target.value)} /></label>
      </section>
      <section className="shell-card" aria-label="Key 与连接状态">
        <header className="shell-card-header"><h3>Key 与连接状态</h3></header>
        <label className="shell-field">API Key
          <input type="password" value={apiKey} autoComplete="new-password" placeholder={settings?.has_key ? "已保存（留空保持不变）" : "输入 API Key"}
            disabled={disabled} onChange={event => setApiKey(event.target.value)} />
        </label>
        <div className="key-status">
          {settings?.has_key
            ? <span className="badge src src-ok">已配置 Key · {settings.key_mask}</span>
            : <span className="badge src src-pending">未配置 Key</span>}
        </div>
        <div className="card-actions">
          <button type="button" disabled={disabled} onClick={runTest}>测试连接</button>
        </div>
        {test && (test.ok
          ? <p className="model-test-ok" role="status">连接成功：{test.reply || "（无回复内容）"}</p>
          : <div className="shell-retry" role="alert">
              <span>连接失败：{test.error || "未知错误"}</span>
              <button type="button" disabled={busy} onClick={runTest}>重试</button>
            </div>)}
        <p className="muted">测试连接使用已保存的设置，请先保存再测试。</p>
      </section>
      <section className="shell-card" aria-label="开关">
        <header className="shell-card-header"><h3>开关</h3></header>
        <label className="check-label"><input type="checkbox" checked={form.enabled} disabled={disabled} onChange={event => set("enabled", event.target.checked)} />启用模型解析（关闭时回退本地规则）</label>
        <label className="check-label"><input type="checkbox" checked={form.send_minimal_context} disabled={disabled} onChange={event => set("send_minimal_context", event.target.checked)} />仅发送最小上下文（不含完整偏好）</label>
      </section>
      <div className="model-actions">
        <button className="primary" type="button" disabled={disabled} onClick={save}>{busy ? "处理中…" : "保存"}</button>
        <button type="button" disabled={disabled} onClick={clear}>清除</button>
        {busy && <span className="muted" role="status">正在处理…</span>}
      </div>
    </div>
  </Drawer>;
}
