// 六期 A151（走查 LD31）：界面上的“今天”一律用本地日期 YYYY-MM-DD。
// 不用 toISOString().slice(0, 10)：那是 UTC 日期，北京时间 0～8 点会算成昨天，max=today 会挡住当天登记。
const pad = (n) => String(n).padStart(2, "0");
export function localDay(d = new Date()) {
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
export const bjToday = (now = Date.now()) => bjDay(now);
export const bjDayAfter = (n, now = Date.now()) => bjDay(now + n * 86400000);
