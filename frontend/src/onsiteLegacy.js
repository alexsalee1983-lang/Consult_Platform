// 旧路由并入现场调研（5.13.1：调研段左栏只剩 调研准备 / 现场调研）：返回要跳转的地址，不用跳返回 null
// A237（总成 5.13）：演示旧锚点 p59-* 同样兼容跳转一个版本；LEGACY_SEGS 进左栏路由表，否则落 404
const OLD = { "n2-back": "n2-run?tab=collect", "n2-verify": "n2-run?tab=sess&kind=tech", "p59-schedule": "n2-prep?tab=cal",
  "p59-collect": "n2-run?tab=collect", "p59-tech": "n2-run?tab=sess&kind=tech", "p59-assistant": "n2-run?tab=sess&view=fill" };
export const LEGACY_SEGS = Object.keys(OLD);
export function legacyOnsite(code, seg, search = "") {
  const p = `/project/${encodeURIComponent(code)}`, b = `${p}/n2-run`;
  if (OLD[seg]) return `${p}/${OLD[seg]}`;
  const t = new URLSearchParams(search).get("tab");
  if (t === "survey") return `${b}?tab=sess&view=fill`;
  if (["rec", "obs", "daily"].includes(t)) return `${b}?tab=sess`;
  return null;
}
