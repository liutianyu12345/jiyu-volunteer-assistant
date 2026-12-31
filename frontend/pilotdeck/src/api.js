// 河北高考志愿助手 API 客户端。createClient(fetcher) 风格保留，覆盖 /api/hebei/* 全部端点。
// 可单测的纯逻辑（差异计数、导出覆盖决策、两步确认判定、请求体与 URL 构造）单独导出。

export class RequestError extends Error {
  constructor(message, status, payload = null) {
    super(message);
    this.name = "RequestError";
    this.status = status;
    this.payload = payload;
    // 导出目标已存在：后端 409 携 needs_overwrite，前端二次确认后携 overwrite:true 重试。
    this.needs_overwrite = Boolean(payload && payload.needs_overwrite);
    this.needs_confirmation = Boolean(payload && payload.needs_confirmation);
  }
}

// ---------- 纯函数（便于 node --test 单测） ----------

// 差异预览计数：新增 / 删除 / 移动 / 档位变化条数。
export function diffCounts(diff) {
  const d = diff || {};
  return {
    added: (d.added || []).length,
    removed: (d.removed || []).length,
    moved: (d.moved || []).length,
    tier_changed: (d.tier_changed || []).length,
    before_count: d.before_count ?? 0,
    after_count: d.after_count ?? 0,
    order_changed: Boolean(d.order_changed),
  };
}

// 破坏性变更两步确认：后端返回 {needs_confirmation:true, preview, summary}（200，不落库）。
export function confirmationNeeded(result) {
  return Boolean(result && result.needs_confirmation === true);
}

// 导出 409 needs_overwrite 处理决策：是否应携 overwrite:true 重试。
export function needsOverwrite(error) {
  return Boolean(error && error.status === 409 && error.needs_overwrite === true);
}

// 对话请求体。plan_id 可选（null 表示未选定方案）；context 为批次/轮次上下文；
// modelId 为 "local" 或 "<providerId>/<modelId>"，未指定时不携带 model_id（后端默认本地规则）。
export function chatBody(profileId, planId, message, context, modelId) {
  const body = { profile_id: profileId, plan_id: planId ?? null, message };
  if (context?.batch) body.batch = context.batch;
  if (context?.round) body.round = context.round;
  if (modelId) body.model_id = modelId;
  return body;
}

// 任务授权请求体：绑定方案版本与审核记录。
export function authorizeBody(task) {
  return { plan_version: task.plan_version, review_id: task.review_id };
}

// ProviderInput 请求体：api_key 为 null 表示复用已存密钥（绝不回显明文）。
export function providerBody(input) {
  return {
    name: input.name,
    template: input.template ?? null,
    protocol: input.protocol || "openai",
    base_url: input.base_url,
    api_key: input.api_key ?? null,
    models: (input.models || []).map(item => ({
      id: item.id, name: item.name || item.id, context_window: item.context_window ?? null,
    })),
    enabled: Boolean(input.enabled),
  };
}

// /api/hebei/models catalog → [{value,label,provider,local}]；「本地规则」恒置顶。
export function catalogModels(data) {
  const list = Array.isArray(data) ? data : (data?.models || data?.catalog || []);
  const items = [];
  for (const entry of list) {
    if (!entry) continue;
    const value = String(entry.value ?? entry.id ?? "");
    if (!value) continue;
    const local = value === "local";
    items.push({
      value,
      label: entry.name || entry.label || (local ? "本地规则" : value.split("/").pop()),
      provider: local ? "本地规则" : (entry.provider_name || entry.provider || value.split("/")[0]),
      local,
    });
  }
  if (!items.some(item => item.local)) {
    items.unshift({ value: "local", label: "本地规则", provider: "本地规则", local: true });
  }
  return [...items.filter(item => item.local), ...items.filter(item => !item.local)];
}

// /api/hebei/memories → 记忆数组（value 已解析；兼容分组返回）。
export function memoryList(data) {
  const normalize = memory => {
    if (!memory || typeof memory !== "object") return memory;
    let value = memory.value;
    if (value === undefined && typeof memory.value_json === "string") {
      try { value = JSON.parse(memory.value_json); } catch { value = memory.value_json; }
    }
    return { ...memory, value };
  };
  if (Array.isArray(data)) return data.map(normalize);
  if (Array.isArray(data?.memories)) return data.memories.map(normalize);
  const groups = data?.groups;
  if (groups && typeof groups === "object") return Object.values(groups).flat().filter(Boolean).map(normalize);
  return [];
}

