// 六期 issue 1755（总成 v3.5 附录 F.9）：时间、数字、空值统一显示。各页一律从这里取，不各写各的。
// 时间一律北京时间（服务端存 UTC；不带时区的时间戳按 UTC 理解，见 localDate.js）。now 可传毫秒，便于测试。
import { bjDay, fmtTime as bjAt, serverNow } from "./localDate.js";

export { bjDay, bjToday, bjDayAfter, localDay } from "./localDate.js";
// 完整时点 YYYY-MM-DD HH:mm（表格、审计等要看准确时点的地方）
export const fmtAt = bjAt;

const DAY = 86400000;
const WEEK = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];
const BAD = new Set(["null", "undefined", "NaN", "N/A", "n/a"]);

// 毫秒；坏值 NaN。不带时区的 ISO 时间按 UTC
function ms(t) {
  if (t instanceof Date) return t.getTime();
  if (typeof t === "number") return t;
  let v = String(t);
  if (/T\d{2}:\d{2}/.test(v) && !/(Z|[+-]\d{2}:?\d{2})$/.test(v)) v += "Z";
  return Date.parse(v);
}
const dayNum = (iso) => Date.parse(`${iso}T00:00:00Z`) / DAY;   // 北京日期 → 日序号

// 未填写成“—”；不出现 null、undefined、NaN、N/A。fallback 可给“不适用”“起草中”
export function fmtEmpty(v, fallback = "—") {
  if (v == null || v === "") return fallback;
  if (typeof v === "number" && !Number.isFinite(v)) return fallback;
  if (typeof v === "string" && BAD.has(v.trim())) return fallback;
  return v;
}

// 相对时间：1 小时内“N 分钟前”；今天“HH:mm”；昨天“昨天 HH:mm”；7 天内“周三 HH:mm”；更早“MM-DD”；跨年“YYYY-MM-DD”
export function fmtTime(t, now = serverNow()) {
  if (t == null || t === "") return "—";
  const at = ms(t);
  if (Number.isNaN(at)) return fmtEmpty(String(t));
  const full = bjAt(at);              // YYYY-MM-DD HH:mm（北京）
  const hm = full.slice(11, 16);
  const diff = now - at;
  if (diff >= 0 && diff < 3600000) return `${Math.max(1, Math.floor(diff / 60000))} 分钟前`;
  const days = dayNum(bjDay(now)) - dayNum(full.slice(0, 10));
  if (days === 0) return hm;
  if (days === 1) return `昨天 ${hm}`;
  if (days > 1 && days < 7) return `${WEEK[new Date(`${full.slice(0, 10)}T00:00:00Z`).getUTCDay()]} ${hm}`;
  return full.slice(0, 4) === bjDay(now).slice(0, 4) ? full.slice(5, 10) : full.slice(0, 10);
}
// 悬停：YYYY-MM-DD HH:mm 北京时间
export function fmtTimeTitle(t) {
  const s = t == null || t === "" ? "" : bjAt(t);
  return /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$/.test(s) ? `${s} 北京时间` : "";
}

// 月-日：纯日期或时间戳都取北京日期的 MM-DD；空给 ""
export function mmdd(t) {
  if (t == null || t === "") return "";
  const d = /^\d{4}-\d{2}-\d{2}$/.test(String(t)) ? String(t) : bjDay(t);
  return /^\d{4}-\d{2}-\d{2}/.test(d) ? d.slice(5, 10) : String(t).slice(5, 10);
}

// 截止日：{ text: "MM-DD（还剩 N 天 / 今天到期 / 逾期 N 天）", late }；逾期用红字（调用方按 late 加 tx-r）
export function dueInfo(due, now = serverNow()) {
  if (due == null || due === "") return { text: "—", late: false, days: null };
  const d = /^\d{4}-\d{2}-\d{2}$/.test(String(due)) ? String(due) : bjDay(due);
  if (!/^\d{4}-\d{2}-\d{2}$/.test(d)) return { text: fmtEmpty(String(due)), late: false, days: null };
  const days = dayNum(d) - dayNum(bjDay(now));
  const tail = days > 0 ? `还剩 ${days} 天` : days === 0 ? "今天到期" : `逾期 ${-days} 天`;
  return { text: `${d.slice(5)}（${tail}）`, late: days < 0, days };
}
export const fmtDue = (due, now) => dueInfo(due, now).text;

// 整数千分位；0 照样显示“0”；空或坏值“—”
export function fmtNum(n) {
  if (n == null || n === "") return "—";
  const v = Number(n);
  if (!Number.isFinite(v)) return "—";
  return Math.round(v).toLocaleString("en-US");
}

// 百分比取整，不足 1% 写“<1%”，0 照常“0%”。给 total 时按 part / total 算；total 为 0 写“—”
export function fmtPct(part, total) {
  if (part == null || part === "") return "—";
  let v = Number(part);
  if (total !== undefined) {
    const t = Number(total);
    if (!Number.isFinite(t) || t === 0) return "—";
    v = (v / t) * 100;
  }
  if (!Number.isFinite(v)) return "—";
  if (v > 0 && v < 1) return "<1%";
  return `${Math.round(v)}%`;
}
