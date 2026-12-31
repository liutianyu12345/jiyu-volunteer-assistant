import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { createServer } from "node:http";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { spawnSync } from "node:child_process";
import { setTimeout as delay } from "node:timers/promises";
import { fileURLToPath } from "node:url";
import { _electron as electron } from "playwright";
import executable from "electron";
import { checkBackend, openBackend, projectId, stopBackend } from "../backend.mjs";

const root = fileURLToPath(new URL("../..", import.meta.url));
const desktop = join(root, "desktop");
const temp = await mkdtemp(join(tmpdir(), "hebei-electron-e2e-"));
const project = projectId(resolve(root));
const running = new Set();
const python = join(root, ".venv", "Scripts", "python.exe");

// 合成回放快照（与后端单测同构）：8 条计划、三年投档、分段表。
const snapshotPath = join(temp, "hebei_e2e_bundle.json");
const made = spawnSync(python, ["-c",
  "from tests.test_hebei_core import make_bundle; import pathlib,sys; " +
  "pathlib.Path(sys.argv[1]).write_text(make_bundle(plan_count=8).model_dump_json(), encoding='utf-8')",
  snapshotPath], { cwd: root, encoding: "utf-8" });
assert.equal(made.status, 0, "合成快照生成失败: " + made.stderr);

