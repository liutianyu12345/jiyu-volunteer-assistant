"use strict";

const byId = id => document.getElementById(id);
const scoreFields = ["score", "rank"];
let chatTopic = null;
let exchange = [];
const sessionKey = "admissions-conversation";
let catalog;
let draft;
let busy = false;
let eventSource;
let submitPoll;
let colleges;
let majors;

async function request(path, options = {}) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(typeof data.detail === "string" ? data.detail : "输入不符合模拟填报规则。");
    error.status = response.status;
    throw error;
  }
  return data;
}

function jsonRequest(path, method, payload) {
  return request(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload)
  });
}

function apiPath(suffix = "") {
  return "/api/drafts/" + draft.id + suffix;
}

function showNotice(message, isError = false) {
  const target = byId("workbench").open ? "workbench-notice" : "notice";
  for (const id of ["notice", "workbench-notice"]) {
    const notice = byId(id);
    notice.textContent = id === target ? message : "";
    notice.classList.toggle("error", isError);
    notice.hidden = !message || id !== target;
  }
}

function updateControls() {
  const locked = !draft || busy || ["submitting", "submitted"].includes(draft.status);
  for (const control of document.querySelectorAll("[data-edit]")) {
    control.disabled = locked || control.dataset.blocked === "true";
  }
  for (const control of document.querySelectorAll("[data-chat]")) control.disabled = !draft || busy;
  byId("new-draft").disabled = busy;
  byId("approval-area").hidden = draft?.status !== "review" || !draft?.review?.checks?.length
    || draft.review.checks.some(check => !check.matches);
  byId("preview").disabled = locked || !draft?.choices.length;
  byId("approve").disabled = locked || byId("approval-area").hidden || !byId("confirm").checked;
  byId("add-choice").disabled = locked || !byId("major").value || draft.choices.length >= catalog.max_choices;
}

async function run(action) {
  if (busy) return;
  busy = true;
  showNotice("");
  updateControls();
  try {
    await action();
  } catch (error) {
    showNotice(error.message || "操作失败，请重试。", true);
    if (draft && (error.status === 409 || error.status === 502 || draft.status === "submitting")) {
      try { renderDraft(await request(apiPath())); } catch { /* retain the prior state */ }
    }
  } finally {
    busy = false;
    updateControls();
  }
}

function choiceLabel(choice) {
  if (!choice) return "空白";
  return (colleges.get(choice.college_id)?.name ?? "未匹配院校") + " · "
    + (majors.get(choice.major_id)?.name ?? "未匹配专业");
}

function actionButton(label, action, group) {
  const button = document.createElement("button");
  button.type = "button";
  button.className = "quiet";
  button.textContent = label;
  button.dataset.edit = "";
  button.addEventListener("click", () => run(action));
  group.append(button);
  return button;
}

function renderChoices() {
  const list = byId("draft-choices");
  list.replaceChildren();
  draft.choices.forEach((choice, index) => {
    const row = document.createElement("li");
    row.className = "choice";
    const info = document.createElement("div");
    info.className = "choice-info";
    const number = document.createElement("span");
    number.className = "choice-number";
    number.textContent = String(index + 1);
    const label = document.createElement("span");
    label.textContent = choiceLabel(choice);
    info.append(number, label);
    const actions = document.createElement("div");
    actions.className = "actions";

    async function move(offset) {
      const next = [...draft.choices];
      const other = index + offset;
      [next[index], next[other]] = [next[other], next[index]];
      await saveChoices(next);
    }

    const up = actionButton("上移", () => move(-1), actions);
    up.dataset.blocked = index === 0;
    up.setAttribute("aria-label", "上移第 " + (index + 1) + " 志愿");
    const down = actionButton("下移", () => move(1), actions);
    down.dataset.blocked = index === draft.choices.length - 1;
    down.setAttribute("aria-label", "下移第 " + (index + 1) + " 志愿");
    const remove = actionButton("移除", () => saveChoices(draft.choices.filter((_, i) => i !== index)), actions);
    remove.setAttribute("aria-label", "移除第 " + (index + 1) + " 志愿");
    row.append(info, actions);
    list.append(row);
  });
  byId("workspace-count").textContent = draft.choices.length;
  byId("empty-choices").hidden = draft.choices.length > 0;
  byId("choice-limit").textContent = "按意向排序 · " + draft.choices.length + " / " + catalog.max_choices;
  byId("draft-revision").textContent = "草稿版本 " + (draft.revision + 1);
}

