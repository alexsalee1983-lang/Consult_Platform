// issue 1531（A231，v10 p59-team / p59-wrapup / p59-schedule）：团队成员时间线、日程冲突（含客户排期上限）、复盘图的纯逻辑。

import { bjDay } from "./localDate.js";

const DAY = 86400000;
const t = (d) => Date.parse(String(d).slice(0, 10) + "T00:00:00Z");
import { mmdd } from "./fmt.js";
export { mmdd };   // issue 1755：月日统一出自 fmt.js

// 成员时间线一行：起点 since，离开的人终点为最后一条离开事件；转交、换角色标点。filter: all | active | left
export function teamRows(people, filter = "all") {
  return (people || [])
    .filter((p) => filter === "all" || (filter === "active" ? p.active : !p.active))
    .map((p) => {
      const leave = [...(p.events || [])].reverse().find((e) => e.kind === "leave");
      return {
        username: p.username, name: p.display_name || p.username, role: p.project_role, active: p.active,
        start: bjDay(p.since), end: p.active ? null : bjDay(leave?.at || p.since),
        marks: (p.events || []).filter((e) => e.kind === "handover" || e.kind === "role")
          .map((e) => ({ at: bjDay(e.at), kind: e.kind,
            label: e.kind === "handover" ? `转交${e.to_user ? ` ${e.to_user}` : ""}` : `改为${e.to_role}` })),
      };
    });
}

export function workText(c) {
  if (!c) return "—";
  const xs = [];
  if (c.interviews) xs.push(`主问 ${c.interviews} 场`);
  if (c.sections) xs.push(`起草 ${c.sections} 章`);
  if (c.signed) xs.push(`签署 ${c.signed} 份`);
  if (c.returned) xs.push(`退回 ${c.returned} 次`);
  return xs.length ? xs.join(" · ") : "暂无作业";
}

const monday = (d) => {
  const x = t(d);
  const wd = (new Date(x).getUTCDay() + 6) % 7;
  const m = new Date(x - wd * DAY);   // 纯日期按 UTC 零点算，不涉及时区
  return `${m.getUTCFullYear()}-${String(m.getUTCMonth() + 1).padStart(2, "0")}-${String(m.getUTCDate()).padStart(2, "0")}`;
};
const hours = (s) => {
  const m = (x) => { const [h, mi] = String(x || "").split(":").map(Number); return h * 60 + (mi || 0); };
  const d = (m(s.end) - m(s.start)) / 60;
  return Number.isFinite(d) && d > 0 ? d : 1;
};

// 日程冲突：每日现场场次上限（交付规则）+ 客户排期上限（每部门每周小时，启动会约定）。
// 访谈按当前（含未保存）日程现算，客户侧其他事（资料补交、预读等）取 GET /client-schedule 里非访谈的条目。
export function scheduleConflicts(sessions, sched) {
  const out = [];
  if (!sched) return out;
  const perDay = new Map();
  (sessions || []).forEach((s) => s.date && perDay.set(s.date, (perDay.get(s.date) || 0) + 1));
  if (sched.daily_max) {
    [...perDay.entries()].sort().forEach(([d, n]) => {
      if (n > sched.daily_max) out.push({ kind: "day", key: `d${d}`, text: `${mmdd(d)} 排了 ${n} 场，超过每日现场场次上限 ${sched.daily_max} 场` });
    });
  }
  const limit = sched.limit;
  if (limit) {
    const load = new Map();
    const add = (dept, wk, h) => { const k = `${dept}|${wk}`; load.set(k, (load.get(k) || 0) + h); };
    (sessions || []).forEach((s) => s.date && add(s.role || "未填部门", monday(s.date), hours(s)));
    const weeks = sched.depts?.weeks || [];
    (sched.depts?.rows || []).forEach((r) => r.cells.forEach((c, i) => (c.items || [])
      .filter((x) => x.kind !== "interview").forEach((x) => add(r.dept, weeks[i], Number(x.hours) || 0))));
    [...load.entries()].sort().forEach(([k, h]) => {
      const [dept, wk] = k.split("|");
      if (h > limit) out.push({ kind: "week", key: `w${k}`, text: `${dept} ${mmdd(wk)} 那周 ${h} 小时，超过客户排期上限每周 ${limit} 小时` });
    });
  }
  return out;
}

// 时间轴坐标：把日期映射到 [x0, x1]
export function axis(dates, x0, x1) {
  const ts = dates.filter(Boolean).map(t);
  const lo = Math.min(...ts);
  const hi = Math.max(lo + DAY, ...ts);
  return (d) => x0 + ((t(d) - lo) / (hi - lo)) * (x1 - x0);
}

// 回访雷达：4 个评分项（1～5 分）落到正多边形顶点
export function radarPoints(scores, keys, cx, cy, r) {
  return keys.map((k, i) => {
    const a = -Math.PI / 2 + (i * 2 * Math.PI) / keys.length;
    const v = Math.max(0, Math.min(5, Number(scores?.[k]) || 0)) / 5;
    return [Math.round((cx + Math.cos(a) * r * v) * 10) / 10, Math.round((cy + Math.sin(a) * r * v) * 10) / 10];
  });
}
