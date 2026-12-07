import assert from "node:assert/strict";
import { mkdtemp, mkdir, rm } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";
import executable from "electron";
import { checkBackend, openBackend, projectId, stopBackend } from "../backend.mjs";

const root = fileURLToPath(new URL("../..", import.meta.url));
const desktop = join(root, "desktop");
const temp = await mkdtemp(join(tmpdir(), "admissions-electron-e2e-"));
const project = projectId(resolve(root));
const running = new Set();

async function until(read, expected, label) {
  const deadline = Date.now() + 35_000;
  let last;
  while (Date.now() < deadline) {
    last = await read();
    if (expected(last)) return last;
    await delay(180);
  }
  assert.fail(label + " had unexpected state: " + last);
}

async function listen(handler) {
  const server = createServer(handler);
  await new Promise(resolveListen => server.listen(0, "127.0.0.1", resolveListen));
  return { server, origin: "http://127.0.0.1:" + server.address().port };
}

async function closeServer(server) {
  await new Promise(resolveClose => server.close(resolveClose));
}

async function freeOrigin() {
  const { server, origin } = await listen();
  await closeServer(server);
  return origin;
}

function testEnv(origin, dir) {
  return {
    ...process.env,
    APP_PORT: new URL(origin).port,
    ADMISSIONS_DB_PATH: join(temp, dir + ".sqlite"),
    BROWSER_HEADLESS: "true",
    ADMISSIONS_ELECTRON_USER_DATA: join(temp, dir),
  };
}

async function openDesktop(origin, name) {
  const env = testEnv(origin, name);
  await mkdir(env.ADMISSIONS_ELECTRON_USER_DATA);
  const app = await electron.launch({ executablePath: executable, args: [desktop], cwd: root, env, timeout: 35000 });
  running.add(app);
  return { app, page: await app.firstWindow() };
}

async function closeDesktop(app) {
  await app.close();
  running.delete(app);
}

function click(page, name) {
  return page.getByRole("button", { name, exact: true }).click();
}

async function send(page, text) {
  const composer = page.getByRole("textbox", { name: "给志愿助手发消息" });
  await composer.fill(text);
  await composer.press("Enter");
}

async function lastReply(page, text) {
  await page.locator(".pd-message-row.assistant .message-text").last().filter({ hasText: text }).waitFor();
}

