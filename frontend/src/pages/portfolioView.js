// 六期 issue 2007（60-v10 projects / portfolio）：项目列表“本周客户会”、项目总览关口甘特与 KPI 的纯函数。
// 日期一律 YYYY-MM-DD 字符串（与接口一致），按本地日历算，不带时区换算。

import { bjToday, bjWall } from "../localDate.js";

const pad = (n) => String(n).padStart(2, "0");
export const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parse = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
export const WEEKDAY = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
export const weekday = (s) => WEEKDAY[parse(s).getDay()];

// 本周：周一到周日
export function weekOf(today = bjWall()) {
  const d = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  const mon = new Date(d); mon.setDate(d.getDate() - ((d.getDay() + 6) % 7));
  const sun = new Date(mon); sun.setDate(mon.getDate() + 6);
  return [iso(mon), iso(sun)];
}

// 项目列表“本周客户会”：每个项目的下一场客户会（GET /api/projects/health 的 next_meeting）落在本周的，按日期排
export function weekMeetings(projects, health, today = bjWall()) {
  const [lo, hi] = weekOf(today);
  return projects.map((p) => ({ p, m: health[p.code]?.next_meeting }))
    .filter(({ m }) => m?.date && m.date >= lo && m.date <= hi)
    .sort((a, b) => a.m.date.localeCompare(b.m.date) || a.p.code.localeCompare(b.p.code));
}

// 项目总览分段：进行中 = 未验收（保留期未起算）；收尾 = 已验收或已终止、保留期在走；已删除的不进总览（看“资料删除”页签）
export const isClosing = (r) => r.retention_state && r.retention_state !== "active";
export const SEGS = [["all", "全部", () => true], ["active", "进行中", (r) => !isClosing(r)], ["closing", "收尾", isClosing]];

// 关口预测延后：有排期（plan.gates）时按“未完成且预测日晚于计划日”判；没有排期时按五灯“进度”灯（health5 按顺延天数判）
export function delayedGate(r) {
  const g = (r.plan?.gates || []).find((x) => !x.done && x.planned && x.predicted && x.predicted > x.planned);
  if (g) return { stage: g.stage, planned: g.planned, predicted: g.predicted };
  if (r.plan) return null;
  const prog = (r.radar || []).find((x) => x.axis === "进度");
  return prog && (prog.light === "y" || prog.light === "r") ? { stage: r.next_gate || "下一关口" } : null;
}

// 甘特横轴：全部有排期项目的最早开始到最晚结束（含预测日），再把今天包进去
export function ganttSpan(rows, today = bjToday()) {
  const ds = [today];
  for (const r of rows) {
    if (!r.plan?.start || !r.plan?.end) continue;
    ds.push(r.plan.start, r.plan.end);
    for (const g of r.plan.gates || []) ds.push(...[g.planned, g.predicted].filter(Boolean));
  }
  ds.sort();
  return [ds[0], ds[ds.length - 1]];
}

// 把日期映射到 [x0, x1]
export function scaleX(span, x0, x1) {
  const a = parse(span[0]).getTime();
  const w = Math.max(parse(span[1]).getTime() - a, 864e5);
  return (s) => x0 + ((parse(s).getTime() - a) / w) * (x1 - x0);
}

// 横轴月刻度：跨度内每月 1 日
export function monthTicks(span) {
  const out = [];
  const end = parse(span[1]);
  const d = parse(span[0]); d.setDate(1);
  if (iso(d) < span[0]) d.setMonth(d.getMonth() + 1);
  while (d <= end) { out.push(iso(d)); d.setMonth(d.getMonth() + 1); }
  return out;
}
