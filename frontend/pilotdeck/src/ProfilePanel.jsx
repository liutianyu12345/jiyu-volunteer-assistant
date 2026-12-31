// 考生档案面板：三组（选科与成绩 / 资格限制 / 偏好），统一 shell-card 边界与来源/确认徽标。
// 选科、成绩事实（来源/确认）、单科/语种/体检/资格、成绩单上传、偏好与风险比例。
// 保存/上传/识别/确认的失败与成功反馈在对应表单区内联（.shell-retry / 成功行），失败不清空已录数据。
import { useEffect, useState, useRef, useLayoutEffect } from "react";
import { client } from "./api.js";
import { Empty } from "./shared.jsx";
import "./panels.css";

const SUBJECTS = ["语文", "数学", "外语", "物理", "历史", "思想政治", "地理", "化学", "生物"];
const TIERS = ["冲", "稳", "保", "垫"];
const sourceLabel = { 考生确认: "考生确认", OCR: "OCR 识别", 对话录入: "对话录入" };

function blankDraft(profile) {
  return {
    label: profile.label,
    first_subject: profile.first_subject || "",
    electives: [...(profile.electives || [])],
    score: profile.score ? { ...profile.score } : null,
    rank: profile.rank ? { ...profile.rank } : null,
    language: profile.language ? { ...profile.language } : null,
    subject_scores: { ...(profile.subject_scores || {}) },
    health: [...(profile.health || [])],
    qualifications: [...(profile.qualifications || [])],
    preferences: {
      hard: [...(profile.preferences?.hard || [])],
      soft: [...(profile.preferences?.soft || [])],
      tuition_cap: profile.preferences?.tuition_cap ?? "",
      tuition_basis: profile.preferences?.tuition_basis || "每年",
      risk_mix: { ...(profile.preferences?.risk_mix || { 冲: 0.2, 稳: 0.35, 保: 0.3, 垫: 0.15 }) },
      interests: [...(profile.preferences?.interests || [])],
      career: profile.preferences?.career || "",
    },
  };
}

// 成绩事实字段：值来源 + 确认状态徽标；OCR/对话录入待核字段保留可见「确认」按钮。
function FactField({ changed, label, fact, min, max, onChange, onConfirm, disabled, numeric = true }) {
  const value = fact?.value ?? "";
  return <div className="fact-field shell-field">
    <label>{label}
      <input type={numeric ? "number" : "text"} min={min} max={max} value={value} disabled={disabled}
        placeholder="待补充"
        onChange={event => {
          const raw = event.target.value;
          onChange(raw === "" ? null : { value: numeric ? Number(raw) : raw, source: fact && !fact.confirmed ? fact.source : "考生确认", confirmed: !fact || fact.confirmed });
        }} />
    </label>
    <div className="fact-meta">
      {fact ? <span className={"badge src src-" + (fact.confirmed ? "ok" : "pending")}>
        {sourceLabel[fact.source] || fact.source}{fact.confirmed ? (changed ? " · 尚未保存" : " · 已确认") : " · 待本人核对"}
      </span> : <span className="muted">待补充</span>}
      {fact && !fact.confirmed && <button type="button" disabled={disabled} onClick={onConfirm}>确认</button>}
    </div>
  </div>;
}

// 表单区内联反馈：失败用 .shell-retry（role=alert），成功用绿色状态行。
function InlineFeedback({ msg }) {
  if (!msg) return null;
  return msg.error
    ? <div className="shell-retry panel-inline-feedback" role="alert"><span>{msg.text}</span></div>
    : <p className="panel-inline-ok" role="status">{msg.text}</p>;
}

