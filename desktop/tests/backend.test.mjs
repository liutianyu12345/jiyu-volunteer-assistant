import test from "node:test";
import assert from "node:assert/strict";
import { checkBackend, isExternalLinkAllowed, marker, protocol, projectId } from "../backend.mjs";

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
  assert.ok(isExternalLinkAllowed("https://www.jseea.cn/update.pdf#page=3", origin));
  assert.ok(isExternalLinkAllowed(origin + "/mock/" + "a".repeat(32), origin));
  assert.ok(!isExternalLinkAllowed(origin + "/api/drafts", origin));
  assert.ok(!isExternalLinkAllowed("http://www.jseea.cn/info", origin));
  assert.ok(!isExternalLinkAllowed("https://www.jseea.cn.example.test/info", origin));
  assert.ok(!isExternalLinkAllowed("file:///C:/secret", origin));
});
