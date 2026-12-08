import assert from "node:assert/strict";
import test from "node:test";
import {
  RequestError, createClient, diffCounts, confirmationNeeded, needsOverwrite,
  chatBody, authorizeBody, taskEventsUrl, exportDownloadUrl, mockPageUrl,
} from "../src/api.js";

// 记录请求并返回预设响应的 mock fetcher。
function recorder(responses) {
  const calls = [];
  const queue = [...responses];
  const fetcher = async (url, options) => {
    calls.push({ url, options });
    const next = queue.length ? queue.shift() : { body: {} };
    const status = next.status ?? 200;
    return Response.json(next.body ?? {}, { status });
  };
  return { calls, fetcher };
}

test("chat 请求体携带 profile_id / plan_id / message", async () => {
  const { calls, fetcher } = recorder([{ body: { reply: "ok" } }]);
  const client = createClient(fetcher);
  await client.chat("p1", "plan1", "生成本科批方案 96 条");
  assert.equal(calls[0].url, "/api/hebei/chat");
  assert.equal(calls[0].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    profile_id: "p1", plan_id: "plan1", message: "生成本科批方案 96 条",
  });
  // 未选定方案时 plan_id 为 null。
  await client.chat("p1", null, "你好");
  assert.equal(JSON.parse(calls[1].options.body).plan_id, null);
  assert.deepEqual(chatBody("p1", undefined, "hi"), { profile_id: "p1", plan_id: null, message: "hi" });
  // 批次/轮次上下文随请求体传递。
  assert.deepEqual(chatBody("p1", null, "生成方案", { batch: "专科批", round: "征集1" }), {
    profile_id: "p1", plan_id: null, message: "生成方案", batch: "专科批", round: "征集1",
  });
  await client.chat("p1", null, "生成方案", { batch: "专科批", round: "征集1" });
  assert.equal(JSON.parse(calls[2].options.body).batch, "专科批");
  assert.equal(JSON.parse(calls[2].options.body).round, "征集1");
});

test("档案版本冲突 409 作为 RequestError 传播并保留 status", async () => {
  const { fetcher } = recorder([{ status: 409, body: { detail: "档案版本冲突，请刷新后重试。" } }]);
  const client = createClient(fetcher);
  await assert.rejects(
    () => client.updateProfile("p1", 3, { label: "新昵称" }),
    error => {
      assert.ok(error instanceof RequestError);
      assert.equal(error.status, 409);
      assert.equal(error.message, "档案版本冲突，请刷新后重试。");
      return true;
    },
  );
});

test("方案变更两步确认：先预览后携 confirm:true 执行", async () => {
  const preview = { added: [], removed: [{ plan_id: "x" }], moved: [], tier_changed: [], before_count: 5, after_count: 4 };
  const { calls, fetcher } = recorder([
    { body: { needs_confirmation: true, preview, summary: "移除 1 条" } },
    { body: { plan: { id: "plan1", current_version: 2 }, diff: preview, summary: "移除 1 条" } },
  ]);
  const client = createClient(fetcher);
  const actions = [{ op: "remove", plan_id: "x" }];
  const first = await client.changes("plan1", { expected_version: 1, actions, confirm: false });
  assert.equal(confirmationNeeded(first), true);
  assert.deepEqual(first.preview, preview);
  assert.equal(JSON.parse(calls[0].options.body).confirm, false);
  // 确认后携 confirm:true 重试，落库生成新版本。
  const second = await client.changes("plan1", { expected_version: 1, actions, confirm: true });
  assert.equal(confirmationNeeded(second), false);
  assert.equal(second.plan.current_version, 2);
  assert.equal(JSON.parse(calls[1].options.body).confirm, true);
  assert.equal(calls[1].url, "/api/hebei/plans/plan1/changes");
});

test("恢复版本两步确认请求体", async () => {
  const { calls, fetcher } = recorder([
    { body: { needs_confirmation: true, preview: {}, summary: "恢复版本 1" } },
    { body: { plan: { id: "plan1", current_version: 3 }, diff: {}, summary: "恢复版本 1" } },
  ]);
  const client = createClient(fetcher);
  await client.restore("plan1", { expected_version: 2, target_version: 1, confirm: false });
  await client.restore("plan1", { expected_version: 2, target_version: 1, confirm: true });
  assert.deepEqual(JSON.parse(calls[0].options.body), { expected_version: 2, target_version: 1, confirm: false });
  assert.deepEqual(JSON.parse(calls[1].options.body), { expected_version: 2, target_version: 1, confirm: true });
  assert.equal(calls[0].url, "/api/hebei/plans/plan1/restore");
});

test("导出 409 needs_overwrite 决策纯函数", () => {
  assert.equal(needsOverwrite(new RequestError("目标文件已存在", 409, { needs_overwrite: true })), true);
  assert.equal(needsOverwrite(new RequestError("授权已使用", 409, { detail: "x" })), false);
  assert.equal(needsOverwrite(new RequestError("冲突", 409, null)), false);
  assert.equal(needsOverwrite(new RequestError("未找到", 404, { needs_overwrite: true })), false);
  assert.equal(needsOverwrite(null), false);
});