// /providers/{id}/test → 逐模型结果（保留部分成功与耗时）。
export function providerTestResults(data) {
  const list = Array.isArray(data) ? data : (data?.results || []);
  return list.filter(Boolean).map(item => ({
    model_id: item.model_id ?? item.id ?? "",
    ok: Boolean(item.ok),
    error: item.error || item.detail || "",
    elapsed_ms: item.elapsed_ms ?? item.latency_ms ?? item.duration_ms ?? null,
  }));
}

const enc = encodeURIComponent;

// SSE 事件流 URL（EventSource 使用；后端支持 Last-Event-ID 重连）。
export function taskEventsUrl(id) {
  return "/api/hebei/tasks/" + enc(id) + "/events";
}

// 浏览器入口导出回退下载链接。
export function exportDownloadUrl(requestId) {
  return "/api/hebei/exports/" + enc(requestId) + "/download";
}

// 内置模拟站页面（新窗口查看回执）。
export function mockPageUrl(taskId) {
  return "/hebei-mock/" + enc(taskId);
}

function query(params) {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined && value !== null && value !== "") search.set(key, String(value));
  }
  const text = search.toString();
  return text ? "?" + text : "";
}

export function createClient(fetcher = fetch) {
  async function request(path, options) {
    let response;
    try {
      response = await fetcher(path, options);
    } catch {
      throw new RequestError("无法连接本地服务，请确认后端已启动。", 0);
    }
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      const detail = typeof payload?.detail === "string"
        ? payload.detail : "请求未通过校验，请检查输入后重试。";
      throw new RequestError(detail, response.status, payload);
    }
    return payload;
  }

  function json(path, method, payload) {
    return request(path, {
      method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
  }

  const profilePath = id => "/api/hebei/profiles/" + enc(id);
  const planPath = id => "/api/hebei/plans/" + enc(id);
  const taskPath = id => "/api/hebei/tasks/" + enc(id);
  const providerPath = id => "/api/hebei/providers/" + enc(id);
  const memoryPath = id => "/api/hebei/memories/" + enc(id);

  return {
    // 元数据与快照
    meta: () => request("/api/hebei/meta"),
    refreshSnapshot: () => request("/api/hebei/snapshot/refresh", { method: "POST" }),
    rollbackSnapshot: () => request("/api/hebei/snapshot/rollback", { method: "POST" }),

    // 站点适配器与正式站人工指引
    adapters: () => request("/api/hebei/adapters"),
    officialGuidance: (planId, version) =>
      request("/api/hebei/official/guidance" + query({ plan_id: planId, version })),

    // 档案
    profiles: () => request("/api/hebei/profiles"),
    createProfile: label => json("/api/hebei/profiles", "POST", { label }),
    profile: id => request(profilePath(id)),
    draft: id => request(profilePath(id) + "/draft"),
    saveDraft: (id, data) => json(profilePath(id) + "/draft", "PUT", data),
    discardDraft: (id, revision) => request(profilePath(id) + "/draft" + query({ revision }), { method: "DELETE" }),
    updateProfile: (id, version, patch, draft_revision) => json(profilePath(id), "PUT", { version, patch, draft_revision }),
    deleteProfile: id => request(profilePath(id) + "?confirm=yes", { method: "DELETE" }),
    scorecard: (id, file) => request(profilePath(id) + "/scorecard", { method: "POST", body: file }),
    backupProfile: (id, path) => json(profilePath(id) + "/backup", "POST", { path }),

    // 候选查询
    candidates: params => json("/api/hebei/candidates", "POST", {
      profile_id: params.profile_id, batch: params.batch, round: params.round || "集中填报",
      page: params.page || 1, page_size: params.page_size || 20,
      keyword: params.keyword || "", eligibility: params.eligibility ?? null,
    }),

    // 方案
    previewPlan: params => json("/api/hebei/plans/preview","POST",params),
    createPlan: params => json("/api/hebei/plans", "POST", {
      profile_id: params.profile_id, batch: params.batch, round: params.round || "集中填报",
      name: params.name || "", target_count: params.target_count ?? 96, mix: params.mix ?? null,
      include_pending: params.include_pending, profile_version: params.profile_version, snapshot_id: params.snapshot_id,
    }),
    explain:(id,params)=>json(planPath(id)+"/explain","POST",params),
    status: id => request(planPath(id)+"/status"),
    resolveItems: (id,version)=>json(planPath(id)+"/items/resolve","POST",{version}),
    compareCandidates: (id,items)=>json(profilePath(id)+"/compare","POST",items),
    favorites: id => request(profilePath(id)+"/favorites"),
    favorite: (id,value)=>json(profilePath(id)+"/favorites","PUT",value),
    unfavorite:(id,scope,plan_id)=>request(profilePath(id)+"/favorites"+query({scope,plan_id}),{method:"DELETE"}),
    manualPlan: body=>json("/api/hebei/plans/manual","POST",body),
    plans: profileId => request("/api/hebei/plans" + query({ profile_id: profileId })),
    plan: id => request(planPath(id)),
    deletePlan: id => request(planPath(id), { method: "DELETE" }),
    changes: (id, body) => json(planPath(id) + "/changes", "POST", {
      expected_version: body.expected_version, actions: body.actions || [], confirm: Boolean(body.confirm), preview_only:body.preview_only, profile_version:body.profile_version,snapshot_id:body.snapshot_id,
    }),
    restore: (id, body) => json(planPath(id) + "/restore", "POST", {
      expected_version: body.expected_version, target_version: body.target_version, confirm: Boolean(body.confirm),
      profile_version: body.profile_version, snapshot_id: body.snapshot_id,
    }),
    compare: (a, b) => json("/api/hebei/plans/compare", "POST", { a, b }),
    copyPlan: (id, name, sortBy) => json(planPath(id) + "/copy", "POST", { name: name || "", sort_by: sortBy ?? null }),

    // 审核
    review: (id, version) => json(planPath(id) + "/review", "POST", { version: version ?? null }),
    getReview: reviewId => request("/api/hebei/reviews/" + enc(reviewId)),

    // 浏览器任务
    createTask: params => json("/api/hebei/tasks", "POST", {
      plan_id: params.plan_id, version: params.version ?? null,
      review_id: params.review_id, mode: params.mode || "内置模拟",
    }),
    tasks: profileId => request("/api/hebei/tasks" + query({ profile_id: profileId })),
    task: id => request(taskPath(id)),
    authorize: (id, task) => json(taskPath(id) + "/authorize", "POST", authorizeBody(task)),
    pause: id => request(taskPath(id) + "/pause", { method: "POST" }),
    resume: id => request(taskPath(id) + "/resume", { method: "POST" }),
    stop: id => request(taskPath(id) + "/stop", { method: "POST" }),
    confirmSubmit: id => request(taskPath(id) + "/confirm-submit", { method: "POST" }),
    events: id => taskEventsUrl(id),

    // 导出
    exportPreview: params => json("/api/hebei/exports/preview", "POST", {
      plan_id: params.plan_id, version: params.version ?? null,
      format: params.format || "both", anonymized: params.anonymized ?? true, hide_scores:params.hide_scores, draft:params.draft,
    }),
    exportWrite: (requestId, path, overwrite) => json("/api/hebei/exports", "POST", {
      request_id: requestId, path, overwrite: Boolean(overwrite),
    }),
    exportDownload: requestId => exportDownloadUrl(requestId),

    // 模型设置
    modelSettings: () => request("/api/hebei/settings/model"),
    saveModelSettings: settings => json("/api/hebei/settings/model", "PUT", settings),
    clearModelSettings: () => request("/api/hebei/settings/model", { method: "DELETE" }),
    testModelSettings: () => request("/api/hebei/settings/model/test", { method: "POST" }),

    // 多服务商模型连接（密钥入 OS 凭据库，公开视图仅 has_api_key 与掩码）
    providers: () => request("/api/hebei/providers"),
    createProvider: input => json("/api/hebei/providers", "POST", providerBody(input)),
    updateProvider: (id, input) => json(providerPath(id), "PUT", providerBody(input)),
    deleteProvider: id => request(providerPath(id), { method: "DELETE" }),
    discoverModels: id => request(providerPath(id) + "/discover", { method: "POST" }),
    testModels: (id, modelIds) => json(providerPath(id) + "/test", "POST", { model_ids: modelIds || [] }),
    models: () => request("/api/hebei/models"),

    // 记忆（类型化槽 + 自由笔记；待核对队列、确认/拒绝与审计）
    memories: profileId => request("/api/hebei/memories" + query({ profile_id: profileId })),
    createMemory: input => json("/api/hebei/memories", "POST", input),
    updateMemory: (id, patch) => json(memoryPath(id), "PUT", patch),
    deleteMemory: id => request(memoryPath(id), { method: "DELETE" }),
    confirmMemory: (id, action) => json(memoryPath(id) + "/confirm", "POST", { action }),
    memoryAudit: id => request(memoryPath(id) + "/audit"),
    memorySettings: () => request("/api/hebei/memories/settings"),
    saveMemorySettings: settings => json("/api/hebei/memories/settings", "PUT", settings),

    // 对话（modelId："local" 或 "<providerId>/<modelId>"；响应可携 memory_trace）
    chat: (profileId, planId, message, context, modelId) =>
      json("/api/hebei/chat", "POST", chatBody(profileId, planId, message, context, modelId)),

    // 页面链接
    mockPage: taskId => mockPageUrl(taskId),
  };
}

export const client = createClient();
