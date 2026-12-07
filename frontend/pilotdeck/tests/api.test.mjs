import assert from "node:assert/strict";
import test from "node:test";
import { checkedApproval, createClient } from "../src/api.js";

test("chat sends the official context and image upload sends unwrapped bytes", async () => {
  const calls = [];
  const client = createClient(async (url, options) => {
    calls.push({ url, options });
    return Response.json({});
  });
  const profile = { first_subject: "物理", electives: ["化学", "生物"] };
  await client.chat("draft", "位次 20000", "jiangsu", profile);
  assert.deepEqual(JSON.parse(calls[0].options.body), {
    message: "位次 20000", topic: "jiangsu", official_profile: profile,
  });
  await client.chat("draft", "模拟志愿", null, profile);
  assert.equal(JSON.parse(calls[1].options.body).official_profile, null);
  const image = new Blob(["png bytes"], { type: "image/png" });
  await client.scorecard("draft", image);
  assert.equal(calls[2].url, "/api/drafts/draft/scorecard");
  assert.equal(calls[2].options.body, image);
  assert.equal(calls[2].options.headers, undefined);
});

test("confirmation requires the current passing review and an explicit check", () => {
  const draft = {
    revision: 3, status: "review", review: { revision: 3, review_id: "r2", checks: [{ matches: true }] },
  };
  assert.equal(checkedApproval(draft, "r2", false), null);
  assert.equal(checkedApproval(draft, "r1", true), null);
  assert.equal(checkedApproval({ ...draft, revision: 4 }, "r2", true), null);
  assert.equal(checkedApproval({ ...draft, status: "submitted" }, "r2", true), null);
  assert.deepEqual(checkedApproval(draft, "r2", true), { revision: 3, review_id: "r2" });
});
