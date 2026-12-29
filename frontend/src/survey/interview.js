// 六期 A106：访谈日程（自动排 → 拖动 → 保存 → 发客户确认 → 登记确认）的纯逻辑。排程规则在后端 app/project/interview_plan.py。

const key = (s) => `${s.date} ${s.start} ${s.end} ${s.name} ${s.role}`;
export const sorted = (list) => [...list].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
export const same = (a, b) => JSON.stringify(sorted(a || []).map(key)) === JSON.stringify(sorted(b || []).map(key));

// [[日期, [{s, i}]]]：i 是原数组下标，拖动和改时间按它定位
export function byDay(list) {
  const m = new Map();
  list.forEach((s, i) => { if (!m.has(s.date)) m.set(s.date, []); m.get(s.date).push({ s, i }); });
  return [...m.entries()].sort(([a], [b]) => (a < b ? -1 : 1))
    .map(([d, xs]) => [d, xs.sort((x, y) => (x.s.start < y.s.start ? -1 : 1))]);
}

export const patchAt = (list, i, patch) => list.map((s, j) => (j === i ? { ...s, ...patch } : s));
export const moveTo = (list, i, date) => (list[i]?.date === date ? list : patchAt(list, i, { date }));

// 自动排入参：受访名单与不可用时段取自启动会回流（A103），现场窗口可在页上改
export function scheduleBody(inputs, window) {
  if (!window?.start || !window?.end) return { error: "先填现场窗口（启动会回流里没有时由顾问补）" };
  if (!inputs?.people?.length) return { error: "启动会回流里没有受访名单：先在启动会登记受访名单并确认" };
  return { people: inputs.people, window: { start: window.start, end: window.end }, blackout: inputs.blackout || [] };
}

// issue 2422（60-v10 p59-survey-prep 日程页签“周历”）：按周分页，一周一屏。纯日期按 UTC 零点算，不涉及时区。
const DAY_MS = 86400000;
const ms = (d) => Date.parse(`${d}T00:00:00Z`);
const p2 = (n) => String(n).padStart(2, "0");
const iso = (t) => { const x = new Date(t); return `${x.getUTCFullYear()}-${p2(x.getUTCMonth() + 1)}-${p2(x.getUTCDate())}`; };
export const mondayOf = (d) => iso(ms(d) - ((new Date(ms(d)).getUTCDay() + 6) % 7) * DAY_MS);
const addDays = (d, n) => iso(ms(d) + n * DAY_MS);
const ok = (d) => typeof d === "string" && !Number.isNaN(ms(d));

// 现场窗口与各场次覆盖到的周（各周周一，升序）
export function calWeeks(list, window) {
  const set = new Set((list || []).filter((s) => ok(s.date)).map((s) => mondayOf(s.date)));
  if (ok(window?.start) && ok(window?.end) && window.start <= window.end) {
    for (let m = mondayOf(window.start); m <= window.end; m = addDays(m, 7)) set.add(m);
  }
  return [...set].sort();
}

// 一周的列：周一到周五；这周有周末场次才加周六、周日
export function weekDays(monday, list) {
  const all = Array.from({ length: 7 }, (_, i) => addDays(monday, i));
  const weekend = (list || []).some((s) => s.date === all[5] || s.date === all[6]);
  return weekend ? all : all.slice(0, 5);
}

// “周历 · 3 月 1 日 – 5 日（第 1 周 / 共 2 周）”；跨月写两个月份（周一到周五）
export function weekTitle(monday, i, total) {
  const [a, b] = [new Date(ms(monday)), new Date(ms(addDays(monday, 4)))];
  const md = (x) => `${x.getUTCMonth() + 1} 月 ${x.getUTCDate()} 日`;
  const tail = a.getUTCMonth() === b.getUTCMonth() ? `${b.getUTCDate()} 日` : md(b);
  return `周历 · ${md(a)} – ${tail}（第 ${i + 1} 周 / 共 ${total} 周）`;
}

// 客户不可用（启动会回流的 blackout：[{start, end}]，end 为空即单日）
export const inBlackout = (d, blackout) => (blackout || []).some((b) => b?.start && d >= b.start && d <= (b.end || b.start));
