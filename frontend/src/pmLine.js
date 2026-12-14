// 六期 A122 项目管理横线：关口预测时间线的几何与配色（纯函数，便于 node --test）。一色一义：
import { bjDay } from "./localDate.js";
// 灰 = 计划、青 = 按期预测、琥珀 = 顺延、红 = 落后、绿 = 已完成。
const DAY = 86400000;
const ms = (iso) => Date.parse(`${iso}T00:00:00Z`);

export function tone(m) {
  if (m.status === "done") return "ok";
  if (m.status === "late") return "crim";
  return m.slip_days > 0 ? "amber" : "cyan";
}

// 时间线：x 按日期线性铺满 [pad, width - pad]；返回每个里程碑的计划点、预测点与今天的位置
export function timeline(plan, width = 640, pad = 24) {
  const dated = (plan?.milestones || []).filter((m) => m.planned);
  const days = [plan?.start, plan?.today, ...dated.flatMap((m) => [m.planned, m.predicted])].filter(Boolean).map(ms);
  if (!dated.length || !days.length) return { points: [], today: null, ticks: [] };
  const lo = Math.min(...days), hi = Math.max(...days, lo + DAY);
  const x = (iso) => Math.round(pad + ((ms(iso) - lo) / (hi - lo)) * (width - 2 * pad));
  const points = dated.map((m) => ({ stage: m.stage, planned: x(m.planned), predicted: x(m.predicted),
    tone: tone(m), slip: m.slip_days, label: m.predicted, reason: m.reason }));
  const ticks = [];
  for (let t = lo; t <= hi; t += 7 * DAY * Math.max(1, Math.ceil((hi - lo) / (7 * DAY) / 8))) {
    ticks.push({ x: Math.round(pad + ((t - lo) / (hi - lo)) * (width - 2 * pad)), label: bjDay(t).slice(5) });
  }
  return { points, today: plan.today ? x(plan.today) : null, ticks };
}

export const CHASE_KINDS = ["资料", "确认", "签字"];

// 催收按类分组，逾期在前
export function chaseGroups(items = []) {
  return CHASE_KINDS.map((k) => ({ kind: k, items: items.filter((x) => x.kind === k),
    overdue: items.filter((x) => x.kind === k && x.overdue).length }));
}

// issue 1333（54-v4 f-plan）：W1～Wn 甘特。各节点从上一节点结束排到本节点预测结束（按周取整，最少一周）；客户不可用时段单列一行斜纹
export function ganttTone(m) {
  return { done: "ok", current: "cyan", late: "crim" }[m.status] || "ln2";
}

export function gantt(plan) {
  const dated = (plan?.milestones || []).filter((m) => m.predicted);
  const start = plan?.start || dated[0]?.planned;
  if (!dated.length || !start) return { weeks: 0, rows: [], blackouts: [], today: null };
  const wk = (iso, extra = 0) => (ms(iso) - ms(start)) / (7 * DAY) + extra / 7;
  let at = 0;
  const rows = dated.map((m) => {
    const from = at, span = Math.max(1, Math.ceil(wk(m.predicted)) - from);
    at = from + span;
    return { stage: m.stage, what: m.what, from, span, tone: ganttTone(m), predicted: m.predicted, slip: m.slip_days };
  });
  const blackouts = (plan.blackouts || []).map((b) => {
    const from = Math.max(0, Math.floor(wk(b.from)));
    return { from, span: Math.max(1, Math.ceil(wk(b.to, 1)) - from), label: `${b.from.slice(5)}～${b.to.slice(5)}` };
  });
  const weeks = Math.max(at, ...blackouts.map((b) => b.from + b.span));
  const t = plan.today ? Math.floor(wk(plan.today)) : null;
  return { weeks, rows, blackouts, today: t != null && t >= 0 && t < weeks ? t : null };
}