function renderReview(resetApproval) {
  const review = draft.review;
  byId("review-card").hidden = !review;
  if (resetApproval) {
    byId("confirm").checked = false;
    byId("screenshot-box").hidden = true;
    byId("screenshot").removeAttribute("src");
  }
  const rows = byId("review-rows");
  rows.replaceChildren();
  if (!review) return;
  byId("review-status").textContent = review.checks.every(check => check.matches) ? "核对一致" : "待处理";
  for (const check of review.checks) {
    const row = rows.insertRow();
    row.insertCell().textContent = check.order;
    row.insertCell().textContent = choiceLabel(check.expected);
    row.insertCell().textContent = choiceLabel(check.actual);
    const status = row.insertCell();
    status.textContent = check.matches ? "一致" : "待处理";
    status.className = check.matches ? "match" : "mismatch";
  }
}

function renderDraft(next) {
  const previous = draft;
  draft = next;
  for (const field of scoreFields) {
    const fact = draft[field];
    if (previous?.id !== draft.id || JSON.stringify(previous[field]) !== JSON.stringify(fact)) {
      byId(field).value = fact?.value ?? "";
      const source = { photo: "照片识别", conversation: "对话补充", manual: "手动录入" }[fact?.source];
      byId(field + "-source").textContent = fact
        ? source + (fact.confirmed ? " · 已确认" : " · 待核对")
        : "待补充";
    }
  }
  renderChoices();
  renderReview(previous?.review?.review_id !== draft.review?.review_id || previous?.id !== draft.id);

  byId("receipt-card").hidden = !draft.receipt;
  if (draft.receipt) {
    byId("receipt-number").textContent = draft.receipt.number;
    byId("receipt-time").textContent = new Date(draft.receipt.submitted_at).toLocaleString("zh-CN");
    byId("receipt-link").href = "/mock/" + draft.id;
  }
  for (const item of document.querySelectorAll(".progress li")) {
    if (item.dataset.step === draft.status) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
  clearTimeout(submitPoll);
  if (draft.status === "submitting") {
    submitPoll = setTimeout(() => run(async () => renderDraft(await request(apiPath()))), 1500);
  }
  updateControls();
}

function watchEvents() {
  eventSource?.close();
  const items = byId("events");
  items.replaceChildren();
  const placeholder = document.createElement("li");
  placeholder.textContent = "等待预填任务。";
  items.append(placeholder);
  eventSource = new EventSource(apiPath("/events"));
  eventSource.onmessage = event => {
    placeholder.remove();
    const item = document.createElement("li");
    item.textContent = JSON.parse(event.data);
    items.append(item);
    while (items.children.length > 5) items.firstChild.remove();
  };
}

function scrollThread() {
  const thread = byId("thread");
  thread.scrollTop = thread.scrollHeight;
}

function rememberExchange() {
  try {
    sessionStorage.setItem(sessionKey, JSON.stringify({
      draftId: draft?.id, turns: exchange.slice(-32), topic: chatTopic,
      profile: chatTopic === "jiangsu" ? window.jiangsuProfile?.() : null,
    }));
  } catch { /* the current conversation can still continue in memory */ }
}

function addMessage(role, text, persist = true) {
  if (!text) return;
  if (persist && (role === "assistant" || role === "user")) {
    exchange.push({ role, text });
    exchange = exchange.slice(-32);
    rememberExchange();
  }
  const message = document.createElement("p");
  message.className = "message " + role;
  message.textContent = text;
  byId("messages").append(message);
  byId("welcome").hidden = true;
  scrollThread();
  return message;
}

function showSuggestions(suggestions) {
  if (!suggestions.length) return;
  const container = document.createElement("div");
  container.className = "suggestions";
  container.setAttribute("aria-label", "模拟专业建议");
  container.append(Object.assign(document.createElement("p"), {
    className: "hint", textContent: "模拟专业建议",
  }));
  const browse = document.createElement("button");
  browse.type = "button";
  browse.className = "quiet official-followup";
  browse.textContent = "按兴趣查江苏官方计划";
  browse.addEventListener("click", () => window.showJiangsu({
    keyword: draft.interests.join(" ").slice(0, 80),
  }));
  container.append(browse);
  byId("messages").append(container);
  for (const suggestion of suggestions) {
    const card = document.createElement("article");
    card.className = "suggestion";
    const title = document.createElement("h3");
    title.textContent = suggestion.name;
    const details = document.createElement("p");
    details.textContent = suggestion.reason + "。学习内容包括" + suggestion.study + "。常见就业方向有" + suggestion.careers + "。";
    card.append(title, details);
    if (suggestion.trend) {
      const trend = document.createElement("p");
      const { value, source, period } = suggestion.trend;
      trend.textContent = source + " · " + period + " · 关注量 " + value;
      card.append(trend);
    }
    const actions = document.createElement("div");
    actions.className = "actions";
    for (const school of suggestion.schools) {
      actionButton("加入 " + school.name, () => appendChoice(school.college_id, suggestion.major_id), actions);
    }
    card.append(actions);
    container.append(card);
  }
  scrollThread();
}

function selectMajors() {
  const school = colleges.get(byId("college").value);
  const select = byId("major");
  select.replaceChildren(new Option("选择专业", ""));
  for (const majorId of school?.majors ?? []) select.add(new Option(majors.get(majorId).name, majorId));
  select.dataset.blocked = !school;
  updateControls();
}

async function saveChoices(choices) {
  renderDraft(await jsonRequest(apiPath("/choices"), "PUT", { revision: draft.revision, choices }));
}

async function appendChoice(college_id, major_id) {
  if (draft.choices.length >= catalog.max_choices) throw new Error("草稿已达到模拟站的志愿条数上限。");
  await saveChoices([...draft.choices, { college_id, major_id }]);
}

async function openDraft(next, restore = false) {
  localStorage.setItem("admissions-draft", next.id);
  byId("messages").replaceChildren();
  byId("chat-input").value = "";
  byId("scorecard").value = "";
  byId("college").value = "";
  chatTopic = null;
  exchange = [];
  byId("welcome").hidden = false;
  byId("chat-input").placeholder = "说说你的选科、位次，或你感兴趣的专业…";
  byId("thread").scrollTop = 0;
  renderDraft(next);
  selectMajors();
  watchEvents();
  if (restore) {
    try {
      const saved = JSON.parse(sessionStorage.getItem(sessionKey));
      if (saved?.draftId === next.id && Array.isArray(saved.turns)) {
        exchange = saved.turns.slice(-32);
        for (const turn of exchange) addMessage(turn.role, turn.text, false);
        if (saved.topic === "jiangsu") await window.showJiangsu(saved.profile ?? {});
      }
    } catch { /* inaccessible browser storage does not block use */ }
  }
  rememberExchange();
}

async function uploadScorecard(file) {
  if (file.size > 8 * 1024 * 1024) throw new Error("成绩单照片不能超过 8 MB。");
  showNotice("正在本地识别成绩单……");
  const data = await request(apiPath("/scorecard"), { method: "POST", body: file });
  renderDraft(data.draft);
  if (byId("workbench").open) showNotice(data.reply);
  else {
    showNotice("");
    addMessage("user", "上传成绩单照片");
    addMessage("assistant", data.reply + "\n可以在「填报工作台」核对成绩。");
  }
}

function examplePhoto() {
  const canvas = document.createElement("canvas");
  canvas.width = 870;
  canvas.height = 440;
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#fff";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#14211c";
  ctx.font = 'bold 47px "Microsoft YaHei", "PingFang SC", sans-serif';
  ctx.fillText("模拟高考成绩单", 70, 98);
  ctx.font = '40px "Microsoft YaHei", "PingFang SC", sans-serif';
  ctx.fillText("高考总分：628", 70, 226);
  ctx.fillText("全省位次：12345", 70, 311);
  return new Promise(resolve => canvas.toBlob(resolve, "image/png"));
}

async function sendMessage() {
  const input = byId("chat-input");
  const message = input.value.trim();
  if (!message) return;
  input.value = "";
  addMessage("user", message);
  const pending = addMessage("assistant pending", "正在整理…", false);
  for (const replies of byId("messages").querySelectorAll(".quick-replies")) replies.remove();
  try {
    const isMock = /模拟|星澜|云岫|澄湾/.test(message);
    if (isMock) chatTopic = null;
    const data = await jsonRequest(apiPath("/chat"), "POST", {
      message, topic: chatTopic, official_profile: chatTopic === "jiangsu" ? window.jiangsuProfile?.() : null,
    });
    pending.remove();
    addMessage("assistant", data.reply);
    renderDraft(data.draft);
    showSuggestions(data.suggestions);
    if (data.jiangsu) {
      await window.showJiangsu(data.jiangsu, true);
      addQuickReplies(data.quick_replies);
    } else {
      const reply = data.reply;
      if (reply.includes("哪些学科")) addQuickReplies(["我喜欢数学和编程", "我喜欢写作", "我喜欢画画和设计"]);
      if (reply.includes("更倾向哪类工作")) addQuickReplies(["我想做数据分析", "我想做工程研发", "都可以"]);
    }
  } catch (error) {
    pending.remove();
    input.value = message;
    throw error;
  }
}

function addQuickReplies(replies = []) {
  if (!replies.length) return;
  const row = document.createElement("div");
  row.className = "quick-replies";
  row.setAttribute("aria-label", "快捷回复");
  for (const text of replies) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "quiet";
    button.dataset.chat = "";
    button.textContent = text;
    button.addEventListener("click", () => {
      byId("chat-input").value = text;
      run(sendMessage);
    });
    row.append(button);
  }
  byId("messages").append(row);
  scrollThread();
}

