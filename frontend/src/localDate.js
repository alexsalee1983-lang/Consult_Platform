// 六期 A151（走查 LD31）：界面上的“今天”一律用本地日期 YYYY-MM-DD。
// 不用 toISOString().slice(0, 10)：那是 UTC 日期，北京时间 0～8 点会算成昨天，max=today 会挡住当天登记。
const pad = (n) => String(n).padStart(2, "0");
export function localDay(d = new Date()) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}
