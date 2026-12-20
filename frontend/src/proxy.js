// 总成附录 F.7 代理期（请假代理，v3.5 默认）：前端规则集中在这里，界面只调用。
// 后端（issue 1767）：GET /api/me/proxy → { mine: { proxy, proxy_name, start, end, active } | null,
//   covering: [{ user, name, start, end }]（我正代理谁）, candidates: [{ user, name }]（只列同项目成员） }；
// PUT 同址 { proxy: 用户名, start, end }（非同项目成员 422）；DELETE 同址取消。
// 我的任务：代理卡带 proxy_for（被代理人用户名）与 proxy_label（后端给的“代 某人”）；签署、补签、删除确认卡后端不派给代理人。
// 从代理卡去办时，该项目的请求带 X-Proxy-For: 被代理人用户名，审计记“代理”；签署接口带该头一律 403，所以签署路径不带。

const KEY = "cp.proxyFor";
export const NO_PROXY = new Set(["deliverable_review", "resign", "expert_review", "deletion"]);   // 与后端 my_tasks.NO_PROXY 一致

// 校验代理期表单；返回错误文案，空串表示可保存。start、end 为 YYYY-MM-DD（北京时间日）。
export function proxyError({ start, end, proxy } = {}, candidates = [], today = "") {
  if (!start || !end) return "请填起止日";
  if (end < start) return "结束日不能早于开始日";
  if (today && end < today) return "结束日不能早于今天";
  if (!proxy) return "请选代理人";
  if (!candidates.some((c) => c.user === proxy)) return "代理人须是同项目成员";
  return "";
}

// 卡片上的代理标记，文案以后端 proxy_label 为准
export const proxyTag = (t) => (t?.proxy_for ? t.proxy_label || `代 ${t.proxy_for}` : "");

// 签署不可代理：万一代理卡是签署类，不出去办按钮
export const signBlocked = (t) => Boolean(t?.proxy_for && (t.signature || NO_PROXY.has(t.kind)));

// 从任务卡去办：代理卡记下“代谁、哪个项目”，本人卡清掉
export function setActing(t, store = globalThis.sessionStorage) {
  try {
    if (t?.proxy_for && t.project_code) store?.setItem(KEY, JSON.stringify({ user: t.proxy_for, code: t.project_code }));
    else store?.removeItem(KEY);
  } catch { /* 存不了就不带头，审计按本人记 */ }
}

// 离开代理卡所在项目（回我的任务、侧栏进别处、切到别的项目）就清标记，之后再进同一项目按本人办（issue 1794）
export function keepActing(pathname, store = globalThis.sessionStorage) {
  try {
    const a = JSON.parse(store?.getItem(KEY) || "null");
    if (!a) return;
    const base = `/project/${encodeURIComponent(a.code || "")}`;
    const p = String(pathname || "");
    if (!a.code || (p !== base && !p.startsWith(`${base}/`))) store.removeItem(KEY);
  } catch { /* 读不了就不动 */ }
}

// 请求该带的 X-Proxy-For：只限代理卡所在项目的接口，签署路径不带
export function proxyHeader(path, store = globalThis.sessionStorage) {
  let a;
  try { a = JSON.parse(store?.getItem(KEY) || "null"); } catch { return ""; }
  if (!a?.user || !a.code) return "";
  const base = `/api/projects/${encodeURIComponent(a.code)}`;
  const p = String(path).split("?")[0];
  if (p !== base && !p.startsWith(`${base}/`)) return "";
  return /\/sign(\/|$)/.test(p) ? "" : a.user;
}