async function testBusiness() {
  const origin = await freeOrigin();
  const { app, page } = await openDesktop(origin, "owned");
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.waitForURL(origin + "/desktop");
  await page.getByRole("heading", { name: "高考志愿助手" }).waitFor();
  await app.evaluate(({ shell }) => { shell.openExternal = async url => { globalThis.testExternalLink = url; }; });
  if (process.env.ADMISSIONS_E2E_SCREENSHOT) await page.screenshot({ path: process.env.ADMISSIONS_E2E_SCREENSHOT });

  await click(page, "江苏官方数据");
  await lastReply(page, "物理还是历史");
  await click(page, "历史");
  await lastReply(page, "两门再选科目");
  await click(page, "思想政治");
  await lastReply(page, "另一门");
  await click(page, "地理");
  await lastReply(page, "选科已填入");
  await send(page, "位次 1630，想看汉语言文学");
  await lastReply(page, "1,630");
  await page.reload();
  await page.getByText("首选 历史 / 再选 思想政治、地理 / 位次 1,630", { exact: false }).waitFor();
  await click(page, "筛选专业");
  const band = page.locator(".recommendation").filter({ hasText: "07 专业组" });
  await band.getByText("同分位次 1,584–1,679", { exact: false }).waitFor();
  await band.getByText("查看官方来源").click();
  await band.getByRole("link", { name: /逐分段统计表/ }).click();
  await until(() => app.evaluate(() => globalThis.testExternalLink), url => url?.startsWith("https://www.jseea.cn/"),
    "official link routed to the external browser");

  await click(page, "新对话");
  await page.locator(".welcome").waitFor();
  await send(page, "查江苏本科批，首选物理，再选化学和生物，位次 90000，想看计算机专业");
  await lastReply(page, "90,000");
  await page.getByText("手动调整筛选条件").click();
  await page.locator(".official-form select").last().selectOption("wuxi");
  await click(page, "筛选专业");
  await page.getByText("最低分位次 91,584", { exact: false }).waitFor();

  await click(page, "新对话");
  await page.getByRole("button", { name: /试填一份模拟志愿/ }).click();
  await page.getByRole("textbox", { name: "给志愿助手发消息" }).press("Enter");
  await lastReply(page, "加入第 2 志愿");
  await page.getByLabel("成绩单图片").setInputFiles({
    name: "invalid.png", mimeType: "image/png", buffer: Buffer.from("no image"),
  });
  await page.getByRole("alert").filter({ hasText: "无法打开" }).waitFor();
  await page.getByRole("button", { name: /填报工作台/ }).click();
  const desk = page.getByRole("dialog");
  await desk.waitFor();
  await click(page, "试用示例照片");
  await desk.getByText("照片识别 · 待核对").first().waitFor({ timeout: 45000 });
  assert.equal(await desk.getByRole("spinbutton", { name: /总分/ }).inputValue(), "628");
  assert.equal(await desk.getByRole("spinbutton", { name: /位次/ }).inputValue(), "12345");
  await click(page, "保存并确认");
  await desk.getByText("照片识别 · 已确认").first().waitFor();
  await click(page, "预填并核对网页");
  await desk.getByText("核对一致").waitFor({ timeout: 30000 });
  const draftId = await page.evaluate(() => localStorage.getItem("admissions-pilotdeck-draft"));
  const path = origin + "/api/drafts/" + draftId;
  const old = (await (await fetch(path)).json()).review;

  assert.ok(await desk.getByRole("button", { name: "确认并提交" }).isDisabled());
  await click(page, "上移第 2 志愿");
  await desk.getByRole("heading", { name: "网页核对", exact: true }).waitFor({ state: "hidden" });
  function approve(review) {
    return fetch(path + "/approve", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ revision: review.revision, review_id: review.review_id }),
    });
  }
  assert.equal((await approve(old)).status, 409);

  await click(page, "预填并核对网页");
  await desk.getByText("核对一致").waitFor();
  const current = (await (await fetch(path)).json()).review;
  await desk.getByText("查看模拟站预填截图").click();
  await desk.getByRole("img", { name: /模拟志愿网页/ }).waitFor();
  await desk.getByRole("checkbox", { name: /我已核对当前志愿/ }).check();
  await click(page, "确认并提交");
  await desk.getByRole("heading", { name: "模拟站已收件" }).waitFor({ timeout: 30000 });
  const receipt = await desk.getByLabel("回执号").innerText();
  assert.match(receipt, /^SIM-/);
  const repeated = await (await approve(current)).json();
  assert.equal(repeated.receipt.number, receipt);
  assert.deepEqual(repeated.receipt.choices.map(choice => choice.college_id), ["C03", "C01"]);
  await click(page, "关闭填报工作台");
  await lastReply(page, receipt);
  assert.deepEqual(errors, []);
  await closeDesktop(app);
  await until(() => checkBackend(origin, project), value => value === "absent", "owned backend exit");
  console.log("Desktop verified: both rank references, external link, OCR, preview, stale approval, receipt and owned backend exit.");
}

async function testReuse() {
  const origin = await freeOrigin();
  const child = openBackend(resolve(root), origin, testEnv(origin, "existing"));
  try {
    await until(() => checkBackend(origin, project), value => value === "ready", "standalone backend startup");
    const { app, page } = await openDesktop(origin, "reused-window");
    await page.waitForURL(origin + "/desktop");
  await page.getByRole("heading", { name: "高考志愿助手" }).waitFor();
    await closeDesktop(app);
    assert.equal(await checkBackend(origin, project), "ready");
    console.log("Desktop reused the existing backend and left it running on exit.");
  } finally { await stopBackend(child); }
}

async function testConflict() {
  const { server, origin } = await listen((_request, response) => { response.writeHead(404); response.end(); });
  try {
    const { app, page } = await openDesktop(origin, "occupied");
    await page.getByText("当前端口已被其他服务占用", { exact: false }).waitFor();
    await closeDesktop(app);
    assert.equal((await fetch(origin)).status, 404);
    console.log("Desktop reported the port conflict without stopping the unrelated service.");
  } finally { await closeServer(server); }
}

try {
  await testBusiness();
  await testReuse();
  await testConflict();
} finally {
  for (const app of running) await app.close().catch(() => {});
  if (dirname(temp) === tmpdir()) await rm(temp, { recursive: true, force: true, maxRetries: 3 });
}
