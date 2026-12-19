// 六期 总成附录 F.6（issue 1732）：通知勿扰与同类合并显示。
// 勿扰（v3.5 默认）：北京时间 20:00～次日 08:00 与周末不弹提示条，只累计计数；本人是进行中场次的主问或记录人时自动勿扰。
// 勿扰只影响弹出，不影响卡和计数。个人时段本单先存浏览器本地（不加后端），需服务端存另开单。
export const DEFAULT_QUIET = Object.freeze({ from: "20:00", to: "08:00", weekend: true });
const KEY = "notify.quiet";
const DUTY = "notify.duty";
const DUTY_TTL = 12 * 3600e3;   // 场次忘了收尾也不会一直勿扰
const HHMM = /^([01]\d|2[0-3]):[0-5]\d$/;
const BJ = 8 * 3600e3;          // 北京时间固定 UTC+8，无夏令时

const mins = (s) => Number(s.slice(0, 2)) * 60 + Number(s.slice(3));
const store = () => globalThis.localStorage;
const read = (k) => { try { return JSON.parse(store()?.getItem(k) || "null"); } catch { return null; } };   // 坏值当没有

export function loadQuiet() {
  const q = read(KEY);
  if (!q || !HHMM.test(q.from) || !HHMM.test(q.to)) return { ...DEFAULT_QUIET };
  return { from: q.from, to: q.to, weekend: q.weekend !== false };
}

export function saveQuiet(q) { store()?.setItem(KEY, JSON.stringify(q)); }

export function inQuiet(date, q) {
  const t = new Date(date.getTime() + BJ);
  const day = t.getUTCDay();
  if (q.weekend && (day === 0 || day === 6)) return true;
  const m = t.getUTCHours() * 60 + t.getUTCMinutes(), a = mins(q.from), b = mins(q.to);
  if (a === b) return false;
  return a < b ? m >= a && m < b : m >= a || m < b;
}

// 场次页在本人任主问或记录人且场次进行中时登记，结束或离岗时撤销；按场次键记到期时间
export function setOnDuty(sid, on, now = new Date()) {
  const d = read(DUTY) || {};
  if (on) d[sid] = now.getTime() + DUTY_TTL; else delete d[sid];
  store()?.setItem(DUTY, JSON.stringify(d));
}

export function onDuty(now = new Date()) {
  return Object.values(read(DUTY) || {}).some((t) => t > now.getTime());
}

export function isQuiet(now = new Date()) { return onDuty(now) || inQuiet(now, loadQuiet()); }

// F.6 合并列：同项目、同类、同去处的卡合并为一条“新增 N 张”。去处按场次 / 关口 / 节点 / 文件区分，所以每场、每关口仍各一张。
export function mergeNotes(items) {
  const groups = new Map();
  for (const x of items) {
    const k = `${x.project_code}\u0000${x.kind}\u0000${x.link}`;
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k).push(x);
  }
  return [...groups.values()].map((g) => {
    const keys = g.filter((x) => !x.read).map((x) => x.key);
    return { ...g[0], key: g[0].key, count: g.length, keys, read: !keys.length,
      title: g.length > 1 ? `新增 ${g.length} 张：${g[0].title} 等` : g[0].title };
  });
}