test("导出写入携 overwrite 重试请求体", async () => {
  const { calls, fetcher } = recorder([
    { status: 409, body: { detail: "目标文件已存在", needs_overwrite: true } },
    { body: { export: { id: "r1" }, paths: ["C:/out/a.xlsx"] } },
  ]);
  const client = createClient(fetcher);
  await assert.rejects(() => client.exportWrite("r1", "C:/out/a.xlsx", false), needsOverwrite);
  const result = await client.exportWrite("r1", "C:/out/a.xlsx", true);
  assert.deepEqual(result.paths, ["C:/out/a.xlsx"]);
  assert.equal(JSON.parse(calls[0].options.body).overwrite, false);
  assert.equal(JSON.parse(calls[1].options.body).overwrite, true);
  assert.equal(calls[0].url, "/api/hebei/exports");
});

test("SSE 事件 URL 与下载/模拟站链接构造（含编码）", () => {
  assert.equal(taskEventsUrl("t1"), "/api/hebei/tasks/t1/events");
  assert.equal(taskEventsUrl("a/b"), "/api/hebei/tasks/a%2Fb/events");
  assert.equal(exportDownloadUrl("r1"), "/api/hebei/exports/r1/download");
  assert.equal(mockPageUrl("t1"), "/hebei-mock/t1");
  const client = createClient(async () => Response.json({}));
  assert.equal(client.events("t1"), "/api/hebei/tasks/t1/events");
  assert.equal(client.exportDownload("r1"), "/api/hebei/exports/r1/download");
  assert.equal(client.mockPage("t1"), "/hebei-mock/t1");
});

test("任务授权请求体绑定 plan_version 与 review_id", async () => {
  const { calls, fetcher } = recorder([{ body: { task: { id: "t1", state: "定位并核实" } } }]);
  const client = createClient(fetcher);
  const task = { id: "t1", plan_version: 4, review_id: "rev9", state: "待授权" };
  await client.authorize("t1", task);
  assert.equal(calls[0].url, "/api/hebei/tasks/t1/authorize");
  assert.deepEqual(JSON.parse(calls[0].options.body), { plan_version: 4, review_id: "rev9" });
  assert.deepEqual(authorizeBody(task), { plan_version: 4, review_id: "rev9" });
});

test("差异计数纯函数统计四类条数", () => {
  const diff = {
    added: [{ plan_id: "a" }, { plan_id: "b" }],
    removed: [{ plan_id: "c" }],
    moved: [{ plan_id: "d", from: 1, to: 3 }],
    tier_changed: [{ plan_id: "e", from: "冲", to: "稳" }],
    before_count: 10, after_count: 11, order_changed: true,
  };
  assert.deepEqual(diffCounts(diff), {
    added: 2, removed: 1, moved: 1, tier_changed: 1,
    before_count: 10, after_count: 11, order_changed: true,
  });
  assert.deepEqual(diffCounts(null), {
    added: 0, removed: 0, moved: 0, tier_changed: 0, before_count: 0, after_count: 0, order_changed: false,
  });
});

test("成绩单上传发送原始 body 且删除档案需 confirm=yes", async () => {
  const { calls, fetcher } = recorder([{ body: { profile: {}, reply: "ok" } }, { body: { deleted: true } }]);
  const client = createClient(fetcher);
  const image = new Blob(["png bytes"], { type: "image/png" });
  await client.scorecard("p1", image);
  assert.equal(calls[0].url, "/api/hebei/profiles/p1/scorecard");
  assert.equal(calls[0].options.body, image);
  assert.equal(calls[0].options.headers, undefined);
  await client.deleteProfile("p1");
  assert.equal(calls[1].url, "/api/hebei/profiles/p1?confirm=yes");
  assert.equal(calls[1].options.method, "DELETE");
});

test("候选查询与生成方案请求体默认值", async () => {
  const { calls, fetcher } = recorder([{ body: { total: 0, items: [] } }, { body: { plan: {}, report: {} } }]);
  const client = createClient(fetcher);
  await client.candidates({ profile_id: "p1", batch: "本科批" });
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    profile_id: "p1", batch: "本科批", round: "集中填报", page: 1, page_size: 20, keyword: "", eligibility: null,
  });
  await client.createPlan({ profile_id: "p1", batch: "本科批", target_count: 96 });
  assert.deepEqual(JSON.parse(calls[1].options.body), {
    profile_id: "p1", batch: "本科批", round: "集中填报", name: "", target_count: 96, mix: null,
  });
});

test("连接失败抛出 status 0 的 RequestError", async () => {
  const client = createClient(async () => { throw new Error("network down"); });
  await assert.rejects(() => client.meta(), error => {
    assert.ok(error instanceof RequestError);
    assert.equal(error.status, 0);
    return true;
  });
});
