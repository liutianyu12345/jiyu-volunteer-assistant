import { ArrowUpRight, BookOpen, ClipboardList, Compass, Plus, GraduationCap, SquarePen } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { client, emptyProfile } from "./api.js";
import { Composer, Conversation } from "./Chat.jsx";
import { OfficialQuery } from "./Official.jsx";
import { Workbench } from "./Workbench.jsx";

const draftKey = "admissions-pilotdeck-draft";
const conversationKey = "admissions-pilotdeck-chat";
const sampleChoices = "第一志愿 星澜理工 大数据\n第二志愿 澄湾学院 视觉传达";
const keyOf = (role, text) => ({ id: crypto.randomUUID(), role, text });

function savedConversation(id) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(conversationKey));
    return saved?.id === id && Array.isArray(saved.turns) ? saved : null;
  } catch {
    return null;
  }
}

function samplePhoto() {
  const canvas = document.createElement("canvas");
  canvas.width = 870;
  canvas.height = 440;
  const context = canvas.getContext("2d");
  context.fillStyle = "#fff";
  context.fillRect(0, 0, canvas.width, canvas.height);
  context.fillStyle = "#172036";
  context.font = 'bold 47px "Microsoft YaHei", sans-serif';
  context.fillText("模拟高考成绩单", 70, 98);
  context.font = '40px "Microsoft YaHei", sans-serif';
  context.fillText("高考总分：628", 70, 226);
  context.fillText("全省位次：12345", 70, 311);
  return new Promise(resolve => canvas.toBlob(resolve, "image/png"));
}

function Welcome({ onOfficial, onAdvice, onMock }) {
  const starters = [
    { icon: BookOpen, title: "查江苏本科批", description: "按选科找专业，查看位次和官方来源", click: onOfficial },
    { icon: Compass, title: "我还不确定报什么", description: "从兴趣和想做的工作开始", click: onAdvice },
    { icon: ClipboardList, title: "试填一份模拟志愿", description: "体验网页预填、核对和回执", click: onMock },
  ];
  return <section className="welcome">
    <div className="welcome-emblem"><GraduationCap size={30} aria-hidden="true" /></div>
    <p className="eyebrow">江苏 · 2026 普通本科批</p>
    <h2>查专业、看位次，<br />整理你的志愿。</h2>
    <div className="starters">
      {starters.map(({ icon: Icon, title, description, click }) => <button key={title} type="button" className="starter" onClick={click}>
        <Icon size={20} aria-hidden="true" />
        <strong>{title}</strong><small>{description}</small><ArrowUpRight className="starter-arrow" size={16} aria-hidden="true" />
      </button>)}
    </div>
  </section>;
}

function SimulatedSuggestions({ options, busy, onAdd, onOfficial }) {
  if (!options.length) return null;
  return <section className="panel simulated-suggestions" aria-label="模拟专业建议">
    <header className="panel-header"><h3>专业方向建议</h3><span className="pill">模拟目录</span></header>
    {options.map(option => <article className="recommendation" key={option.major_id}>
      <h4>{option.name}</h4>
      <p>{option.reason}。主要学习{option.study}。常见就业方向包括{option.careers}。</p>
      {option.trend && <p className="muted">{option.trend.source} · {option.trend.period} · 关注量 {option.trend.value}</p>}
      <div className="choice-actions">{option.schools.map(school =>
        <button key={school.college_id} disabled={busy} onClick={() => onAdd({ college_id: school.college_id, major_id: option.major_id })}>
          加入 {school.name}
        </button>)}</div>
    </article>)}
    <button type="button" disabled={busy} onClick={onOfficial}>按兴趣查江苏官方计划</button>
  </section>;
}

