import { useEffect, useRef, useState } from "react";
import { X } from "lucide-react";
import { checkedApproval, client } from "./api.js";

const sourceNames = { photo: "照片识别", conversation: "对话补充", manual: "手动录入" };

export function choiceName(catalog, choice) {
  if (!choice) return "空白";
  const college = catalog.colleges.find(option => option.id === choice.college_id);
  const major = catalog.majors.find(option => option.id === choice.major_id);
  return (college?.name || "未匹配院校") + " · " + (major?.name || "未匹配专业");
}

function ScoreFields({ draft, disabled, onSave, onSample }) {
  const fields = [
    { key: "score", label: "总分", min: 0, max: 900 },
    { key: "rank", label: "位次", min: 1, max: 9999999 },
  ];
  function save(event) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    onSave(Object.fromEntries(fields.map(({ key }) => [key, form.get(key) === "" ? null : Number(form.get(key))])));
  }

  return <section className="panel">
    <header className="panel-header"><h3>成绩单与核对</h3>
      <button type="button" disabled={disabled} onClick={onSample}>试用示例照片</button>
    </header>
    <form key={JSON.stringify([draft.score, draft.rank])} className="score-form" onSubmit={save}>
      {fields.map(({ key, label, min, max }) => <label key={key}>{label}
        <input name={key} type="number" min={min} max={max} defaultValue={draft[key]?.value ?? ""} disabled={disabled} />
        <span className="muted">{draft[key] ? sourceNames[draft[key].source] + (draft[key].confirmed ? " · 已确认" : " · 待核对") : "待补充"}</span>
      </label>)}
      <button type="submit" disabled={disabled}>保存并确认</button>
    </form>
  </section>;
}

function ChoiceForm({ catalog, disabled, onAdd }) {
  const [collegeId, setCollege] = useState("");
  const [majorId, setMajor] = useState("");
  const college = catalog.colleges.find(option => option.id === collegeId);
  return <form className="choice-form" onSubmit={event => {
    event.preventDefault();
    onAdd({ college_id: collegeId, major_id: majorId });
  }}>
    <label>院校<select value={collegeId} required disabled={disabled} onChange={event => {
      setCollege(event.target.value);
      setMajor("");
    }}>
      <option value="">选择院校</option>
      {catalog.colleges.map(option => <option key={option.id} value={option.id}>{option.name}</option>)}
    </select></label>
    <label>专业<select value={majorId} required disabled={disabled || !college} onChange={event => setMajor(event.target.value)}>
      <option value="">选择专业</option>
      {catalog.majors.filter(option => college?.majors.includes(option.id)).map(option =>
        <option key={option.id} value={option.id}>{option.name}</option>)}
    </select></label>
    <button type="submit" disabled={disabled || !majorId}>加入草稿</button>
  </form>;
}

function Review({ draft, catalog, screenshot, busy, onApprove }) {
  const [checked, setChecked] = useState(false);
  const { review } = draft;
  const approval = checkedApproval(draft, review.review_id, checked);
  const allMatch = review.checks.length > 0 && review.checks.every(check => check.matches);

  return <section className="panel">
    <header className="panel-header"><h3>网页核对</h3><span className="pill">{allMatch ? "核对一致" : "待处理"}</span></header>
    <div className="table-scroll">
      <table><thead><tr><th>顺序</th><th>草稿</th><th>网页实际值</th><th>结果</th></tr></thead>
        <tbody>{review.checks.map(check => <tr key={check.order}>
          <td>{check.order}</td><td>{choiceName(catalog, check.expected)}</td>
          <td>{choiceName(catalog, check.actual)}</td><td>{check.matches ? "一致" : "待处理"}</td>
        </tr>)}</tbody>
      </table>
    </div>
    {screenshot && <details className="preview-image"><summary>查看模拟站预填截图</summary>
      <img src={"data:image/png;base64," + screenshot} alt="Playwright 实际预填后的模拟志愿网页" />
    </details>}
    {draft.status === "review" && allMatch && <div className="confirmation">
      <label className="check-label"><input type="checkbox" disabled={busy} checked={checked}
        onChange={event => setChecked(event.target.checked)} />我已核对当前志愿及顺序，同意提交到模拟站。</label>
      <button className="primary" type="button" disabled={!approval || busy} onClick={() => onApprove(approval)}>
        确认并提交
      </button>
    </div>}
    {draft.status === "submitting" && <p className="muted" role="status">已确认，正在查询模拟站提交结果。</p>}
  </section>;
}

