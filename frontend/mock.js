"use strict";

const draftId = location.pathname.split("/").at(-1);
const form = document.querySelector("#application");
const rows = document.querySelector("#choices");
const submit = document.querySelector("#submit-choices");
const result = document.querySelector("#form-result");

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

async function initialize() {
  const [catalogResponse, receiptResponse] = await Promise.all([
    fetch("/api/catalog"),
    fetch("/api/mock/" + draftId + "/receipt")
  ]);
  if (!catalogResponse.ok || !receiptResponse.ok) throw new Error("无法加载志愿表。");
  const catalog = await catalogResponse.json();
  const receipt = await receiptResponse.json();
  const collegeOptions = new Map(catalog.colleges.map(college => [college.id, college]));
  const majorNames = new Map(catalog.majors.map(major => [major.id, major.name]));

  for (let index = 0; index < catalog.max_choices; index++) {
    const row = document.createElement("div");
    row.className = "row";
    const number = document.createElement("span");
    number.textContent = String(index + 1);

    const college = document.createElement("select");
    college.id = "college-" + index;
    college.setAttribute("aria-label", "第 " + (index + 1) + " 志愿院校");
    college.add(new Option("选择院校", ""));
    for (const option of catalog.colleges) college.add(new Option(option.name, option.id));

    const major = document.createElement("select");
    major.id = "major-" + index;
    major.setAttribute("aria-label", "第 " + (index + 1) + " 志愿专业");

    function updateMajors() {
      major.replaceChildren(new Option("选择专业", ""));
      const school = collegeOptions.get(college.value);
      if (school) {
        for (const id of school.majors) major.add(new Option(majorNames.get(id), id));
      }
      major.disabled = !school;
    }

    college.addEventListener("change", updateMajors);
    row.append(number, college, major);
    rows.append(row);
    const received = receipt?.choices[index];
    if (received) college.value = received.college_id;
    updateMajors();
    if (received) major.value = received.major_id;
    if (receipt) college.disabled = major.disabled = true;
  }

  if (receipt) {
    showResult("success", "已收到模拟志愿，回执号 ", receipt.number);
  } else {
    submit.disabled = false;
  }
  rows.dataset.ready = "true";
}

form.addEventListener("submit", async event => {
  event.preventDefault();
  if (submit.disabled) return;
  const choices = [];
  for (const row of rows.children) {
    const [college, major] = row.querySelectorAll("select");
    if ((college.value && !major.value) || (!college.value && major.value)) {
      showResult("error", "请补全已选院校的专业。");
      return;
    }
    if (college.value) choices.push({ college_id: college.value, major_id: major.value });
  }

  submit.disabled = true;
  delete result.dataset.status;
  try {
    const response = await fetch("/api/mock/" + draftId + "/submit", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ approval: document.querySelector("#approval").value, choices }),
    });
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === "string" ? data.detail : "请检查志愿表。");
    showResult("success", "已收到模拟志愿，回执号 ", data.number);
    for (const field of rows.querySelectorAll("select")) field.disabled = true;
  } catch (error) {
    showResult("error", error.message);
    submit.disabled = false;
  }
});

initialize().catch(error => showResult("error", error.message));
