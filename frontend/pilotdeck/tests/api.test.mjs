import assert from "node:assert/strict";
import test from "node:test";
import {
  RequestError, createClient, diffCounts, confirmationNeeded, needsOverwrite,
  chatBody, authorizeBody, taskEventsUrl, exportDownloadUrl, mockPageUrl,
  providerBody, catalogModels, memoryList, providerTestResults,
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

// ---------- 多服务商模型连接 ----------

test("chat 请求体携带 model_id（local 或 provider/model）", async () => {
  const { calls, fetcher } = recorder([
    { body: { reply: "ok", memory_trace: { used_memory_ids: ["m1"], response_source: "model" } } },
    { body: { reply: "ok" } },
  ]);
  const client = createClient(fetcher);
  const result = await client.chat("p1", "plan1", "你好", { batch: "本科批", round: "集中填报" }, "deepseek/deepseek-chat");
  assert.equal(calls[0].url, "/api/hebei/chat");
  const body = JSON.parse(calls[0].options.body);
  assert.equal(body.model_id, "deepseek/deepseek-chat");
  assert.equal(body.batch, "本科批");
  assert.deepEqual(result.memory_trace, { used_memory_ids: ["m1"], response_source: "model" });
  await client.chat("p1", null, "你好", null, "local");
  assert.equal(JSON.parse(calls[1].options.body).model_id, "local");
  // 未指定模型时不携带 model_id（兼容旧请求体）。
  assert.deepEqual(chatBody("p1", null, "hi"), { profile_id: "p1", plan_id: null, message: "hi" });
  assert.equal(chatBody("p1", null, "hi", null, "local").model_id, "local");
});

test("providers CRUD 与 discover/test 请求形状", async () => {
  const { calls, fetcher } = recorder([
    { body: { providers: [], templates: [], setup_required: true } },
    { body: { provider: { id: "deepseek", name: "DeepSeek" } } },
    { body: { provider: { id: "deepseek", enabled: false } } },
    { body: { models: [{ id: "deepseek-chat", name: "DeepSeek Chat", context_window: 65536 }] } },
    { body: { results: [{ model_id: "deepseek-chat", ok: true, error: null, elapsed_ms: 120 }] } },
    { body: { deleted: true } },
  ]);
  const client = createClient(fetcher);
  await client.providers();
  assert.equal(calls[0].url, "/api/hebei/providers");
  const input = {
    name: "DeepSeek", template: "deepseek", protocol: "openai", base_url: "https://api.deepseek.com/v1",
    api_key: "sk-x", models: [{ id: "deepseek-chat", name: "DeepSeek Chat", context_window: 65536 }], enabled: true,
  };
  await client.createProvider(input);
  assert.equal(calls[1].url, "/api/hebei/providers");
  assert.equal(calls[1].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[1].options.body), providerBody(input));
  await client.updateProvider("deepseek", { ...input, api_key: null, enabled: false });
  assert.equal(calls[2].url, "/api/hebei/providers/deepseek");
  assert.equal(calls[2].options.method, "PUT");
  assert.equal(JSON.parse(calls[2].options.body).api_key, null); // null=复用已存密钥
  assert.equal(JSON.parse(calls[2].options.body).enabled, false);
  await client.discoverModels("deepseek");
  assert.equal(calls[3].url, "/api/hebei/providers/deepseek/discover");
  assert.equal(calls[3].options.method, "POST");
  await client.testModels("deepseek", ["deepseek-chat"]);
  assert.equal(calls[4].url, "/api/hebei/providers/deepseek/test");
  assert.deepEqual(JSON.parse(calls[4].options.body), { model_ids: ["deepseek-chat"] });
  await client.deleteProvider("deepseek");
  assert.equal(calls[5].url, "/api/hebei/providers/deepseek");
  assert.equal(calls[5].options.method, "DELETE");
});

test("models catalog 端点与归一化（local 恒置顶）", async () => {
  const { calls, fetcher } = recorder([{ body: { models: [
    { id: "deepseek/deepseek-chat", name: "DeepSeek Chat", provider_id: "deepseek", provider_name: "DeepSeek" },
    { id: "local", name: "本地规则", provider_id: null },
  ] } }]);
  const client = createClient(fetcher);
  const items = catalogModels(await client.models());
  assert.equal(calls[0].url, "/api/hebei/models");
  assert.equal(items[0].value, "local");
  assert.deepEqual(items[1], { value: "deepseek/deepseek-chat", label: "DeepSeek Chat", provider: "DeepSeek", local: false });
  // catalog 缺失/失败时兜底本地规则。
  assert.deepEqual(catalogModels(null), [{ value: "local", label: "本地规则", provider: "本地规则", local: true }]);
});

