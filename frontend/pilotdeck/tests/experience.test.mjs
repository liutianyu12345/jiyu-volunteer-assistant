import assert from "node:assert/strict";
import test from "node:test";
import { reviewMessage, validScope, mixPercent } from "../src/experienceState.mjs";

test("切换批次保留合法轮次，非法轮次回到首轮", () => {
  const rules = {batches: {"本科批": {rounds: ["集中填报","征集1"]}}};
  const current = {batch: "本科批", round: "征集1"};
  assert.deepEqual(validScope(current,rules), current);
  assert.equal(validScope({...current, round:"征集3"},rules).round, "集中填报");
});

test("本次生成沿用档案偏好，百分比舍入不引入缺额", () => {
  const tiers = ["冲","稳","保","垫"];
  const mix = {冲:.1,稳:.35,保:.35,垫:.2};
  assert.deepEqual(mixPercent(mix,{},tiers), {冲:10,稳:35,保:35,垫:20});
  const fractional = {冲:.334,稳:.334,保:.332,垫:0};
  assert.equal(Object.values(mixPercent(null,fractional,tiers)).reduce((a,b)=>a+b), 100);
});

test("审核按方案及版本、档案、快照、规则逐项失效", () => {
  const current = {plan_id:"A", plan_version:2, profile_version:1, snapshot_id:"snap", rules_version:"rules"};
  const plan = {id:"A",current_version:2};
  const meta = {snapshot:{digest:"snap"},rules:{rules_version:"rules"}};
  const reason = patch => reviewMessage({...current,...patch}, plan, {version:1}, meta);
  assert.equal(reason({}), "");
  assert.match(reason({plan_id:"B"}), /方案/);
  assert.match(reason({plan_version:1}), /版本/);
  assert.match(reason({profile_version:0}), /档案/);
  assert.match(reason({snapshot_id:"other"}), /快照/);
  assert.match(reason({rules_version:"old"}), /规则/);
});
