export function reviewMessage(review,plan,profile,meta) {
  if (!review) return "";
  if (!plan || review.plan_id!==plan.id || review.plan_version!==plan.current_version) return "方案或版本已变化。";
  if (!profile) return "请重新读取考生档案。";
  if (review.profile_version!==profile.version) return `档案已从第 ${review.profile_version} 版更新到第 ${profile.version} 版。`;
  if (meta?.snapshot?.digest!==review.snapshot_id) return "招生快照已更新。";
  if (meta?.rules?.rules_version!==review.rules_version) return "填报规则已更新。";
  return "";
}

export function validScope(selection, rules) {
  const batch = selection?.batch === "专科批" ? "专科批" : "本科批";
  const rounds = rules?.batches?.[batch]?.rounds;
  const requested = selection?.round || "集中填报";
  if (!rounds?.length) return {batch, round: requested};
  return {batch, round: rounds.includes(requested) ? requested : rounds[0]};
}

// 用最大余数补足舍入差额，避免有效的小数比例在表单中显示为 99% 或 101%。
export function mixPercent(saved, defaults, tiers) {
  const mix = saved || defaults || {冲: .2, 稳: .35, 保: .3, 垫: .15};
  const exact = tiers.map(t => 100 * (mix[t] || 0));
  const values = exact.map(Math.floor);
  const remaining = 100 - values.reduce((a,b) => a+b, 0);
  const indices = tiers.map((_,i) => i).sort((a,b) => (exact[b]-values[b]) - (exact[a]-values[a]));
  for (const index of indices.slice(0, Math.max(0, remaining))) values[index]++;
  return Object.fromEntries(tiers.map((tier,i) => [tier, values[i]]));
}
