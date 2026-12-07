import { ArrowUpRight, ExternalLink } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { client } from "./api.js";

const number = value => new Intl.NumberFormat("zh-CN").format(value);

function Source({ source, label, locator }) {
  return <li><a href={source.url} target="_blank" rel="noreferrer">{label} · {source.publisher} <ExternalLink size={13} aria-hidden="true" /></a>
    {locator && <span className="muted"> · {locator}</span>}
  </li>;
}

function rankText(reference) {
  if (reference.rank == null) return "暂无位次";
  if (reference.rank_low == null) return "最低分位次 " + number(reference.rank);
  return "同分位次 " + number(reference.rank_low) + "–" + number(reference.rank);
}

function rankComparison(reference) {
  const difference = reference.rank_difference;
  if (difference == null) return null;
  if (difference === 0) {
    return reference.rank_low == null ? "你的位次与参考位次相同" : "你的位次落在该分数的同分区间";
  }
  return "你的位次比参考" + (reference.rank_low == null ? "位次" : "区间边界") +
    (difference > 0 ? "靠前 " : "靠后 ") + number(Math.abs(difference)) + " 位";
}

function Recommendation({ item }) {
  const { reference } = item;
  return <article className="recommendation">
    <h4>{item.major}</h4>
    <p>{item.college} · {item.group_code} 专业组 · 计划 {item.quota} 人</p>
    <p className="muted">首选 {item.first_subject} · 再选 {item.required_electives.join("、") || "不限"}
      {item.major_code && " · 专业代号 " + item.major_code}</p>
    {item.matched_keywords.length > 0 && <p className="muted">匹配兴趣 {item.matched_keywords.join("、")}</p>}
    {item.notes && <p className="muted">{item.notes}</p>}
    {reference ? <>
      <p className="rank-line">{reference.year} 年{reference.level}最低分 {reference.score} · {rankText(reference)}</p>
      <p className="muted">{rankComparison(reference)}</p>
    </> : <p className="muted">暂无可对照的录取位次</p>}
    <details><summary>查看官方来源</summary>
      <ul className="source-list">
        <Source source={item.source} label="招生计划原文" locator={item.group_code + " 专业组"} />
        {reference && <Source source={reference.source} label={reference.level + "数据原文"} locator={reference.locator} />}
        {reference?.rank_source && <Source source={reference.rank_source} label="逐分段统计表" locator={"第 1 页 · " + reference.score + " 分"} />}
      </ul>
    </details>
  </article>;
}

export function OfficialQuery({ catalog, profile, setProfile, isBusy }) {
  const [advanced, setAdvanced] = useState(false);
  const [rankDraft, setRankDraft] = useState(profile.rank ?? "");
  const [result, setResult] = useState(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const requestVersion = useRef(0);
  const form = useRef(null);

  useEffect(() => {
    requestVersion.current += 1;
    setPending(false);
    setResult(null);
    setError("");
  }, [profile]);

  useEffect(() => setRankDraft(profile.rank ?? ""), [profile.rank]);
  useEffect(() => () => { requestVersion.current += 1; }, []);

  const ready = Boolean(profile.first_subject && profile.electives.length === 2);
  const known = [
    profile.first_subject && "首选 " + profile.first_subject,
    profile.electives.length && "再选 " + profile.electives.join("、"),
    profile.rank && "位次 " + number(profile.rank),
    profile.keyword && "兴趣 " + profile.keyword,
  ].filter(Boolean);

  function toggleElective(subject) {
    const selected = profile.electives;
    if (selected.includes(subject)) setProfile({ ...profile, electives: selected.filter(value => value !== subject) });
    else if (selected.length < 2) setProfile({ ...profile, electives: [...selected, subject] });
  }

  async function search(page = 1) {
    if (!ready || pending || isBusy || !form.current.reportValidity()) return;
    setError("");
    const ticket = ++requestVersion.current;
    setPending(true);
    try {
      const data = await client.recommend(profile, page);
      if (ticket === requestVersion.current) setResult(data);
    } catch (failure) {
      if (ticket === requestVersion.current) setError(failure.message);
    } finally {
      if (ticket === requestVersion.current) setPending(false);
    }
  }

  return <section className="panel official-panel" aria-label="江苏普通本科批官方数据">
    <header className="panel-header"><div><h3>江苏普通本科批</h3>
      <p className="muted">{catalog.year} 年 · {catalog.colleges.length} 所院校 · {catalog.row_count} 条计划</p></div>
      <span className="pill">官方资料</span>
    </header>
    <p className="profile">{known.length ? known.join(" / ") : "先告诉助手你的首选科目和两门再选科目。"}</p>
    <details className="official-controls" open={advanced}
      onToggle={event => setAdvanced(event.currentTarget.open)}>
      <summary>手动调整筛选条件</summary>
      <form ref={form} className="official-form" onSubmit={event => { event.preventDefault(); void search(); }}>
        <label>首选科目
          <select aria-label="首选科目" value={profile.first_subject ?? ""}
            onChange={event => setProfile({ ...profile, first_subject: event.target.value || null })}>
            <option value="">选择物理或历史</option><option>物理</option><option>历史</option>
          </select>
        </label>
        <fieldset><legend>两门再选科目</legend>
          <div className="electives">{catalog.electives.map(subject => <label className="check-label" key={subject}>
            <input type="checkbox" checked={profile.electives.includes(subject)}
              disabled={profile.electives.length === 2 && !profile.electives.includes(subject)}
              onChange={() => toggleElective(subject)} />{subject}
          </label>)}</div>
        </fieldset>
        <label>同科类位次（可选）
          <input type="number" min="1" max="9999999" value={rankDraft} placeholder="例如 30000"
            onChange={event => {
              const value = event.target.value;
              setRankDraft(value);
              if (event.target.validity.valid) setProfile({ ...profile, rank: value ? Number(value) : null });
            }} />
        </label>
        <label>院校
          <select value={profile.college}
            onChange={event => setProfile({ ...profile, college: event.target.value })}>
            <option value="">全部已收录院校</option>
            {catalog.colleges.map(college => <option key={college.id} value={college.id}>{college.name}</option>)}
          </select>
        </label>
        <label>兴趣或专业（可选）
          <input value={profile.keyword} maxLength={80} placeholder="例如 编程、汉语言"
            onChange={event => setProfile({ ...profile, keyword: event.target.value })} />
        </label>
      </form>
    </details>
    <button type="button" className="primary" disabled={!ready || pending || isBusy}
      onClick={() => { if (!form.current.checkValidity()) setAdvanced(true); else void search(); }}>
      {pending ? "正在筛选…" : "筛选专业"} <ArrowUpRight size={17} aria-hidden="true" />
    </button>
    {error && <p className="error" role="alert">{error}</p>}
    {result && <div className="recommendations">
      <p className="muted">{result.total ? "找到 " + result.total + " 个选科匹配的选项。位次差供参考。" : "已收录院校中暂无匹配项。可以调整关键词或选科条件。"}</p>
      {result.items.map(item => <Recommendation key={[item.college, item.group_code, item.major_code || item.major].join("-")} item={item} />)}
      {result.total > result.page_size && <nav className="pagination" aria-label="推荐分页">
        <button disabled={pending || result.page <= 1} onClick={() => void search(result.page - 1)}>上一页</button>
        <span>{result.page} / {Math.ceil(result.total / result.page_size)}</span>
        <button disabled={pending || result.page * result.page_size >= result.total} onClick={() => void search(result.page + 1)}>下一页</button>
      </nav>}
    </div>}
  </section>;
}
