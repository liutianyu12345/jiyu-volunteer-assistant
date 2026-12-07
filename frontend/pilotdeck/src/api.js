export class RequestError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export function checkedApproval(draft, reviewId, confirmed) {
  const review = draft?.review;
  if (
    !confirmed || draft?.status !== "review" || !review ||
    reviewId !== review.review_id || review.revision !== draft.revision ||
    !review.checks?.length || review.checks.some(check => !check.matches)
  ) return null;
  return { revision: review.revision, review_id: review.review_id };
}

function draftPath(id, suffix = "") {
  return "/api/drafts/" + encodeURIComponent(id) + suffix;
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
      const detail = typeof payload?.detail === "string" ? payload.detail : "请求未通过校验，请检查输入后重试。";
      throw new RequestError(detail, response.status);
    }
    return payload;
  }

  function json(path, method, payload) {
    return request(path, {
      method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(payload),
    });
  }

  return {
    catalog: () => request("/api/catalog"),
    jiangsuCatalog: () => request("/api/jiangsu/catalog"),
    recommend: (profile, page = 1) => json("/api/jiangsu/recommendations", "POST", { ...profile, page }),
    create: () => request("/api/drafts", { method: "POST" }),
    draft: id => request(draftPath(id)),
    chat: (id, message, topic, profile) => json(draftPath(id, "/chat"), "POST", {
      message, topic, official_profile: topic === "jiangsu" ? profile : null,
    }),
    scorecard: (id, file) => request(draftPath(id, "/scorecard"), { method: "POST", body: file }),
    scores: (id, fields) => json(draftPath(id, "/scores"), "PUT", fields),
    choices: (draft, choices) => json(draftPath(draft.id, "/choices"), "PUT", { revision: draft.revision, choices }),
    preview: draft => json(draftPath(draft.id, "/preview"), "POST", { revision: draft.revision }),
    approve: (draft, approval) => json(draftPath(draft.id, "/approve"), "POST", approval),
    events: id => draftPath(id, "/events"),
    receiptPage: id => "/mock/" + encodeURIComponent(id),
  };
}

export const client = createClient();

export const emptyProfile = {
  first_subject: null, electives: [], rank: null, college: "", keyword: "",
};