function handleForm(id, action) {
  byId(id).addEventListener("submit", event => {
    event.preventDefault();
    run(action);
  });
}

byId("new-draft").addEventListener("click", () => run(async () => openDraft(await request("/api/drafts", { method: "POST" }))));
byId("open-workbench").addEventListener("click", () => byId("workbench").showModal());
byId("chat-upload").addEventListener("click", () => byId("scorecard").click());
byId("chat-input").addEventListener("keydown", event => {
  if (event.key !== "Enter" || event.shiftKey || event.isComposing || event.keyCode === 229) return;
  event.preventDefault();
  if (!busy && event.currentTarget.value.trim()) byId("chat-form").requestSubmit();
});
byId("college").addEventListener("change", selectMajors);
byId("major").addEventListener("change", updateControls);
byId("confirm").addEventListener("change", updateControls);
byId("scorecard").addEventListener("change", () => run(async () => {
  const input = byId("scorecard");
  const file = input.files[0];
  if (file) {
    try { await uploadScorecard(file); } finally { input.value = ""; }
  }
}));
byId("example-photo").addEventListener("click", () => run(async () => {
  const file = await examplePhoto();
  if (!file) throw new Error("无法生成示例照片。");
  await uploadScorecard(file);
}));
byId("example-choice").addEventListener("click", () => {
  chatTopic = null;
  const input = byId("chat-input");
  input.value = "第一志愿 星澜理工 大数据\n第二志愿 澄湾学院 视觉传达";
  input.focus();
});
byId("example-advice").addEventListener("click", () => {
  chatTopic = null;
  byId("chat-input").value = "我还不确定报什么";
  run(sendMessage);
});
byId("preview").addEventListener("click", () => run(async () => {
  const data = await jsonRequest(apiPath("/preview"), "POST", { revision: draft.revision });
  renderDraft(data.draft);
  if (data.screenshot) {
    byId("screenshot").src = "data:image/png;base64," + data.screenshot;
    byId("screenshot-box").hidden = false;
  }
  const checks = data.draft.review?.checks ?? [];
  if (checks.length && checks.every(check => check.matches)) {
    addMessage("assistant", "模拟站已预填并核对 " + checks.length + " 条志愿。请在填报工作台确认顺序，再提交。");
  } else {
    addMessage("assistant", "预填完成，填报工作台里有待核对的项目。");
  }
  byId("review-card").scrollIntoView({ block: "nearest" });
}));
byId("approve").addEventListener("click", () => run(async () => {
  if (!byId("confirm").checked || !draft.review) return;
  renderDraft(await jsonRequest(apiPath("/approve"), "POST", {
    revision: draft.review.revision, review_id: draft.review.review_id
  }));
  if (draft.receipt) {
    addMessage("assistant", "模拟站已收到志愿。回执号 " + draft.receipt.number + "，可在填报工作台查看。");
    byId("receipt-card").scrollIntoView({ block: "nearest" });
  }
}));

handleForm("add-form", async () => {
  await appendChoice(byId("college").value, byId("major").value);
  byId("college").value = "";
  selectMajors();
});
handleForm("scores-form", async () => {
  const payload = Object.fromEntries(scoreFields.map(field => [
    field, byId(field).value === "" ? null : Number(byId(field).value)
  ]));
  renderDraft(await jsonRequest(apiPath("/scores"), "PUT", payload));
  showNotice("已保存已核对的成绩。");
});
handleForm("chat-form", sendMessage);

run(async () => {
  catalog = await request("/api/catalog");
  colleges = new Map(catalog.colleges.map(college => [college.id, college]));
  majors = new Map(catalog.majors.map(major => [major.id, major]));
  const select = byId("college");
  select.add(new Option("选择院校", ""));
  for (const college of catalog.colleges) select.add(new Option(college.name, college.id));

  const saved = localStorage.getItem("admissions-draft");
  if (saved) {
    try {
      await openDraft(await request("/api/drafts/" + encodeURIComponent(saved)), true);
      return;
    } catch (error) {
      if (error.status !== 404) throw error;
    }
  }
  await openDraft(await request("/api/drafts", { method: "POST" }));
});
