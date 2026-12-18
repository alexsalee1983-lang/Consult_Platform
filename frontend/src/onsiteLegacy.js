// 旧路由并入现场调研（5.13.1：调研段左栏只剩 调研准备 / 现场调研）：返回要跳转的地址，不用跳返回 null
export function legacyOnsite(code, seg, search = "") {
  const b = `/project/${encodeURIComponent(code)}/n2-run`;
  if (seg === "n2-back") return `${b}?tab=collect`;
  if (seg === "n2-verify") return `${b}?tab=sess&kind=tech`;
  const t = new URLSearchParams(search).get("tab");
  if (t === "survey") return `${b}?tab=sess&view=fill`;
  if (["rec", "obs", "daily"].includes(t)) return `${b}?tab=sess`;
  return null;
}
