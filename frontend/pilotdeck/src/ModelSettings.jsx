// 模型设置（dialog）：多服务商管理。
// 列表卡片（名称/地址/模型数/启用开关/测活/编辑/删除二次确认）+ 新建/编辑表单
// （预设 select、协议、base_url、Key 密码框掩码显示 has_api_key、模型条目增删、
//  discover 填充、逐模型测活结果就近行内显示 ok/失败+耗时）。
// 密钥仅存 OS 凭据库（keyring），界面绝不回显明文；api_key null=复用已存密钥。
import { useEffect, useRef, useState } from "react";
import { client, providerBody, providerTestResults } from "./api.js";
import { Drawer, Empty } from "./shared.jsx";
import "./panels.css";
import "./memory.css";

const PROTOCOLS = ["openai", "anthropic"];

function blankForm() {
  return { name: "", template: "", protocol: "openai", base_url: "", models: [], enabled: true };
}
function formOf(provider) {
  return {
    name: provider.name || "",
    template: provider.template || "",
    protocol: provider.protocol || "openai",
    base_url: provider.base_url || "",
    models: (provider.models || []).map(item => ({
      id: item.id, name: item.name || item.id, context_window: item.context_window ?? "",
    })),
    enabled: Boolean(provider.enabled),
  };
}
// 表单 → ProviderInput：Key 留空 = null（复用已存密钥）；context_window 空 = null。
function inputOf(form, apiKey, overrides = {}) {
  return providerBody({
    ...form, ...overrides,
    template: form.template || null,
    api_key: apiKey === "" ? null : apiKey,
    models: form.models.map(item => ({
      id: item.id.trim(), name: item.name.trim(),
      context_window: item.context_window === "" || item.context_window == null ? null : Number(item.context_window),
    })),
  });
}
function elapsedText(result) {
  return result.elapsed_ms != null ? " · " + result.elapsed_ms + "ms" : "";
}