test("逐模型测活结果归一化保留部分成功与耗时", () => {
  const results = providerTestResults({ results: [
    { model_id: "a", ok: true, error: null, elapsed_ms: 120, duration_ms: 120 },
    { model_id: "b", ok: false, error: "401 Unauthorized", duration_ms: 80 },
  ] });
  assert.deepEqual(results, [
    { model_id: "a", ok: true, error: "", elapsed_ms: 120 },
    { model_id: "b", ok: false, error: "401 Unauthorized", elapsed_ms: 80 },
  ]);
  assert.deepEqual(providerTestResults(null), []);
});

// ---------- 记忆 ----------

test("memories CRUD、确认/拒绝、审计与设置请求形状", async () => {
  const { calls, fetcher } = recorder([
    { body: { memories: [], pending_count: 0 } },
    { body: { memory: { id: "m1" } } },
    { body: { memory: { id: "m1", protected: true } } },
    { body: { memory: { id: "m1", status: "active" } } },
    { body: { memory: { id: "m2", status: "deleted" } } },
    { body: { events: [{ id: "e1", event: "created", actor: "用户", reason: null, created_at: "2026-12-08T10:00:00Z" }] } },
    { body: { deleted: true } },
    { body: { memory_learning_enabled: true } },
    { body: { memory_learning_enabled: false } },
  ]);
  const client = createClient(fetcher);
  await client.memories("p1");
  assert.equal(calls[0].url, "/api/hebei/memories?profile_id=p1");
  const input = {
    profile_id: "p1", kind: "fact", memory_key: "fact.score", label: "总分",
    value: { value: 600, source: "考生确认", confirmed: true },
    protected: false, source: "考生确认", confirmed: true,
  };
  await client.createMemory(input);
  assert.equal(calls[1].url, "/api/hebei/memories");
  assert.equal(calls[1].options.method, "POST");
  assert.deepEqual(JSON.parse(calls[1].options.body), input);
  await client.updateMemory("m1", { label: "总分", value: { value: 610 }, protected: true });
  assert.equal(calls[2].url, "/api/hebei/memories/m1");
  assert.equal(calls[2].options.method, "PUT");
  assert.deepEqual(JSON.parse(calls[2].options.body), { label: "总分", value: { value: 610 }, protected: true });
  await client.confirmMemory("m1", "confirm");
  assert.equal(calls[3].url, "/api/hebei/memories/m1/confirm");
  assert.deepEqual(JSON.parse(calls[3].options.body), { action: "confirm" });
  await client.confirmMemory("m2", "reject");
  assert.equal(calls[4].url, "/api/hebei/memories/m2/confirm");
  assert.deepEqual(JSON.parse(calls[4].options.body), { action: "reject" });
  const audit = await client.memoryAudit("m1");
  assert.equal(calls[5].url, "/api/hebei/memories/m1/audit");
  assert.equal(audit.events[0].event, "created");
  await client.deleteMemory("m1");
  assert.equal(calls[6].url, "/api/hebei/memories/m1");
  assert.equal(calls[6].options.method, "DELETE");
  await client.memorySettings();
  assert.equal(calls[7].url, "/api/hebei/memories/settings");
  await client.saveMemorySettings({ memory_learning_enabled: false });
  assert.equal(calls[8].url, "/api/hebei/memories/settings");
  assert.equal(calls[8].options.method, "PUT");
  assert.deepEqual(JSON.parse(calls[8].options.body), { memory_learning_enabled: false });
});

test("记忆列表归一化：value_json 解析与分组兜底", () => {
  const flat = memoryList({ memories: [
    { id: "m1", value_json: "{\"value\":600}" },
    { id: "m2", value: ["计算机", "医学"] },
  ] });
  assert.deepEqual(flat[0].value, { value: 600 });
  assert.deepEqual(flat[1].value, ["计算机", "医学"]);
  const grouped = memoryList({ groups: { fact: [{ id: "m3", value: 1 }], pending: [{ id: "m4", value: 2 }] } });
  assert.deepEqual(grouped.map(item => item.id), ["m3", "m4"]);
  assert.deepEqual(memoryList(null), []);
});

test("记忆同槽冲突 409 携 needs_confirmation 预览（确认后取代）", async () => {
  const { calls, fetcher } = recorder([
    { status: 409, body: { detail: "该槽已有活跃记忆", needs_confirmation: true, summary: "取代 总分 600 → 610", existing_memory_id: "m0" } },
    { body: { memory: { id: "m9", status: "active" } } },
  ]);
  const client = createClient(fetcher);
  const input = { profile_id: "p1", kind: "fact", memory_key: "fact.score", label: "总分", value: 610 };
  await assert.rejects(() => client.createMemory(input), error => {
    assert.ok(error instanceof RequestError);
    assert.equal(error.status, 409);
    assert.equal(error.payload.needs_confirmation, true);
    assert.equal(error.payload.existing_memory_id, "m0");
    return true;
  });
  // 前端二次确认后携 confirm:true 重试，走取代链。
  await client.createMemory({ ...input, confirm: true });
  assert.equal(JSON.parse(calls[1].options.body).confirm, true);
});
