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