export function ProfilePanel({ profile, rules, onProfile, notify, reloadProfile, navigation, onNext }) {
  const [draft, setDraft] = useState(() => blankDraft(profile));
  const [saving, setSaving] = useState(false);
  const [subject, setSubject] = useState("语文");
  const [subjectScore, setSubjectScore] = useState("");
  const [healthText, setHealthText] = useState("");
  const [qualText, setQualText] = useState("");
  const [saveMsg, setSaveMsg] = useState(null);
  const [uploadMsg, setUploadMsg] = useState(null);
  const [factMsg, setFactMsg] = useState(null);

  const [base, setBase] = useState(profile);
  const [loading, setLoading] = useState(true);
  const [pending, setPending] = useState(null);
  const [conflicts, setConflicts] = useState({});
  const [leave, setLeave] = useState(null);
  const dialog = useRef(null);
  const revision = useRef(null);
  const queue = useRef(Promise.resolve());
  const baseline = blankDraft(base);
  const fields = Object.fromEntries(Object.entries(draft).filter(([k,v]) =>
    JSON.stringify(v) !== JSON.stringify(baseline[k])));
  const dirty = Object.keys(fields).length > 0;
  const changed = JSON.stringify(fields);
  const blocked = saving || loading || !!pending;
  const current = useRef();
  const persisted = useRef("");
  const [draftError, setDraftError] = useState("");
  const [reload, retry] = useState(0);

  useEffect(() => {
    let alive = true;
    client.draft(profile.id).then(({draft: value}) => {
      if (!alive) return;
      revision.current = value?.revision;
      setPending(value);
      setLoading(false);
    }).catch(e => { if (alive) setDraftError(e.message); });
    return () => { alive = false; };
  }, [profile.id, reload]);

  function diff(value, latest) {
    const fresh = blankDraft(latest);
    const result = {};
    for (const [key, v] of Object.entries(value.fields)) {
      if (JSON.stringify(fresh[key]) !== JSON.stringify(value.base[key])
          && JSON.stringify(fresh[key]) !== JSON.stringify(v)) result[key] = fresh[key];
    }
    setConflicts(result);
    setBase(latest);
    setDraft({...fresh, ...value.fields});
  }

  useEffect(() => {
    if (base.version === profile.version || loading || pending) return;
    diff({ fields, base: baseline }, profile);
  }, [profile.version, loading, pending]);

  async function discard() {
    try {
      if (revision.current) await client.discardDraft(profile.id, revision.current);
      revision.current = null; persisted.current = "";
      setBase(profile); setDraft(blankDraft(profile)); setPending(null); setConflicts({});
      setDraftError(""); setSaveMsg(null);
    } catch (e) { setDraftError(e.message); }
  }

  function flush() {
    const value = current.current;
    if (!value || value === persisted.current) return queue.current;
    queue.current = queue.current.catch(() => {}).then(async () => {
      if (value === persisted.current) return;
      const data = JSON.parse(value);
      if (Object.keys(data.fields).length) {
        const saved = await client.saveDraft(profile.id, {...data, revision: revision.current});
        revision.current = saved.revision;
      } else if (revision.current) {
        await client.discardDraft(profile.id, revision.current);
        revision.current = null;
      }
      persisted.current = value;
      setDraftError("");
    });
    return queue.current;
  }

  useLayoutEffect(() => {
    current.current = blocked || Object.keys(conflicts).length || (!dirty && !revision.current) ? "" :
      JSON.stringify({version: base.version, fields, base: Object.fromEntries(Object.keys(fields).map(k => [k, baseline[k]]))});
    if (dirty) setSaveMsg(null);
    const timer = setTimeout(() => flush().catch(e => setDraftError(e.message)), 500);
    const closing = e => {
      if (saving || current.current && current.current !== persisted.current) {
        e.preventDefault(); e.returnValue = true;
        flush().catch(e => setDraftError(e.message));
      }
    };
    window.addEventListener("beforeunload", closing);
    return () => { clearTimeout(timer); window.removeEventListener("beforeunload", closing); };
  }, [changed, base.version, blocked, conflicts]);

  useLayoutEffect(() => {
    navigation.current = proceed => {
      if (saving) return;
      if (Object.keys(conflicts).length) { setSaveMsg({text:"请先逐项核对冲突。",error:true});return; }
      if (!dirty) return proceed();
      setLeave(() => proceed);
      dialog.current.showModal();
    };
    return () => { navigation.current = null; };
  });
  async function exit(commit) {
    try {
      if (commit) { if (!await save()) { dialog.current.close(); return; } }
      else await flush();
      dialog.current.close();
      leave();
    } catch (e) { setDraftError(e.message); dialog.current.close(); }
  }

  const set = (key, value) => setDraft(current => ({ ...current, [key]: value }));
  const setPref = (key, value) => setDraft(current => ({ ...current, preferences: { ...current.preferences, [key]: value } }));

  function toggleElective(name) {
    const selected = draft.electives;
    if (selected.includes(name)) set("electives", selected.filter(item => item !== name));
    else if (selected.length < 2) set("electives", [...selected, name]);
  }

  const mixPct = TIERS.map(tier => Math.round((draft.preferences.risk_mix[tier] || 0) * 100));
  const mixTotal = mixPct.reduce((sum, value) => sum + value, 0);

  function buildPatch() {
    const prefs = draft.preferences;
    const risk_mix = {};
    TIERS.forEach((tier, index) => { risk_mix[tier] = mixPct[index] / 100; });
    return {
      label: draft.label,
      first_subject: draft.first_subject || null,
      electives: draft.electives,
      score: draft.score, rank: draft.rank, language: draft.language,
      subject_scores: draft.subject_scores,
      health: draft.health, qualifications: draft.qualifications,
      preferences: {
        hard: prefs.hard, soft: prefs.soft,
        tuition_cap: prefs.tuition_cap === "" ? null : Number(prefs.tuition_cap),
        tuition_basis: prefs.tuition_cap === "" ? null : prefs.tuition_basis,
        risk_mix, interests: prefs.interests, career: prefs.career,
      },
    };
  }

  async function save() {
    if (blocked || Object.keys(conflicts).length) return false;
    const invalid = document.querySelector(".profile-body :invalid");
    if(invalid){invalid.closest("details")?.setAttribute("open","");invalid.reportValidity();return false}
    if (!draft.first_subject) { setSaveMsg({text: "请选择首选科目", error:true}); return false; }
    if (mixTotal !== 100) {
      const text = `风险比例合计须为 100%（当前 ${mixTotal}%）。`;
      setSaveMsg({ text, error: true }); notify(text, true); return;
    }
    if (!draft.label.trim() || draft.score && (draft.score.value<0 || draft.score.value>750) || draft.rank && draft.rank.value<1) {
      setSaveMsg({text:"请核对昵称、总分（0 至 750）及位次（正整数）。",error:true});return false;
    }
    if (draft.electives.length !== 2) {
      const text = "请选择两门再选科目。";
      setSaveMsg({ text, error: true }); notify(text, true); return;
    }
    setSaving(true); setSaveMsg(null);
    try {
      await flush();
      const updated = await client.updateProfile(profile.id, base.version, buildPatch(), revision.current);
      persisted.current = ""; current.current = ""; revision.current = null;
      setBase(updated); setDraft(blankDraft(updated)); setConflicts({});
      onProfile(updated);
      const text = "档案已保存（版本 " + updated.version + "）。";
      setSaveMsg({ text, error: false }); notify(text, false); return true;
    } catch (error) {
      if (error.status === 409) {
        const text = "档案已变化，请核对差异后重试。";
        setSaveMsg({ text, error: true }); notify(text, true);
        await reloadProfile(profile.id);
      } else { setSaveMsg({ text: error.message, error: true }); notify(error.message, true); }
    } finally { setSaving(false); }
  }

  async function confirmFact(key) {
    const fact = draft[key];
    if (!fact) return;
    set(key, { ...fact, confirmed: true, source: "考生确认" });
    setFactMsg({text:"本人已核对，请保存档案。"});
  }

  async function upload(file) {
    if (!file) return;
    if (dirty) {setUploadMsg({error:true,text:"请先保存本次修改再识别，避免覆盖手填值。"});return;}
    if (file.size > 8 * 1024 * 1024) {
      const text = "成绩单照片不能超过 8 MB。";
      setUploadMsg({ text, error: true }); notify(text, true); return;
    }
    setSaving(true); setUploadMsg(null);
    try {
      await flush();
      const result = await client.scorecard(profile.id, file);
      onProfile(result.profile);
      const text = result.reply || "成绩单已识别，请核对后确认。";
      setUploadMsg({ text, error: false }); notify(text, false);
    } catch (error) {
      const text = error.message || "成绩单识别失败，请重试。";
      setUploadMsg({ text, error: true }); notify(text, true);
    } finally { setSaving(false); }
  }

  async function backup() {
    if (!window.hebeiDesktop?.saveFile) {
      const text = "备份档案仅桌面版可用（需选择保存位置）。";
      setSaveMsg({ text, error: true }); notify(text, true); return;
    }
    setSaving(true); setSaveMsg(null);
    try {
      const choice = await window.hebeiDesktop.saveFile({
        defaultName: `档案备份-${profile.label}.json`, filters: [{ name: "JSON", extensions: ["json"] }],
      });
      if (choice?.canceled || !choice?.path) return;
      const result = await client.backupProfile(profile.id, choice.path);
      const text = `已备份档案与 ${result.plans} 份方案到 ${result.path}。`;
      setSaveMsg({ text, error: false }); notify(text, false);
    } catch (error) {
      const text = error.status === 409 ? "备份目标文件已存在，请更换文件名后重试。" : error.message;
      setSaveMsg({ text, error: true }); notify(text, true);
    } finally { setSaving(false); }
  }

  function addSubjectScore() {
    if (subjectScore === "") return;
    set("subject_scores", { ...draft.subject_scores, [subject]: { value: Number(subjectScore), source:"考生确认",confirmed:true } });
    setSubjectScore("");
  }
  function addList(key, text, reset) {
    const value = text.trim();
    if (!value) return;
    set(key, [...draft[key], value]);
    reset("");
  }
  function removeConstraint(kind, index) {
    setPref(kind, draft.preferences[kind].filter((_, i) => i !== index));
  }

  const constraintText = item => {
    const value = Array.isArray(item.value) ? item.value.join("、") : item.value;
    return `${item.label || item.field} · ${item.op} · ${value}`;
  };

  if (loading) return <div role="status">{draftError || "正在读取草稿…"}
    {draftError && <button onClick={() => retry(x=>x+1)}>重试</button>}</div>;
  const labels = {label:"昵称",first_subject:"首选科目",electives:"再选科目",rank:"位次",score:"总分",preferences:"偏好",language:"外语",health:"体检",qualifications:"资格",subject_scores:"单科"};
  return <div className="panel-view profile-view" aria-label="考生档案">
    <header className="panel-header profile-head">
      <div><h3>考生档案</h3>
        <p className="muted">考季 {profile.year} · 河北生源 · 版本 {profile.version}</p></div>
      <span className="pill">河北 · {profile.year}</span>
    </header>
    <dialog ref={dialog} className="ux-dialog" aria-label="离开考生档案">
      <h3>还有修改尚未保存</h3>
      <button className="primary" disabled={saving || !!Object.keys(conflicts).length} onClick={()=>exit(true)}>保存后离开</button>
      <button disabled={saving} onClick={()=>exit(false)}>保留草稿</button>
      <button disabled={saving} onClick={()=>dialog.current.close()}>取消</button>
    </dialog>
    {pending && <section className="shell-card"><h3>发现第 {pending.version} 版的草稿</h3>
      {Object.keys(pending.fields).map(k=><p key={k}>{labels[k]}　当前 {JSON.stringify(blankDraft(profile)[k])}　草稿 {JSON.stringify(pending.fields[k])}</p>)}
      <button className="primary" onClick={()=>{diff(pending,profile);setPending(null)}}>恢复草稿</button>
      <button onClick={discard}>丢弃草稿</button></section>}
    {Object.entries(conflicts).map(([key,value])=><section className="shell-card" key={key}>
      <strong>{labels[key]}有冲突</strong><p>当前 {JSON.stringify(value)}</p><p>草稿 {JSON.stringify(draft[key])}</p>
      {["使用当前值","保留我的修改"].map((label,i)=><button key={label} onClick={()=>{
        if (!i) set(key,value);
        const next={...conflicts}; delete next[key]; setConflicts(next);
      }}>{label}</button>)}</section>)}
    <fieldset className="profile-body" disabled={blocked}>
    <label className="shell-field inline-label">档案昵称
      <input value={draft.label} maxLength={40} disabled={saving} onChange={event => set("label", event.target.value)} />
    </label>

    <h4 className="shell-group-title">选科与成绩</h4>
    <section className="shell-card" aria-label="选科与成绩">
      <div className="profile-grid">
        <label className="shell-field">首选科目{!draft.first_subject && "（必选）"}
          <select value={draft.first_subject} disabled={saving} onChange={event => set("first_subject", event.target.value)}>
            <option value="">选择物理或历史</option>
            {(rules?.first_subjects || ["物理", "历史"]).map(item => <option key={item}>{item}</option>)}
          </select>
        </label>
        <fieldset><legend>再选两门{draft.electives.length!==2 && "（还需选 "+(2-draft.electives.length)+" 门）"}</legend>
          <div className="electives">
            {(rules?.electives || ["思想政治", "地理", "化学", "生物"]).map(name =>
              <label className="check-label" key={name}>
                <input type="checkbox" checked={draft.electives.includes(name)} disabled={saving || (draft.electives.length === 2 && !draft.electives.includes(name))}
                  onChange={() => toggleElective(name)} />{name}
              </label>)}
          </div>
        </fieldset>
      </div>
      <div className="fact-row">
        <FactField label="总分" changed={"score" in fields} fact={draft.score} min={0} max={750} disabled={saving}
          onChange={value => set("score", value)} onConfirm={() => confirmFact("score")} />
        <FactField label="位次" changed={"rank" in fields} fact={draft.rank} min={1} max={9999999} disabled={saving}
          onChange={value => set("rank", value)} onConfirm={() => confirmFact("rank")} />
        <FactField label="外语语种" changed={"language" in fields} fact={draft.language} disabled={saving} numeric={false}
          onChange={value => set("language", value)} onConfirm={() => confirmFact("language")} />
      </div>
      <InlineFeedback msg={factMsg} />
      <p className="muted">总分/位次来源：考生确认 / OCR / 对话录入；OCR 与对话录入待核对项须本人确认。</p>
      <label className="shell-field upload-line">成绩单照片
        <input type="file" accept="image/jpeg,image/png,image/webp" disabled={saving}
          onChange={event => { const file = event.target.files?.[0]; event.target.value = ""; void upload(file); }} />
      </label>
      <InlineFeedback msg={uploadMsg} />
      <details><summary>单科成绩</summary>
      <div className="add-row">
        <select value={subject} onChange={event => setSubject(event.target.value)} aria-label="单科科目">
          {SUBJECTS.map(item => <option key={item}>{item}</option>)}
        </select>
        <input type="number" min={0} max={150} value={subjectScore} placeholder="分数" aria-label="单科分数"
          onChange={event => setSubjectScore(event.target.value)} />
        <button type="button" disabled={saving} onClick={addSubjectScore}>补充单科</button>
      </div>
      {Object.keys(draft.subject_scores).length ? <ul className="chip-list">
        {Object.entries(draft.subject_scores).map(([name, fact]) => <li key={name} className="chip">
          {name} {fact.value}<button type="button" aria-label={"删除" + name}
            onClick={() => { const next = { ...draft.subject_scores }; delete next[name]; set("subject_scores", next); }}>✕</button>
        </li>)}
      </ul> : <Empty>暂无单科成绩，章程单科要求会据此核验。</Empty>}
    </details></section>

    <details><summary>资格限制与体检</summary>
    <section className="shell-card" aria-label="资格限制">
      <h4 className="panel-sub-title">体检结论</h4>
      <div className="add-row">
        <input value={healthText} placeholder="体检结论关键词，如 色弱" aria-label="体检结论"
          onChange={event => setHealthText(event.target.value)} />
        <button type="button" disabled={saving} onClick={() => addList("health", healthText, setHealthText)}>补充体检</button>
      </div>
      <ul className="chip-list">{draft.health.map((item, index) => <li key={index} className="chip">{item}
        <button type="button" aria-label={"删除体检" + item} onClick={() => set("health", draft.health.filter((_, i) => i !== index))}>✕</button></li>)}</ul>
      <h4 className="panel-sub-title">资格信息</h4>
      <div className="add-row">
        <input value={qualText} placeholder="资格信息，如 国家专项资格" aria-label="资格信息"
          onChange={event => setQualText(event.target.value)} />
        <button type="button" disabled={saving} onClick={() => addList("qualifications", qualText, setQualText)}>补充资格</button>
      </div>
      <ul className="chip-list">{draft.qualifications.map((item, index) => <li key={index} className="chip">{item}
        <button type="button" aria-label={"删除资格" + item} onClick={() => set("qualifications", draft.qualifications.filter((_, i) => i !== index))}>✕</button></li>)}</ul>
    </section>

    </details><details><summary>偏好与风险比例</summary>
    <section className="shell-card" aria-label="偏好">
      <div className="pref-grid">
        <label className="shell-field">学费上限（元）
          <input type="number" min={0} max={2000000} value={draft.preferences.tuition_cap} disabled={saving}
            onChange={event => setPref("tuition_cap", event.target.value)} />
        </label>
        <label className="shell-field">口径
          <select value={draft.preferences.tuition_basis} disabled={saving} onChange={event => setPref("tuition_basis", event.target.value)}>
            <option>每年</option><option>总预算</option>
          </select>
        </label>
        <label className="shell-field">就业倾向
          <input value={draft.preferences.career} maxLength={60} disabled={saving} onChange={event => setPref("career", event.target.value)} />
        </label>
      </div>
      <fieldset className="risk-field"><legend>风险比例（冲稳保垫，合计 100%）</legend>
        <div className="risk-inputs">
          {TIERS.map((tier, index) => <label key={tier}>{tier}
            <input type="number" min={0} max={100} value={mixPct[index]} disabled={saving}
              onChange={event => {
                const pct = Math.max(0, Math.min(100, Number(event.target.value) || 0));
                const next = { ...draft.preferences.risk_mix };
                next[tier] = pct / 100;
                setPref("risk_mix", next);
              }} />
          </label>)}
          <span className={mixTotal === 100 ? "mix-ok" : "mix-bad"}>合计 {mixTotal}%</span>
        </div>
      </fieldset>
      <div className="pref-lists">
        <div><h4>硬条件</h4>
          {draft.preferences.hard.length ? <ul className="constraint-list">
            {draft.preferences.hard.map((item, index) => <li key={index}>{constraintText(item)}
              <button type="button" aria-label="删除硬条件" onClick={() => removeConstraint("hard", index)}>✕</button></li>)}
          </ul> : <Empty>暂无硬条件，可在对话中补充。</Empty>}
        </div>
        <div><h4>软偏好（顺序即优先级）</h4>
          {draft.preferences.soft.length ? <ul className="constraint-list">
            {draft.preferences.soft.map((item, index) => <li key={index}>{constraintText(item)}
              <button type="button" aria-label="删除软偏好" onClick={() => removeConstraint("soft", index)}>✕</button></li>)}
          </ul> : <Empty>暂无软偏好。</Empty>}
        </div>
      </div>
      <label className="shell-field">意向城市（用顿号分隔）
        <input key={JSON.stringify(base.preferences.soft)+String(!!pending)} defaultValue={draft.preferences.soft.filter(c=>c.field==="city"&&c.op==="in").flatMap(c=>c.value).join("、")}
          onChange={e=>{const cities=e.target.value.split(/[、，,]/).map(v=>v.trim()).filter(Boolean);
            const others=draft.preferences.soft.filter(c=>c.field!=="city"||c.op!=="in");
            setPref("soft",cities.length?[...others,{field:"city",op:"in",value:cities,label:"意向城市"}]:others)}}/></label>
      <label className="shell-field">意向专业（用顿号分隔）
        <input key={JSON.stringify(base.preferences.interests)+String(!!pending)} defaultValue={draft.preferences.interests.join("、")}
          onChange={e=>setPref("interests",[...new Set(e.target.value.split(/[、，,]/).map(v=>v.trim()).filter(Boolean))])}/></label>
      {draft.preferences.interests.length > 0 && <ul className="chip-list">
        {draft.preferences.interests.map((item, index) => <li key={index} className="chip">{item}
          <button type="button" aria-label={"删除兴趣" + item} onClick={() => setPref("interests", draft.preferences.interests.filter((_, i) => i !== index))}>✕</button></li>)}
      </ul>}
    </section>

    </details></fieldset>
    <div className="view-footer">
      {!draft.first_subject && <span>请选择首选科目</span>}
      {draft.electives.length!==2 && <span>再选科目还需 {2-draft.electives.length} 门</span>}
      <strong role="status">{saving?"正在保存…":dirty?"有修改，尚未保存":"已保存"}</strong>
      {draftError && <span role="alert">{draftError}<button onClick={()=>flush().catch(e=>setDraftError(e.message))}>重试</button></span>}
      <button disabled={blocked} onClick={async()=>{if(await save())onNext()}}>保存并查院校</button>
      <button className="primary" type="button" disabled={blocked} onClick={save}>{saving ? "保存中…" : "保存档案"}</button>
      <button type="button" disabled={blocked} onClick={backup}>备份档案</button>
      {saving && <span className="profile-busy" role="status">正在处理，请稍候…</span>}
      <span className="muted">备份包含正式档案、收藏、方案与最近审核。</span>
      <InlineFeedback msg={saveMsg} />
    </div>
  </div>;
}
