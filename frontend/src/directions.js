// 六期 A129 关键方向条（54-v4 n4-plan 目标方案页签，示意 47）：只算显示，数据来自 GET .../tradeoffs 的 directions。
// 一色一义：已定绿、待定与需更新琥珀（要你处理）。
export const PLAN_TABS = [["plan", "目标方案"], ["road", "路线图"], ["policy", "制度包"]];
export const planTab = (t) => (PLAN_TABS.some(([k]) => k === t) ? t : "plan");

export function dirLabel(d) {
  if (d.state === "decided") return `已定 ${d.choice}`;
  if (d.state === "custom") return "自定义";
  return "待客户定";
}

export function dirLight(d) {
  return d.state === "pending" || d.stale.length ? "y" : "ok";
}

export function dirBrief(d) {
  if (d.state === "decided") return d.option;
  if (d.state === "custom") return d.custom;
  return `候选 ${d.candidates.join(" / ")}`;
}

const STALE_NAME = { D5: "目标方案", D7: "路线图" };
export const staleText = (d) => d.stale.map((k) => STALE_NAME[k] || k).join("、");

// 不选推荐须写理由（规则同确认卡 A65）；自定义本身就是写出的方案
export const needReason = (q, key) => Boolean(key && q.recommendation && key !== q.recommendation);