export function App() {
  const [draft, setDraft] = useState(null);
  const [catalog, setCatalog] = useState(null);
  const [jiangsuCatalog, setJiangsuCatalog] = useState(null);
  const [initError, setInitError] = useState("");
  const [turns, setTurns] = useState([]);
  const [quickReplies, setQuickReplies] = useState([]);
  const [suggestions, setSuggestions] = useState([]);
  const [topic, setTopic] = useState(null);
  const [profile, setProfile] = useState(emptyProfile);
  const [text, setText] = useState("");
  const [workbench, setWorkbench] = useState(false);
  const [notice, setNotice] = useState(null);
  const [availablePhoto, setAvailablePhoto] = useState(null);
  const [screenshot, setScreenshot] = useState(null);
  const [events, setEvents] = useState([]);
  const [busy, setBusy] = useState(false);
  const active = useRef(false);

  function addTurn(role, value) {
    if (value) setTurns(current => [...current, keyOf(role, value)].slice(-32));
  }

  useEffect(() => {
    let canceled = false;
    async function load() {
      try {
        const [simulated, official] = await Promise.all([client.catalog(), client.jiangsuCatalog()]);
        const savedId = localStorage.getItem(draftKey);
        let restored;
        if (savedId) {
          try { restored = await client.draft(savedId); }
          catch (error) { if (error.status !== 404) throw error; }
        }
        const next = restored || await client.create();
        if (canceled) return;
        const conversation = savedConversation(next.id);
        if (conversation) {
          setTurns(conversation.turns);
          setTopic(conversation.topic);
          setProfile(conversation.profile || emptyProfile);
          setQuickReplies(conversation.quickReplies || []);
          setSuggestions(conversation.suggestions || []);
        }
        setCatalog(simulated);
        setJiangsuCatalog(official);
        setDraft(next);
      } catch (error) {
        if (!canceled) setInitError(error.message);
      }
    }
    void load();
    return () => { canceled = true; };
  }, []);

  useEffect(() => {
    if (!draft) return;
    try {
      localStorage.setItem(draftKey, draft.id);
      sessionStorage.setItem(conversationKey, JSON.stringify({
        id: draft.id, turns, topic, profile, quickReplies, suggestions,
      }));
    } catch { /* Continue in memory if browser storage is unavailable. */ }
  }, [draft?.id, turns, topic, profile, quickReplies, suggestions]);

  useEffect(() => {
    if (!draft) return undefined;
    setEvents([]);
    const feed = new EventSource(client.events(draft.id));
    feed.onmessage = event => {
      try {
        const item = { id: event.lastEventId, text: JSON.parse(event.data) };
        setEvents(current => current.some(prior => prior.id === item.id) ? current : [...current, item].slice(-5));
      } catch { /* Skip a malformed server event. */ }
    };
    return () => feed.close();
  }, [draft?.id]);

  useEffect(() => {
    if (draft?.status !== "submitting") return undefined;
    let canceled = false;
    const timer = setInterval(async () => {
      try {
        const updated = await client.draft(draft.id);
        if (!canceled && updated.status !== "submitting") {
          clearInterval(timer);
          setDraft(updated);
          if (updated.receipt) addTurn("assistant", "模拟站已收到志愿。回执号 " + updated.receipt.number + "。");
        }
      } catch { /* Retry the read-only status check. */ }
    }, 1200);
    return () => { canceled = true; clearInterval(timer); };
  }, [draft?.id, draft?.status]);

  async function run(task) {
    if (!draft || active.current) return;
    active.current = true;
    setBusy(true);
    setNotice(null);
    try {
      await task(draft);
    } catch (error) {
      setNotice({ text: error.message, error: true });
      if ([0, 409, 502].includes(error.status)) {
        try { setDraft(await client.draft(draft.id)); } catch { /* Keep the last known draft. */ }
      }
    } finally {
      active.current = false;
      setBusy(false);
    }
  }

  function startNew() {
    return run(async () => {
      const next = await client.create();
      setDraft(next);
      setTurns([]);
      setQuickReplies([]);
      setSuggestions([]);
      setTopic(null);
      setProfile(emptyProfile);
      setScreenshot(null);
      setAvailablePhoto(null);
      setText("");
      setWorkbench(false);
    });
  }

  function send(message = text, overrideTopic, nextProfile = profile) {
    const content = message.trim();
    if (!content) return;
    return run(async current => {
      setText("");
      setQuickReplies([]);
      const mock = /模拟|星澜|云岫|澄湾/.test(content);
      const targetTopic = overrideTopic === undefined ? (mock ? null : topic) : overrideTopic;
      try {
        const update = await client.chat(current.id, content, targetTopic, nextProfile);
        addTurn("user", content);
        addTurn("assistant", update.reply);
        setDraft(update.draft);
        setSuggestions(update.suggestions || []);
        if (update.jiangsu) {
          setTopic("jiangsu");
          setProfile(update.jiangsu);
          setQuickReplies(update.quick_replies || []);
        } else {
          setTopic(null);
          if (update.reply.includes("哪些学科")) setQuickReplies(["我喜欢数学和编程", "我喜欢写作", "我喜欢画画和设计"]);
          if (update.reply.includes("更倾向哪类工作")) setQuickReplies(["我想做数据分析", "我想做工程研发", "都可以"]);
        }
      } catch (error) {
        setText(content);
        throw error;
      }
    });
  }

  function upload(file, sample = false) {
    return run(async current => {
      setAvailablePhoto(file);
      if (file.size > 8 * 1024 * 1024) throw new Error("成绩单照片不能超过 8 MB。");
      const update = await client.scorecard(current.id, file);
      setAvailablePhoto(null);
      setDraft(update.draft);
      addTurn("user", sample ? "使用示例成绩单" : "上传成绩单照片");
      addTurn("assistant", update.reply + "\n可以在「填报工作台」核对成绩。");
      setNotice({ text: update.reply, error: false });
    });
  }

  function reorder(choices) {
    return run(async current => {
      setDraft(await client.choices(current, choices));
      setScreenshot(null);
    });
  }

  function addChoice(choice) {
    return run(async current => {
      const next = await client.choices(current, [...current.choices, choice]);
      setDraft(next);
      setScreenshot(null);
      setNotice({ text: "已加入模拟志愿草稿。", error: false });
    });
  }

  function preview() {
    return run(async current => {
      const update = await client.preview(current);
      setDraft(update.draft);
      setScreenshot({ reviewId: update.draft.review?.review_id, data: update.screenshot });
      const checks = update.draft.review?.checks || [];
      addTurn("assistant", checks.length && checks.every(check => check.matches)
        ? "模拟站已预填并核对 " + checks.length + " 条志愿。请在填报工作台确认顺序，再提交。"
        : "网页预填后发现待处理项目，请在填报工作台核对。");
    });
  }

  function approve(confirmation) {
    return run(async current => {
      const updated = await client.approve(current, confirmation);
      setDraft(updated);
      if (updated.receipt) addTurn("assistant", "模拟站已收到志愿。回执号 " + updated.receipt.number + "。");
    });
  }

  const empty = draft && !turns.length && topic !== "jiangsu";
  const canEdit = draft && !["submitting", "submitted"].includes(draft.status);
  const startOfficial = () => send("查江苏本科批", "jiangsu");
  function mockExample() {
    setTopic(null);
    setText(sampleChoices);
    requestAnimationFrame(() => document.querySelector(".pd-composer-container textarea")?.focus());
  }

  return <div className="app-shell">
    <header className="app-header">
      <div className="brand"><span className="brand-mark"><GraduationCap size={22} aria-hidden="true" /></span>
        <div><h1>高考志愿助手</h1><p>查资料、聊专业、整理志愿</p></div>
      </div>
      <div className="header-actions">
        <button type="button" disabled={!draft || busy} onClick={startNew}><Plus size={17} aria-hidden="true" /> 新对话</button>
        <button type="button" disabled={!draft} className="secondary" onClick={() => setWorkbench(true)}>
          <SquarePen size={16} aria-hidden="true" /> 填报工作台 <span className="count">{draft?.choices.length ?? 0}</span>
        </button>
      </div>
    </header>
    <main className="chat-shell">
      <Conversation turns={turns} busy={busy}
        welcome={empty ? <Welcome onOfficial={startOfficial} onAdvice={() => send("我还不确定报什么", null)} onMock={mockExample} /> : null}>
        {initError ? <div className="error" role="alert">{initError} <button onClick={() => location.reload()}>重试</button></div>
          : !draft && <p role="status" className="muted">正在连接本地志愿助手…</p>}
        {quickReplies.length > 0 && <div className="quick-replies" aria-label="快捷回复">
          {quickReplies.map(reply => <button key={reply} type="button" disabled={busy} onClick={() => send(reply)}>{reply}</button>)}
        </div>}
        {topic === "jiangsu" && jiangsuCatalog && <OfficialQuery catalog={jiangsuCatalog} profile={profile} setProfile={setProfile} isBusy={busy} />}
        <SimulatedSuggestions options={suggestions} busy={busy || !canEdit} onAdd={addChoice}
          onOfficial={() => send("按兴趣查江苏本科批", "jiangsu", { ...emptyProfile, keyword: draft.interests.join(" ").slice(0, 80) })} />
      </Conversation>
      <div className="composer-slot">
        {notice && !workbench && <div className={notice.error ? "error" : "notice"} role={notice.error ? "alert" : "status"}>
          {notice.text} {availablePhoto && <button type="button" disabled={busy} onClick={() => upload(availablePhoto)}>重试上传</button>}
        </div>}
        <Composer text={text} setText={setText} onSend={() => send()} onFile={upload} onOfficial={startOfficial}
          canUpload={canEdit} busy={busy} disabled={!draft} official={topic === "jiangsu"} />
        <a className="attribution" href="https://github.com/OpenBMB/PilotDeck/tree/8492d17be5e497c9dc11b4b57191fa3448eb5984/ui"
          target="_blank" rel="noreferrer">前端基于 PilotDeck · AGPL-3.0</a>
      </div>
    </main>
    {draft && catalog && <Workbench opened={workbench} onClose={() => setWorkbench(false)}
      draft={draft} catalog={catalog} screenshot={screenshot} events={events} busy={busy} notice={notice}
      onSaveScores={fields => run(async current => {
        setDraft(await client.scores(current.id, fields));
        setNotice({ text: "已保存核对后的成绩。", error: false });
      })}
      onSample={async () => {
        const image = await samplePhoto();
        if (image) await upload(image, true);
      }}
      onAddChoice={addChoice} onChoices={reorder} onPreview={preview} onApprove={approve} />}
  </div>;
}
