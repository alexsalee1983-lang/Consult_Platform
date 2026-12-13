// 六期 A194：界面日期时间唯一格式（术语表 T19）：北京时间、24 小时制，YYYY-MM-DD HH:mm；short 省年份写 MM-DD HH:mm。
// 不用 toLocaleString 拼格式：浏览器语言与时区不同会出“下午”“12/13”等不一致写法。
const FMT = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Shanghai", hourCycle: "h23",
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit",
});

export function fmtTime(at, { short = false, sec = false, empty = "—" } = {}) {
  if (!at) return empty;
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return empty;
  const p = Object.fromEntries(FMT.formatToParts(d).map((x) => [x.type, x.value]));
  const day = short ? `${p.month}-${p.day}` : `${p.year}-${p.month}-${p.day}`;
  return `${day} ${p.hour}:${p.minute}${sec ? `:${p.second}` : ""}`;
}
