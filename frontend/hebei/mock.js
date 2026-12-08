"use strict";

// 河北内置模拟站：96 行「专业(类)+学校」长表，Playwright 执行器的操作目标。
// DOM 约定见 docs/hebei_api_contract.md「河北模拟站」一节。

const taskId = location.pathname.split("/").filter(Boolean).at(-1);
const form = document.querySelector("#application");
const rowsBox = document.querySelector("#rows");
const submit = document.querySelector("#submit-choices");
const result = document.querySelector("#form-result");
const search = document.querySelector("#row-search");
const jumps = document.querySelector("#row-jumps");

let collegeNames = new Map();   // code -> name
let majorNames = new Map();     // college_code -> Map(major_code -> name)
let rowCount = 96;
let received = false;

function showResult(status, text, number) {
  result.replaceChildren(document.createTextNode(text));
  if (number) {
    const receipt = document.createElement("strong");
    receipt.id = "receipt-number";
    receipt.textContent = number;
    result.append(receipt);
  }
  result.dataset.status = status;
}

function rowElements(index) {
  return {
    row: document.getElementById("row-" + index),
    college: document.getElementById("college-" + index),
    major: document.getElementById("major-" + index),
    name: document.querySelector("#row-" + index + " .row-name"),
    feedback: document.querySelector("#row-" + index + " .row-feedback"),
  };
}

// 行内校验：解析名称、校验代号存在性与专业归属；不阻塞其他行。
function validateRow(index) {
  const { row, college, major, name, feedback } = rowElements(index);
  const collegeCode = college.value.trim();
  const majorCode = major.value.trim();
  row.classList.remove("invalid");
  feedback.textContent = "";
  name.textContent = "";
  if (!collegeCode && !majorCode) return;
  const collegeName = collegeNames.get(collegeCode);
  if (!collegeName) {
    row.classList.add("invalid");
    feedback.textContent = "代号不存在";
    return;
  }
  const majors = majorNames.get(collegeCode) || new Map();
  if (!majorCode) {
    name.textContent = collegeName;
    return;
  }
  const majorName = majors.get(majorCode);
  if (!majorName) {
    row.classList.add("invalid");
    feedback.textContent = "专业代号不属于该院校";
    name.textContent = collegeName;
    return;
  }
  name.textContent = collegeName + " · " + majorName;
}

function buildRow(index) {
  const row = document.createElement("div");
  row.className = "row";
  row.id = "row-" + index;

  const number = document.createElement("span");
  number.className = "row-number";
  number.textContent = String(index + 1);

  const college = document.createElement("input");
  college.id = "college-" + index;
  college.type = "text";
  college.maxLength = 4;
  college.setAttribute("inputmode", "numeric");
  college.placeholder = "院校代号";
  college.autocomplete = "off";
  college.setAttribute("aria-label", "第 " + (index + 1) + " 志愿院校代号");

  const major = document.createElement("input");
  major.id = "major-" + index;
  major.type = "text";
  major.maxLength = 2;
  major.setAttribute("inputmode", "numeric");
  major.placeholder = "专业代号";
  major.autocomplete = "off";
  major.setAttribute("aria-label", "第 " + (index + 1) + " 志愿专业代号");

  const name = document.createElement("span");
  name.className = "row-name";
  const feedback = document.createElement("span");
  feedback.className = "row-feedback";

  for (const input of [college, major]) {
    input.addEventListener("change", () => validateRow(index));
    input.addEventListener("blur", () => validateRow(index));
  }
  row.append(number, college, major, name, feedback);
  rowsBox.append(row);
}

function locateRow(query) {
  const text = query.trim();
  if (!text) return;
  for (let index = 0; index < rowCount; index++) {
    const { row, college, major, name } = rowElements(index);
    const number = String(index + 1);
    if (number === text || college.value.trim() === text || major.value.trim() === text
        || name.textContent.includes(text)) {
      row.scrollIntoView({ block: "center", behavior: "smooth" });
      row.classList.add("located");
      setTimeout(() => row.classList.remove("located"), 1600);
      return;
    }
  }
  showResult("error", "未找到匹配「" + text + "」的志愿行。");
}

function buildJumps() {
  for (let start = 0; start < rowCount; start += 20) {
    const end = Math.min(start + 20, rowCount);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "jump";
    button.textContent = (start + 1) + "–" + end;
    button.addEventListener("click", () => {
      document.getElementById("row-" + start)
        .scrollIntoView({ block: "start", behavior: "smooth" });
    });
    jumps.append(button);
  }
}

function receiptCodes(entry) {
  // 回执行为 RowReadback（actual_college/actual_major），兼容代号字段写法。
  return {
    college: entry.actual_college || entry.college_code || entry.expected_college || "",
    major: entry.actual_major || entry.major_code || entry.expected_major || "",
  };
}

async function initialize() {
  const response = await fetch("/api/hebei-mock/" + taskId + "/config");
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw new Error(typeof data.detail === "string" ? data.detail : "无法加载模拟志愿表。");
  }
  const config = await response.json();
  rowCount = config.max_choices || 96;
  collegeNames = new Map(config.colleges.map(college => [college.code, college.name]));
  majorNames = new Map(Object.entries(config.majors).map(
    ([code, majors]) => [code, new Map(majors.map(major => [major.code, major.name]))]
  ));

  document.querySelector("#site-header").textContent =
    "河北 " + config.year + " · " + config.batch + " · " + config.round + " · " + config.first_subject;

  for (let index = 0; index < rowCount; index++) buildRow(index);
  buildJumps();

  const receipt = config.receipt;
  if (receipt) {
    received = true;
    for (const entry of receipt.rows || []) {
      const index = (entry.order || 1) - 1;
      if (index < 0 || index >= rowCount) continue;
      const codes = receiptCodes(entry);
      const { college, major } = rowElements(index);
      college.value = codes.college;
      major.value = codes.major;
      validateRow(index);
    }
    for (const input of rowsBox.querySelectorAll("input")) input.disabled = true;
    showResult("success", "已收到模拟志愿，回执号 ", receipt.number);
  } else {
    submit.disabled = false;
  }
  rowsBox.dataset.ready = "true";
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (submit.disabled || received) return;
  const rows = [];
  for (let index = 0; index < rowCount; index++) {
    const { row, college, major } = rowElements(index);
    const collegeCode = college.value.trim();
    const majorCode = major.value.trim();
    if (!collegeCode && !majorCode) continue;
    if (!collegeCode || !majorCode) {
      showResult("error", "第 " + (index + 1) + " 行请补全院校与专业代号。");
      return;
    }
    if (row.classList.contains("invalid")) {
      showResult("error", "第 " + (index + 1) + " 行代号校验未通过，请先修正。");
      return;
    }
    rows.push({ college_code: collegeCode, major_code: majorCode });
  }

  submit.disabled = true;
  delete result.dataset.status;
  try {
    const approval = document.querySelector("#approval").value;
    const response = await fetch("/api/hebei-mock/" + taskId + "/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ authorization: approval, approval, rows }),
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === "string" ? data.detail : "请检查志愿表。");
    }
    received = true;
    showResult("success", "已收到模拟志愿，回执号 ", data.number);
    for (const input of rowsBox.querySelectorAll("input")) input.disabled = true;
  } catch (error) {
    showResult("error", error.message);
    submit.disabled = false;
  }
});

search.addEventListener("keydown", event => {
  if (event.key === "Enter") {
    event.preventDefault();
    locateRow(search.value);
  }
});
search.addEventListener("change", () => locateRow(search.value));

initialize().catch(error => showResult("error", error.message));
