import test from "node:test";
import assert from "node:assert/strict";
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { checkBackend, isExternalLinkAllowed, marker, protocol, projectId, validateSaveOptions } from "../backend.mjs";

const origin = "http://127.0.0.1:8000";
const checkout = projectId("G:\\project", "win32");
const health = (data, status = 200) => async url => {
  assert.equal(url, origin + "/api/desktop/health");
  return new Response(JSON.stringify(data), { status });
};

test("launch reuses only a ready backend from this checkout", async () => {
  const identity = { app: marker, project: checkout, protocol };
  assert.equal(await checkBackend(origin, checkout, health({ ...identity, ui_ready: true })), "ready");
  assert.equal(await checkBackend(origin, checkout, health({ ...identity, ui_ready: false })), "unbuilt");
  assert.equal(await checkBackend(origin, checkout, health({ ...identity, project: "different-checkout", ui_ready: true })), "conflict");
  assert.equal(await checkBackend(origin, checkout, health({ detail: "not found" }, 404)), "conflict");
  assert.equal(await checkBackend(origin, checkout, () => {
    throw new TypeError("fetch failed", { cause: { code: "ECONNREFUSED" } });
  }), "absent");
  await assert.rejects(checkBackend(origin, checkout, () => {
    throw new Error("timeout");
  }), /无法确认/);
});

test("official and mock links are opened only for expected destinations", () => {
  // 河北相关白名单：考试院、阳光高考、圆梦志愿（ymzy.cn）、github。
  assert.ok(isExternalLinkAllowed("https://www.hebeea.edu.cn/update.pdf#page=3", origin));
  assert.ok(isExternalLinkAllowed("https://hebeea.edu.cn/info", origin));
  assert.ok(isExternalLinkAllowed("https://gaokao.chsi.com.cn/zsgs/zhangcheng/listVeriedZ--infoId-1.dhtml", origin));
  assert.ok(isExternalLinkAllowed("https://www.ymzy.cn/about_us", origin));
  assert.ok(isExternalLinkAllowed("https://ymzy.cn/", origin));
  assert.ok(isExternalLinkAllowed("https://github.com/openai/openai-python", origin));
  // 旧江苏域名与错误域名不再放行。
  assert.ok(!isExternalLinkAllowed("https://www.jseea.cn/info", origin));
  assert.ok(!isExternalLinkAllowed("https://www.ymzy.com/", origin));
  assert.ok(!isExternalLinkAllowed("http://www.hebeea.edu.cn/info", origin));
  assert.ok(!isExternalLinkAllowed("https://www.hebeea.edu.cn.example.test/info", origin));
  assert.ok(!isExternalLinkAllowed("https://hebeea.edu.cn:8443/info", origin));
  assert.ok(!isExternalLinkAllowed("https://user:pass@www.hebeea.edu.cn/info", origin));
  assert.ok(!isExternalLinkAllowed("file:///C:/secret", origin));
  // 同源仅放行模拟站任务路径（mock / hebei-mock，16–32 位 id）。
  assert.ok(isExternalLinkAllowed(origin + "/mock/" + "a".repeat(32), origin));
  assert.ok(isExternalLinkAllowed(origin + "/hebei-mock/" + "b".repeat(22), origin));
  assert.ok(isExternalLinkAllowed(origin + "/hebei-mock/" + "c".repeat(16), origin));
  assert.ok(isExternalLinkAllowed(origin + "/mock/" + "d".repeat(16), origin));
  assert.ok(!isExternalLinkAllowed(origin + "/hebei-mock/" + "e".repeat(15), origin));
  assert.ok(!isExternalLinkAllowed(origin + "/hebei-mock/" + "f".repeat(33), origin));
  assert.ok(!isExternalLinkAllowed(origin + "/mock/short", origin));
  assert.ok(!isExternalLinkAllowed(origin + "/api/drafts", origin));
  assert.ok(!isExternalLinkAllowed(origin + "/hebei-mock/" + "a".repeat(22) + "/../secret", origin));
});

test("save dialog options accept a plain file name only", () => {
  const options = { defaultName: "志愿表.xlsx", filters: [{ name: "Excel 工作簿", extensions: ["xlsx"] }] };
  const clean = validateSaveOptions(options);
  assert.equal(clean.defaultName, "志愿表.xlsx");
  assert.deepEqual(clean.filters, options.filters);
  assert.notEqual(clean.filters[0].extensions, options.filters[0].extensions);
  for (const name of ["../evil.xlsx", "a\\b.xlsx", "a/b.xlsx", "C:\\out\\x.xlsx", "", ".", "..", "x\u0000y", " x.xlsx"]) {
    assert.throws(() => validateSaveOptions({ ...options, defaultName: name }), /文件名|参数/);
  }
  assert.throws(() => validateSaveOptions(null), /参数/);
  assert.throws(() => validateSaveOptions({ defaultName: "a.xlsx" }), /过滤器/);
  assert.throws(() => validateSaveOptions({ defaultName: "a.xlsx", filters: [] }), /过滤器/);
  assert.throws(() => validateSaveOptions({ defaultName: "a.xlsx", filters: [{ name: "Excel", extensions: [] }] }), /过滤器/);
  assert.throws(() => validateSaveOptions({ defaultName: "a.xlsx", filters: [{ name: "Excel", extensions: ["../x"] }] }), /过滤器/);
});

test("preload exposes hebeiDesktop.saveFile through contextBridge", () => {
  const desktopDir = join(dirname(fileURLToPath(import.meta.url)), "..");
  const preloadPath = join(desktopDir, "preload.cjs");
  assert.ok(existsSync(preloadPath), "desktop/preload.cjs 必须存在");
  const preload = readFileSync(preloadPath, "utf8");
  assert.match(preload, /contextBridge/);
  assert.match(preload, /exposeInMainWorld\(\s*"hebeiDesktop"/);
  assert.match(preload, /saveFile/);
  assert.match(preload, /ipcRenderer\.invoke\(\s*"hebei:save-dialog"/);
  const main = readFileSync(join(desktopDir, "main.mjs"), "utf8");
  assert.match(main, /preload:\s*join\(root,\s*"desktop",\s*"preload\.cjs"\)/);
  assert.match(main, /contextIsolation:\s*true/);
  assert.match(main, /sandbox:\s*true/);
  assert.match(main, /ipcMain\.handle\(\s*"hebei:save-dialog"/);
  assert.match(main, /showOverwriteConfirmation/);
});
