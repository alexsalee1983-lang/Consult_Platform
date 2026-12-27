// 六期 A151（走查 LD31）：界面上的“今天”一律用本地日期 YYYY-MM-DD。
// 不用 toISOString().slice(0, 10)：那是 UTC 日期，北京时间 0～8 点会算成昨天，max=today 会挡住当天登记。
const pad = (n) => String(n).padStart(2, "0");

// issue 2311（总成 2.12 第 1 条 全局时点）：平台以服务器北京时间为“今天”。api.js 每次收到响应都用响应头 Date 校一次钟差，
// 逾期、今日场次、倒计时、截止一律从 serverNow() 算，不各页手写 new Date() / Date.now()；还没收到响应时用本机时间。
export const CLOCK_EVENT = "server-clock";
let skew = 0;
export function noteServerDate(header, local = Date.now()) {
  const at = header ? Date.parse(header) : NaN;
  if (Number.isNaN(at)) return;
  const next = at - local;
  if (Math.abs(next - skew) < 1500) return;   // Date 头只到秒，1.5 秒内的抖动不算
  skew = next;
  globalThis.window?.dispatchEvent?.(new Event(CLOCK_EVENT));
}
export const serverNow = () => Date.now() + skew;
export const resetServerClock = () => { skew = 0; };

export function localDay(d = new Date(serverNow())) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

// issue 1426（A185 BS20b/BS21）：接口给的时间一律按北京时间显示，与浏览器所在时区无关，同一事件各页一致。
// 中国不实行夏令时，固定 +8 小时即可；不带时区的时间戳按 UTC 理解（后端统一存 UTC），纯日期原样。
const BJ_MS = 8 * 3600 * 1000;
function bjIso(t) {
  let v = t;
  if (typeof v === "string" && /T\d{2}:\d{2}/.test(v) && !/(Z|[+-]\d{2}:?\d{2})$/.test(v)) v += "Z";
  const ms = v instanceof Date ? v.getTime() : typeof v === "number" ? v : Date.parse(v);
  return Number.isNaN(ms) ? "" : new Date(ms + BJ_MS).toISOString();
}
// 北京日期 YYYY-MM-DD；空值给 ""，坏值原样
export function bjDay(t) {
  if (t == null || t === "") return "";
  return bjIso(t).slice(0, 10) || String(t);
}
// 北京时间 YYYY-MM-DD HH:mm；sec 带秒，short 去掉年份（MM-DD HH:mm），empty 为空值占位
export function fmtTime(t, { sec = false, short = false, empty = "" } = {}) {
  if (t == null || t === "") return empty;
  const s = bjIso(t);
  if (!s) return String(t);
  return s.slice(short ? 5 : 0, sec ? 19 : 16).replace("T", " ");
}
// 北京“今天”与 N 天后（now 可传毫秒，便于测试）
export const bjToday = (now = serverNow()) => bjDay(now);
export const bjDayAfter = (n, now = serverNow()) => bjDay(now + n * 86400000);
// 北京墙钟：本地字段（getFullYear / getDate / getDay / getHours）等于服务器北京时间的 Date，给按本地日历算周、问候语的旧函数用
export const bjWall = (now = serverNow()) => new Date(bjIso(now).slice(0, 19));
// 页头“时点 MM-DD”
export const timepoint = (now = serverNow()) => bjDay(now).slice(5, 10);