async function until(read, expected, label, timeout = 35_000) {
  const deadline = Date.now() + timeout;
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
async function closeServer(server) { await new Promise(resolveClose => server.close(resolveClose)); }
async function freeOrigin() {
  const { server, origin } = await listen();
  await closeServer(server);
  return origin;
}

function testEnv(origin, dir) {
  const env = {
    ...process.env,
    APP_PORT: new URL(origin).port,
    ADMISSIONS_DB_PATH: join(temp, dir + ".sqlite"),
    ADMISSIONS_SNAPSHOT_PATH: snapshotPath,
    BROWSER_HEADLESS: "true",
    ADMISSIONS_ELECTRON_USER_DATA: join(temp, dir),
  };
  // 宿主环境可能设置 ELECTRON_RUN_AS_NODE=1，会把 Electron 变成纯 Node。
  delete env.ELECTRON_RUN_AS_NODE;
  return env;
}

async function openDesktop(origin, name) {
  const env = testEnv(origin, name);
  await mkdir(env.ADMISSIONS_ELECTRON_USER_DATA);
  const app = await electron.launch({ executablePath: executable, args: [desktop], cwd: root, env, timeout: 35000 });
  running.add(app);
  return { app, page: await app.firstWindow() };
}
async function closeDesktop(app) { await app.close(); running.delete(app); }

function click(page, name) { return page.getByRole("button", { name, exact: true }).click(); }
async function send(page, text) {
  const composer = page.getByRole("textbox", { name: "给河北志愿助手发消息" });
  await composer.fill(text);
  await composer.press("Enter");
}
async function lastReply(page, text) {
  await page.locator(".pd-message-row.assistant .message-text").last().filter({ hasText: text }).waitFor({ timeout: 30000 });
}

async function testBusiness() {
  const origin = await freeOrigin();
  const { app, page } = await openDesktop(origin, "owned");
  const errors = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("response", response => {
    if (response.url().includes("/api/hebei/chat")) console.log("chat response:", response.status());
  });
  await page.waitForURL(origin + "/desktop", { timeout: 60000 });
  await page.getByRole("textbox", { name: "给河北志愿助手发消息" }).waitFor({ timeout: 30000 });
  await app.evaluate(({ shell }) => { shell.openExternal = async url => { globalThis.testExternalLink = url; }; });
  if (process.env.ADMISSIONS_E2E_SCREENSHOT) await page.screenshot({ path: process.env.ADMISSIONS_E2E_SCREENSHOT });

  // 1. 建档补齐事实
  await click(page, "考生档案");
  await page.locator("label:has-text('首选科目') select").selectOption("物理");
  await page.locator(".electives label:has-text('化学') input").check();
  await page.locator(".electives label:has-text('生物') input").check();
  await page.locator(".fact-row label:has-text('总分') input").fill("570");
  await click(page, "对话");
  await click(page, "保留草稿");
  await page.locator(".profile-body").waitFor({state:"detached"});
  await page.reload();
  await page.getByRole("button", {name:"考生档案",exact:true}).waitFor({timeout:30000});
  await click(page,"考生档案");
  await click(page,"恢复草稿");
  assert.equal(await page.locator(".fact-row label:has-text('总分') input").inputValue(),"570");
  await page.locator(".fact-row label:has-text('总分') input").fill("600");
  await page.locator(".fact-row label:has-text('位次') input").fill("10000");
  await click(page, "保存档案");
  await page.getByText("档案已保存", { exact: false }).first().waitFor();

  // 2. 对话生成方案
  await click(page, "对话");
  await send(page, "生成本科批方案 6 条");
  await lastReply(page, "已生成");

  // 3. 长表编辑（版本递增）
  await click(page, "方案长表");
  await page.getByRole("button", { name: "上移第2条" }).click();
  await page.getByText("版本 2", { exact: false }).first().waitFor({ timeout: 15000 });

  // 4. 审核
  await click(page, "审核");
  await page.getByText("阻断", { exact: false }).first().waitFor();

  // 5. 浏览器工作台闭环（抽屉内选择方案→审核所选→创建任务）
  await page.getByRole("button", { name: /填报工作台/ }).click();
  const desk = page.getByRole("dialog");
  await desk.waitFor();
  await desk.getByLabel("选择方案").selectOption({ index: 1 });
  await click(page, "审核所选方案");
  await desk.getByRole("button", { name: "创建任务" }).waitFor({ timeout: 15000 });
  await click(page, "创建任务");
  await desk.getByRole("button", { name: "授权开始" }).waitFor({ timeout: 15000 });
  await click(page, "授权开始");
  const completion = await Promise.race([
    desk.locator(".confirmation").waitFor({timeout:90000}).then(()=>"ready"),
    desk.locator("[role=alert]").first().waitFor({timeout:90000}).then(()=>"error")]);
  assert.equal(completion,"ready",(await desk.innerText()).slice(-700));
  assert.ok(await desk.getByRole("button", { name: "确认并提交" }).isDisabled());
  await desk.locator(".confirmation input[type=checkbox]").check();
  await click(page, "确认并提交");
  await desk.getByRole("heading", { name: "模拟站已收件" }).waitFor({ timeout: 30000 });
  const receipt = await desk.getByLabel("回执号").innerText();
  assert.match(receipt, /^HBM2026-/);

  // 6. 模拟站外链路由到系统浏览器
  await desk.getByRole("link", { name: /在模拟站查看已提交志愿/ }).click();
  await until(() => app.evaluate(() => globalThis.testExternalLink),
    url => url?.startsWith(origin + "/hebei-mock/"), "mock link routed externally");

  // 7. 变更后旧审核失效（工作台绑定所选方案版本）
  await click(page, "关闭浏览器工作台");
  await click(page, "对话");
  await send(page, "把第 1 条移到第 3 位");
  await lastReply(page, "移到第 3 位");
  await click(page,"确认执行");
  await lastReply(page,"版本 3");
  await page.getByRole("button", { name: /填报工作台/ }).click();
  await desk.waitFor();
  await desk.getByLabel("选择方案").selectOption({ index: 1 });
  await click(page, "审核所选方案");
  await page.getByText("当前审核：版本 3", { exact: false }).waitFor({ timeout: 15000 });
  await click(page, "关闭浏览器工作台");

  // 8. 授权导出（在主进程替换保存对话框处理器）
  const exportPath = join(temp, "e2e-export.xlsx");
  await app.evaluate(({ ipcMain }, path) => {
    ipcMain.removeHandler("hebei:save-dialog");
    ipcMain.handle("hebei:save-dialog", async () => ({ canceled: false, path }));
  }, exportPath);
  await click(page, "对话");
  await send(page, "把这个方案保存成 Excel");
  try {
    await page.getByRole("button", { name: /选择保存位置/ }).waitFor({ timeout: 60000 });
  } catch (error) {
    await page.screenshot({ path: join(temp, "export-failure.png") });
    const dump = await page.evaluate(() => document.body.innerText.slice(-3000));
    await writeFile(join(temp, "export-failure.txt"), dump, "utf-8");
    console.error("EXPORT CARD MISSING. Page tail:\n" + dump);
    throw error;
  }
  await page.getByRole("button", { name: /选择保存位置/ }).click();
  await until(() => existsSync(exportPath), value => value, "export file written");
  await page.getByText("已导出", { exact: false }).first().waitFor();

  // 9. OCR 无效图片提示
  await click(page, "考生档案");
  await page.locator(".upload-line input[type=file]").setInputFiles({
    name: "invalid.png", mimeType: "image/png", buffer: Buffer.from("no image"),
  });
  await page.getByText("无法打开", { exact: false }).first().waitFor({ timeout: 30000 });

  assert.deepEqual(errors, []);
  await closeDesktop(app);
  await until(() => checkBackend(origin, project), value => value === "absent", "owned backend exit");
  console.log("Desktop verified: profile, chat generation, long-table edit, review, visible-browser mock loop, receipt, stale review, export authorization, OCR guard.");
}

async function testReuse() {
  const origin = await freeOrigin();
  const child = openBackend(resolve(root), origin, testEnv(origin, "existing"));
  try {
    await until(() => checkBackend(origin, project), value => value === "ready", "standalone backend startup");
    const { app, page } = await openDesktop(origin, "reused-window");
    await page.waitForURL(origin + "/desktop");
    await page.getByRole("textbox", { name: "给河北志愿助手发消息" }).waitFor({ timeout: 30000 });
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

async function testMemoryPickerProviders() {
  const origin = await freeOrigin();
  const { app, page } = await openDesktop(origin, "memory");
  await page.waitForURL(origin + "/desktop", { timeout: 60000 });
  await page.getByRole("textbox", { name: "给河北志愿助手发消息" }).waitFor({ timeout: 30000 });

  await click(page, "对话");
  // 模型选择器：分组弹层 + 本地规则兜底
  await page.getByRole("button", { name: /选择模型，当前/ }).click();
  const pop = page.getByRole("group", { name: "选择模型" });
  await pop.waitFor();
  await pop.getByRole("button", { name: /本地规则/ }).first().click();
  await page.getByRole("button", { name: /选择模型，当前：本地规则/ }).waitFor();

  // 记忆页：新建笔记 → 编辑 → 保护 → 审计 → 删除
  await page.getByRole("button", { name: "记忆", exact: true }).click();
  const mem = page.locator(".mem-page");
  await mem.getByRole("button", { name: "新建记忆" }).click();
  const dlg = page.getByRole("dialog");
  await dlg.getByLabel("维度").selectOption("note");
  await dlg.locator("textarea.mem-note-input").fill("喜欢数学与编程");
  await dlg.getByRole("button", { name: "保存", exact: true }).click();
  await mem.getByText("喜欢数学与编程").first().waitFor();
  await mem.getByRole("button", { name: "编辑" }).first().click();
  await dlg.locator("textarea.mem-note-input").fill("喜欢数学与编程，倾向计算机");
  await dlg.getByRole("button", { name: "保存", exact: true }).click();
  await mem.getByText("倾向计算机").first().waitFor();
  await mem.getByLabel(/保护记忆/).first().click();
  await page.waitForFunction(() => {
    const el = document.querySelector('.mem-page input[aria-label^="保护记忆"]');
    return el && el.checked;
  }, null, { timeout: 15000 });
  await mem.getByRole("button", { name: "审计" }).first().click();
  await page.getByRole("dialog").last().waitFor();
  await page.keyboard.press("Escape");
  page.once("dialog", dialog => dialog.accept());
  await mem.getByRole("button", { name: "删除" }).first().click();
  await mem.getByText("倾向计算机").waitFor({ state: "detached" });

  // 服务商管理：预设新建 → Key 掩码 → 删除清理
  await click(page,"系统设置");
  await click(page,"管理模型与连接");
  const settings = page.getByRole("dialog");
  await settings.getByRole("button", { name: "新建服务商" }).click();
  await settings.getByLabel("预设").selectOption("deepseek");
  await settings.locator("label:has-text('名称') input").fill("E2E DeepSeek");
  await settings.locator("label:has-text('API Key') input").fill("sk-e2e-test-key-123456");
  await settings.getByRole("button", { name: "保存", exact: true }).click();
  await settings.getByText("E2E DeepSeek").first().waitFor();
  await settings.getByText("已配置 Key", { exact: false }).first().waitFor();
  page.once("dialog", dialog => dialog.accept());
  await settings.getByLabel("服务商 E2E DeepSeek").getByRole("button", { name: "删除" }).click();
  await settings.getByText("E2E DeepSeek").waitFor({ state: "detached" });
  await page.keyboard.press("Escape");
  await closeDesktop(app);
  console.log("Memory page, model picker and provider management verified.");
}

try {
  await testBusiness();
  await testMemoryPickerProviders();
  await testReuse();
  await testConflict();
} finally {
  for (const app of running) await app.close().catch(() => {});
  if (dirname(temp) === tmpdir()) await rm(temp, { recursive: true, force: true, maxRetries: 3 });
}