export function Workbench({
  opened, onClose, draft, catalog, screenshot, events, busy, notice, onSaveScores, onSample,
  onAddChoice, onChoices, onPreview, onApprove,
}) {
  const dialog = useRef(null);
  useEffect(() => {
    const node = dialog.current;
    if (opened && !node.open) node.showModal();
    if (!opened && node.open) node.close();
  }, [opened]);

  const locked = busy || draft.status === "submitting" || draft.status === "submitted";
  const steps = { collecting: "整理草稿", review: "网页核对", submitting: "确认提交", submitted: "查看回执" };

  function move(index, step) {
    const choices = [...draft.choices];
    const target = index + step;
    [choices[index], choices[target]] = [choices[target], choices[index]];
    onChoices(choices);
  }

  return <dialog ref={dialog} className="workbench" aria-labelledby="workbench-title" onClose={onClose}>
    <header className="drawer-header">
      <div><h2 id="workbench-title">填报工作台</h2><p className="muted">提交目标是内置模拟站</p></div>
      <button className="icon-button" aria-label="关闭填报工作台" type="button" onClick={onClose}><X size={21} /></button>
    </header>
    <div className="drawer-body">
      <ol className="workflow-steps" aria-label="模拟填报进度">
        {Object.entries(steps).map(([key, label], index) => <li key={key} aria-current={key === draft.status ? "step" : undefined}>
          <span>{index + 1}</span>{label}
        </li>)}
      </ol>
      {notice && <p className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>{notice.text}</p>}
      <ScoreFields draft={draft} disabled={locked} onSave={onSaveScores} onSample={onSample} />
      <section className="panel">
        <header className="panel-header"><div><h3>模拟志愿草稿</h3>
          <p className="muted">版本 {draft.revision + 1} · {draft.choices.length} / {catalog.max_choices}</p></div></header>
        {draft.choices.length ? <ol className="choice-list">
          {draft.choices.map((choice, index) => <li key={choice.college_id + choice.major_id}>
            <span>{index + 1}. {choiceName(catalog, choice)}</span>
            <div className="choice-actions">
              <button type="button" aria-label={"上移第 " + (index + 1) + " 志愿"} disabled={locked || index === 0} onClick={() => move(index, -1)}>上移</button>
              <button type="button" aria-label={"下移第 " + (index + 1) + " 志愿"} disabled={locked || index + 1 === draft.choices.length} onClick={() => move(index, 1)}>下移</button>
              <button type="button" aria-label={"移除第 " + (index + 1) + " 志愿"} disabled={locked} onClick={() => onChoices(draft.choices.filter((_, position) => position !== index))}>移除</button>
            </div>
          </li>)}
        </ol> : <p className="muted">可以从模拟目录选择，也可以通过对话补充。</p>}
        <ChoiceForm key={draft.id} catalog={catalog} disabled={locked || draft.choices.length >= catalog.max_choices} onAdd={onAddChoice} />
        <button className="primary" type="button" disabled={locked || !draft.choices.length} onClick={onPreview}>
          预填并核对网页
        </button>
      </section>
      {draft.review && <Review key={draft.review.review_id} draft={draft} catalog={catalog}
        screenshot={screenshot?.reviewId === draft.review.review_id ? screenshot.data : null}
        busy={busy} onApprove={onApprove} />}
      {draft.receipt && <section className="panel receipt">
        <h3>模拟站已收件</h3>
        <p>回执号 <output aria-label="回执号">{draft.receipt.number}</output></p>
        <p className="muted">{new Date(draft.receipt.submitted_at).toLocaleString("zh-CN")}</p>
        <a href={client.receiptPage(draft.id)} target="_blank" rel="noreferrer">在模拟站查看已提交志愿</a>
      </section>}
      <section className="panel"><h3>浏览器进度</h3>
        {events.length ? <ul className="activity" aria-live="polite">{events.map(item => <li key={item.id}>{item.text}</li>)}</ul>
          : <p className="muted">等待预填任务。</p>}
      </section>
    </div>
  </dialog>;
}