export function ModelSettings({ opened, onClose, notify }) {
  const [providers, setProviders] = useState([]);
  const [templates, setTemplates] = useState([]);
  const [setupRequired, setSetupRequired] = useState(false);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [mode, setMode] = useState("list");
  const [editing, setEditing] = useState(null);
  const [form, setForm] = useState(blankForm);
  const [apiKey, setApiKey] = useState("");
  const [formError, setFormError] = useState("");
  const [tests, setTests] = useState({});
  const [testingId, setTestingId] = useState(null);
  const ticket = useRef(0);

  function load() {
    const current = ++ticket.current;
    setLoading(true); setLoadError("");
    client.providers().then(data => {
      if (current !== ticket.current) return;
      setProviders(data?.providers || []);
      setTemplates(data?.templates || []);
      setSetupRequired(Boolean(data?.setup_required));
      setLoading(false);
    }).catch(error => {
      if (current !== ticket.current) return;
      setLoadError(error.message || "读取失败");
      setLoading(false);
    });
  }

  useEffect(() => {
    if (!opened) return undefined;
    setMode("list"); setEditing(null); setApiKey(""); setFormError(""); setTests({});
    load();
    return () => { ticket.current += 1; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [opened]);

  const set = (key, value) => setForm(current => ({ ...current, [key]: value }));
  const setModel = (index, key, value) => setForm(current => ({
    ...current, models: current.models.map((item, i) => i === index ? { ...item, [key]: value } : item),
  }));

  function openCreate() {
    setEditing(null); setForm(blankForm()); setApiKey(""); setFormError(""); setMode("form");
  }
  function openEdit(provider) {
    setEditing(provider); setForm(formOf(provider)); setApiKey(""); setFormError(""); setMode("form");
  }

  // 预设填充：协议/地址/名称与默认模型条目（model_ids）。
  function applyTemplate(id) {
    if (!id) { set("template", ""); return; }
    const preset = templates.find(item => item.id === id);
    if (!preset) return;
    setForm(current => ({
      ...current,
      template: id,
      protocol: preset.protocol || current.protocol,
      base_url: preset.base_url || current.base_url,
      name: current.name || preset.name || id,
      models: current.models.length ? current.models
        : (preset.model_ids || []).map(mid => ({ id: mid, name: mid, context_window: "" })),
    }));
  }

  async function toggleEnabled(provider) {
    setBusy(true);
    try {
      const data = await client.updateProvider(provider.id, inputOf(formOf(provider), "", { enabled: !provider.enabled }));
      const next = data?.provider || data;
      if (next?.id) setProviders(list => list.map(item => item.id === next.id ? next : item));
      else load();
      notify(provider.enabled ? "已停用「" + provider.name + "」。" : "已启用「" + provider.name + "」。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  async function runTest(provider) {
    const ids = (provider.models || []).map(item => item.id);
    if (!ids.length) { notify("该服务商暂无模型条目，请先编辑添加。", true); return; }
    setTestingId(provider.id);
    try {
      const results = providerTestResults(await client.testModels(provider.id, ids));
      setTests(current => ({ ...current, [provider.id]: results }));
      const okCount = results.filter(item => item.ok).length;
      notify("测活完成：" + okCount + "/" + ids.length + " 个模型可用。", okCount === 0);
    } catch (error) { notify(error.message, true); }
    finally { setTestingId(null); }
  }

  async function discover() {
    if (!editing?.id) return;
    setBusy(true);
    try {
      const data = await client.discoverModels(editing.id);
      const found = (data?.models || []).filter(item => item?.id);
      setForm(current => {
        const merged = [...current.models];
        for (const item of found) {
          const index = merged.findIndex(entry => entry.id === item.id);
          const next = { id: item.id, name: item.name || item.id, context_window: item.context_window ?? "" };
          if (index >= 0) merged[index] = next; else merged.push(next);
        }
        return { ...current, models: merged.slice(0, 200) };
      });
      notify("发现 " + found.length + " 个模型，已填充到条目列表。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  async function remove(provider) {
    if (!window.confirm(`确认删除服务商「${provider.name}」？已保存的密钥将一并从凭据库清除。`)) return;
    setBusy(true);
    try {
      await client.deleteProvider(provider.id);
      setProviders(list => list.filter(item => item.id !== provider.id));
      if (editing?.id === provider.id) { setMode("list"); setEditing(null); }
      notify("服务商已删除。", false);
    } catch (error) { notify(error.message, true); }
    finally { setBusy(false); }
  }

  async function save() {
    if (!form.name.trim()) { setFormError("请填写服务商名称。"); return; }
    if (!form.base_url.trim()) { setFormError("请填写 Base URL。"); return; }
    const ids = form.models.map(item => item.id.trim());
    if (ids.some(id => !id)) { setFormError("模型 ID 不能为空，请补全或删除空条目。"); return; }
    if (new Set(ids).size !== ids.length) { setFormError("模型 ID 不能重复。"); return; }
    setBusy(true); setFormError("");
    try {
      if (editing?.id) await client.updateProvider(editing.id, inputOf(form, apiKey));
      else await client.createProvider(inputOf(form, apiKey));
      notify("服务商已保存。", false);
      setMode("list"); setEditing(null); setApiKey("");
      load();
    } catch (error) {
      setFormError(error.message);
      notify(error.message, true);
    } finally { setBusy(false); }
  }

  function testLine(providerId, modelId) {
    const result = (tests[providerId] || []).find(item => item.model_id === modelId);
    if (!result) return null;
    return result.ok
      ? <span className="prov-test-ok" role="status">ok{elapsedText(result)}</span>
      : <span className="prov-test-fail" role="status">失败{result.error ? "：" + result.error : ""}{elapsedText(result)}</span>;
  }

  return <Drawer opened={opened} onClose={onClose} title="模型设置" labelId="model-title"
    subtitle="多服务商连接；密钥仅存系统凭据库，界面只显示掩码">
    <div className="model-form prov-page">
      {loading && <div className="shell-loading" role="status">正在读取服务商…</div>}
      {loadError && <div className="shell-retry" role="alert">
        <span>读取服务商失败：{loadError}</span>
        <button type="button" onClick={load}>重试</button>
      </div>}

      {!loading && !loadError && mode === "list" && <>
        <div className="shell-toolbar">
          <button className="primary" type="button" disabled={busy} onClick={openCreate}>新建服务商</button>
          <span className="shell-result-count">{providers.length} 个服务商</span>
        </div>
        {setupRequired && <p className="muted">尚未配置服务商：可从预设或自定义连接新建；未配置时聊天使用本地规则。</p>}
        {!providers.length && <Empty>暂无服务商，点击「新建服务商」开始。</Empty>}
        {providers.map(provider => <section key={provider.id} className="shell-card prov-card"
          aria-label={"服务商 " + provider.name}>
          <header className="shell-card-header">
            <h3>{provider.name}</h3>
            <label className="check-label prov-switch">
              <input type="checkbox" checked={Boolean(provider.enabled)} disabled={busy}
                aria-label={"启用服务商 " + provider.name} onChange={() => toggleEnabled(provider)} />启用
            </label>
          </header>
          <p className="muted prov-url">{provider.base_url}</p>
          <p className="muted">
            {(provider.models || []).length} 个模型 · {provider.protocol}
            {" · "}{provider.has_api_key ? "已配置 Key" + (provider.key_mask ? " · " + provider.key_mask : "") : "未配置 Key"}
          </p>
          {(provider.models || []).length > 0 && <ul className="prov-models">
            {(provider.models || []).map(item => <li key={item.id}>
              <span className="prov-model-name">{item.name || item.id}</span>
              {testLine(provider.id, item.id)}
            </li>)}
          </ul>}
          <div className="card-actions">
            <button type="button" disabled={busy || !(provider.models || []).length}
              onClick={() => runTest(provider)}>{testingId === provider.id ? "测试中…" : "测活"}</button>
            <button type="button" disabled={busy} onClick={() => openEdit(provider)}>编辑</button>
            <button type="button" className="danger" disabled={busy} onClick={() => remove(provider)}>删除</button>
          </div>
        </section>)}
      </>}

      {!loading && !loadError && mode === "form" && <section className="shell-card"
        aria-label={editing ? "编辑服务商" : "新建服务商"}>
        <header className="shell-card-header"><h3>{editing ? "编辑服务商" : "新建服务商"}</h3></header>
        <label className="shell-field">预设
          <select value={form.template} disabled={busy} aria-label="预设"
            onChange={event => applyTemplate(event.target.value)}>
            <option value="">自定义</option>
            {templates.map(item => <option key={item.id} value={item.id}>{item.name}</option>)}
          </select>
        </label>
        <label className="shell-field">名称
          <input value={form.name} maxLength={80} placeholder="显示名，如 DeepSeek" disabled={busy}
            onChange={event => set("name", event.target.value)} />
        </label>
        <label className="shell-field">协议
          <select value={form.protocol} disabled={busy} aria-label="协议"
            onChange={event => set("protocol", event.target.value)}>
            {PROTOCOLS.map(item => <option key={item} value={item}>{item}</option>)}
          </select>
        </label>
        <label className="shell-field">Base URL
          <input value={form.base_url} maxLength={300} placeholder="https://…/v1" disabled={busy}
            onChange={event => set("base_url", event.target.value)} />
        </label>
        <label className="shell-field">API Key
          <input type="password" value={apiKey} autoComplete="new-password" disabled={busy}
            placeholder={editing?.has_api_key ? "已保存（留空保持不变）" : "输入 API Key"}
            onChange={event => setApiKey(event.target.value)} />
        </label>
        {editing?.has_api_key && <div className="key-status">
          <span className="badge src src-ok">已配置 Key{editing.key_mask ? " · " + editing.key_mask : ""}</span>
        </div>}

        <div className="prov-models-head">
          <h4 className="shell-group-title">模型条目</h4>
          <div className="card-actions">
            <button type="button" disabled={busy || !editing?.id} onClick={discover}
              title={editing?.id ? "从服务商拉取模型列表" : "保存后可用"}>发现模型</button>
            <button type="button" disabled={busy} onClick={() => setForm(current => ({
              ...current, models: [...current.models, { id: "", name: "", context_window: "" }],
            }))}>添加模型</button>
            {editing?.id && <button type="button" disabled={busy || !form.models.length}
              onClick={() => runTest(editing)}>{testingId === editing.id ? "测试中…" : "测活"}</button>}
          </div>
        </div>
        {!form.models.length && <Empty>暂无模型条目：手动添加或使用「发现模型」。</Empty>}
        <ul className="prov-model-form">
          {form.models.map((item, index) => <li key={index}>
            <input aria-label={"模型 ID " + (index + 1)} placeholder="模型 ID" value={item.id} disabled={busy}
              onChange={event => setModel(index, "id", event.target.value)} />
            <input aria-label={"模型显示名 " + (index + 1)} placeholder="显示名（可选）" value={item.name} disabled={busy}
              onChange={event => setModel(index, "name", event.target.value)} />
            <input aria-label={"上下文窗口 " + (index + 1)} type="number" min={0} placeholder="上下文窗口"
              value={item.context_window} disabled={busy}
              onChange={event => setModel(index, "context_window", event.target.value)} />
            <button type="button" className="danger" disabled={busy}
              aria-label={"移除模型 " + (item.id || index + 1)}
              onClick={() => setForm(current => ({ ...current, models: current.models.filter((_, i) => i !== index) }))}>✕</button>
            {editing?.id && testLine(editing.id, item.id)}
          </li>)}
        </ul>
        <label className="check-label">
          <input type="checkbox" checked={form.enabled} disabled={busy}
            onChange={event => set("enabled", event.target.checked)} />
          启用该服务商（停用后其模型不出现在聊天选择器）
        </label>
        {formError && <div className="shell-retry" role="alert"><span>{formError}</span></div>}
        <div className="model-actions">
          <button className="primary" type="button" disabled={busy} onClick={save}>{busy ? "处理中…" : "保存"}</button>
          <button type="button" disabled={busy} onClick={() => { setMode("list"); setFormError(""); }}>取消</button>
          {busy && <span className="muted" role="status">正在处理…</span>}
        </div>
        <p className="muted">发现与测活使用已保存的连接配置；新建连接请先保存再测试。</p>
      </section>}
    </div>
  </Drawer>;
}