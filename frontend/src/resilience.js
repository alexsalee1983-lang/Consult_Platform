// 六期 A184（issue 1425）：防白屏、防丢稿的纯逻辑，组件与 node --test 共用。
// 1) 错误上报只带：类型、组件名、消息哈希、页面路由模板（红线 4：不带原文、堆栈、页面数据、项目代号）
// 2) 本地草稿：普通档按对象键存本机 localStorage，保存成功清除，7 天过期；严格保护不落盘（与调研助手 #429 一致）
// 3) 未保存登记：编辑中的组件登记“有未保存修改”，离开页面 / 站内跳转时据此提示

// ---------- 错误上报 ----------
const SAFE_SEG = /^[A-Za-z][A-Za-z0-9_-]{0,40}$/;
const ID_AFTER = new Set(["project", "chat", "card"]);   // 这些段后面一段是项目代号 / 对象名

// /project/BANK-A-2026/n3-report?d=D3 → /project/:code/n3-report；数字、非 ASCII、可疑长串一律换成 :id
export function routeTemplate(pathname) {
  const segs = String(pathname || "/").split(/[?#]/)[0].split("/").filter(Boolean);
  const out = segs.map((s, i) => {
    if (i > 0 && ID_AFTER.has(segs[i - 1])) return segs[i - 1] === "card" ? ":kind" : ":code";
    return SAFE_SEG.test(s) && !/\d{3,}/.test(s) ? s : ":id";
  });
  return `/${out.join("/")}`.slice(0, 160);
}

// FNV-1a 两个种子各 32 位，拼成 16 位十六进制；只用于“同一错误”归并，不可还原原文
export function hashMessage(text) {
  const s = String(text ?? "");
  const one = (seed) => {
    let h = seed >>> 0;
    for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619) >>> 0; }
    return h.toString(16).padStart(8, "0");
  };
  return one(2166136261) + one(0x9747b28c);
}

// React componentStack 第一帧的组件名（“at DocEditor (…)” 或 “DocEditor@…”）；取不到为空
export function componentFromStack(stack) {
  const m = /(?:^|\n)\s*(?:at\s+)?([A-Z][A-Za-z0-9_$]{0,63})(?:\s|@|$)/.exec(String(stack || ""));
  return m ? m[1] : "";
}

export function errorReport(kind, error, component = "", pathname = "/") {
  const msg = error && typeof error === "object" ? `${error.name || "Error"}:${error.message || ""}` : String(error);
  const comp = /^[A-Za-z0-9_.$-]{1,64}$/.test(component) ? component : "";
  return { kind, component: comp, message_hash: hashMessage(msg), route: routeTemplate(pathname) };
}

// 同一页面会话最多报 20 条，同一 (类型, 哈希, 路由) 只报一次，防止循环出错刷接口
export function makeReporter(send, limit = 20) {
  const seen = new Set();
  return (body) => {
    const k = `${body.kind}|${body.message_hash}|${body.route}`;
    if (seen.has(k) || seen.size >= limit) return false;
    seen.add(k);
    Promise.resolve().then(() => send(body)).catch(() => {});   // 可忽略：错误上报本身失败不再上报，避免循环
    return true;
  };
}

// ---------- 本地草稿 ----------
export const DRAFT_PREFIX = "cp-draft:";
export const DRAFT_TTL_MS = 7 * 24 * 3600 * 1000;

function storage() {
  try { return globalThis.localStorage || null; } catch { return null; }
}

export function saveLocalDraft(key, value, now = Date.now(), store = storage()) {
  try { store?.setItem(DRAFT_PREFIX + key, JSON.stringify({ v: value, at: now })); return true; } catch { return false; }
}

export function loadLocalDraft(key, now = Date.now(), store = storage()) {
  try {
    const raw = store?.getItem(DRAFT_PREFIX + key);
    if (!raw) return null;
    const d = JSON.parse(raw);
    if (!d || typeof d.at !== "number" || now - d.at > DRAFT_TTL_MS) { store.removeItem(DRAFT_PREFIX + key); return null; }
    return { value: d.v, at: d.at };
  } catch { return null; }
}

export function clearLocalDraft(key, store = storage()) {
  try { store?.removeItem(DRAFT_PREFIX + key); } catch { /* 无痕模式等 */ }
}

// 主动退出登录时清掉本机全部草稿（共用电脑不留稿）；会话过期弹层重登不清
export function clearAllLocalDrafts(store = storage()) {
  try {
    const keys = [];
    for (let i = 0; i < (store?.length || 0); i++) { const k = store.key(i); if (k?.startsWith(DRAFT_PREFIX)) keys.push(k); }
    keys.forEach((k) => store.removeItem(k));
  } catch { /* 同上 */ }
}

export const sameValue = (a, b) => JSON.stringify(a ?? null) === JSON.stringify(b ?? null);

// ---------- 未保存登记 ----------
const dirty = new Set();
export function setDirty(id, on) { if (on) dirty.add(id); else dirty.delete(id); }
export const hasDirty = () => dirty.size > 0;
export function clearDirty() { dirty.clear(); }
export const LEAVE_TEXT = "有未保存的修改，离开后本页的修改不会提交（普通档项目已在本机暂存草稿，回来可恢复）。确定离开？";

// 站内链接点击是否要拦：左键、无修饰键、同源、不是新窗口 / 下载、去的不是当前地址
export function shouldIntercept(e, anchor, here) {
  if (!anchor || e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return false;
  if ((anchor.target && anchor.target !== "_self") || anchor.hasAttribute("download")) return false;
  let to;
  try { to = new URL(anchor.href, here.href); } catch { return false; }
  if (to.origin !== here.origin) return false;
  return to.pathname + to.search !== here.pathname + here.search;
}
