// 六期 A200（issue 1444）：列表页三项能力——保存视图、批量操作、密度切换——的纯函数部分。
// 视图 = 列表页筛选在地址里的那几个参数（A187 已把筛选放进地址）；只存在本人浏览器（localStorage），按账号 + 页面分开，
// 不进后端、不记客户原文（只是筛选条件）。密度全平台一个开关，写在 <html data-density>，样式见 theme.css。

export const VIEW_MAX = 10;
export const VIEW_NAME_MAX = 20;
export const DENSITIES = [["cozy", "舒适"], ["compact", "紧凑"]];
const DENSITY_KEY = "cp.density";

function storage(s) {
  if (s !== undefined) return s;
  try { return globalThis.localStorage || null; } catch { return null; }
}

const viewKey = (scope) => `cp.views.${scope}`;

export function loadViews(scope, s) {
  const st = storage(s);
  try {
    const raw = JSON.parse(st?.getItem(viewKey(scope)) || "[]");
    return Array.isArray(raw) ? raw.filter((v) => v && typeof v.name === "string" && typeof v.q === "string").slice(0, VIEW_MAX) : [];
  } catch {
    return [];
  }
}

function persist(scope, list, s) {
  try { storage(s)?.setItem(viewKey(scope), JSON.stringify(list)); } catch { /* 存不下就只在本次有效 */ }
  return list;
}

// 同名覆盖，新存的排最前，最多 VIEW_MAX 个
export function saveView(scope, name, q, s) {
  const n = String(name || "").trim().slice(0, VIEW_NAME_MAX);
  if (!n) return loadViews(scope, s);
  const rest = loadViews(scope, s).filter((v) => v.name !== n);
  return persist(scope, [{ name: n, q }, ...rest].slice(0, VIEW_MAX), s);
}

export function removeView(scope, name, s) {
  return persist(scope, loadViews(scope, s).filter((v) => v.name !== name), s);
}

// 只取本页筛选参数（keys），按 keys 顺序拼成稳定字符串，便于和已存视图比对
export function viewQuery(params, keys) {
  const q = new URLSearchParams();
  for (const k of keys) {
    const v = params.get(k);
    if (v) q.set(k, v);
  }
  return q.toString();
}

// 套用视图：去掉本页筛选参数，再写入视图里的；其他参数（页签之外的 focus 等）保留
export function applyView(params, keys, q) {
  const next = new URLSearchParams(params);
  for (const k of keys) next.delete(k);
  new URLSearchParams(q).forEach((v, k) => { if (keys.includes(k)) next.set(k, v); });
  return next;
}

export function loadDensity(s) {
  try { return storage(s)?.getItem(DENSITY_KEY) === "compact" ? "compact" : "cozy"; } catch { return "cozy"; }
}

export function saveDensity(d, s) {
  const v = d === "compact" ? "compact" : "cozy";
  try { storage(s)?.setItem(DENSITY_KEY, v); } catch { /* 同上 */ }
  return v;
}

// 选择状态：none / some / all（表头“全选”框的勾选与半选）
export function pickState(picked, keys) {
  const n = keys.filter((k) => picked.has(k)).length;
  if (n === 0) return "none";
  return n === keys.length ? "all" : "some";
}

export function toggleKey(picked, k) {
  const next = new Set(picked);
  if (next.has(k)) next.delete(k); else next.add(k);
  return next;
}

// 批量操作逐个执行（不并发打满后端），一个失败不影响其他；返回成功与失败清单
export async function runBatch(items, fn) {
  const ok = [];
  const fail = [];
  for (const it of items) {
    try {
      await fn(it);
      ok.push(it);
    } catch (e) {
      fail.push({ item: it, error: e?.message || "失败" });
    }
  }
  return { ok, fail };
}

export function batchSummary(verb, { ok, fail }, label = (x) => String(x)) {
  const head = `已${verb} ${ok.length} 项`;
  if (!fail.length) return head;
  return `${head}，${fail.length} 项未成功：${fail.map((f) => `${label(f.item)}（${f.error}）`).join("、")}`;
}
