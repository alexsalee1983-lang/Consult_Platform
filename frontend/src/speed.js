// 六期 A250（总成 2.7“0.1s 分层目标”，做法 1、2、5、6；不加依赖，自写最小实现）：
// 先显示后刷新（useCached）、悬停预取（hoverPrefetch）、乐观更新与回滚（optimistic）、长列表虚拟化（windowRange / useVirtual）、
// 交互耗时埋点（track / timed：只记页面、动作类型、耗时，不记内容，红线 4）。
import { useCallback, useEffect, useRef, useState } from "react";
import { peek, request } from "./api.js";

// ---------- 1. 先显示、后刷新 ----------
// 有缓存先用缓存渲染，后台再取；取回的是同一对象（ETag 未变 / 内容未变）时 React 不重渲染。
// 返回 [数据, 错误, 重取]；失败时保留缓存（数据截至上次），由页面显示“没加载出来 · 重试”
export function useCached(path, fetcher) {
  const [data, setData] = useState(() => (path ? peek(path) : undefined));
  const [error, setError] = useState(null);
  const fetchRef = useRef(fetcher);
  fetchRef.current = fetcher;
  const reload = useCallback(() => {
    if (!path) return Promise.resolve();
    setError(null);
    return Promise.resolve().then(() => fetchRef.current()).then(setData, setError);
  }, [path]);
  useEffect(() => {
    setData(path ? peek(path) : undefined);
    reload();
  }, [path, reload]);
  return [data, error, reload, setData];
}

// ---------- 1. 悬停预取 ----------
// 鼠标在左栏或链接上停约 150ms，预取该页代码块（import()）和该页取数（进共用表与上次响应缓存）
export const HOVER_MS = 150;
const PREFETCH = new Map();   // 路由前缀 → { load, data: [地址] }
const loaded = new Set();

export function registerPrefetch(prefix, spec) {
  PREFETCH.set(prefix, spec);
}

export function prefetchFor(to) {
  const path = String(to || "").split(/[?#]/)[0];
  let best = null;
  for (const [prefix, spec] of PREFETCH) {
    if ((path === prefix || path.startsWith(`${prefix}/`)) && (!best || prefix.length > best[0].length)) best = [prefix, spec];
  }
  return best ? best[1] : null;
}

export function prefetchRoute(to) {
  const spec = prefetchFor(to);
  if (!spec) return;
  if (spec.load && !loaded.has(spec.load)) {
    loaded.add(spec.load);
    spec.load().catch(() => loaded.delete(spec.load));   // 代码块没取到：下次悬停再试
  }
  for (const p of spec.data || []) request(p).catch(() => {});   // 可忽略：只是预热，进页面会照常取并处理失败
}

export function hoverPrefetch(to) {
  let timer = null;
  const stop = () => { if (timer) { clearTimeout(timer); timer = null; } };
  const start = () => { stop(); timer = setTimeout(() => { timer = null; prefetchRoute(to); }, HOVER_MS); };
  return { onMouseEnter: start, onFocus: start, onMouseLeave: stop, onBlur: stop, onClick: markNav };
}

// 点击导航时记下时刻，usePageTiming 量“点击到新页面首帧”
let navAt = 0;
export function markNav() {
  navAt = now();
}

// 左栏全局页（页面代码块与 App.jsx 的 lazyPage 是同一模块，Vite 只取一次）
registerPrefetch("/my-tasks", { load: () => import("./pages/MyTasks.jsx"), data: ["/api/my-tasks"] });
registerPrefetch("/projects", { load: () => import("./pages/Projects.jsx"), data: ["/api/projects"] });
registerPrefetch("/indicators", { load: () => import("./pages/Indicators.jsx"), data: ["/api/indicators?days=30", "/api/indicators/quarter"] });
registerPrefetch("/quality-incidents", { load: () => import("./pages/QualityIncidents.jsx"), data: [] });
registerPrefetch("/kb/panorama", { load: () => import("./pages/KbPanorama.jsx"), data: [] });
registerPrefetch("/kb/health", { load: () => import("./pages/KbHealth.jsx"), data: [] });
registerPrefetch("/kb/gaps", { load: () => import("./pages/KbGaps.jsx"), data: [] });
registerPrefetch("/kb/intake", { load: () => import("./pages/KbIntake.jsx"), data: [] });
registerPrefetch("/kb/sources", { load: () => import("./pages/KbSources.jsx"), data: [] });
registerPrefetch("/audit", { load: () => import("./pages/Audit.jsx"), data: [] });
registerPrefetch("/admin/users", { load: () => import("./pages/Users.jsx"), data: [] });

// ---------- 2. 乐观更新 ----------
// 本地先变（apply），后台提交（commit）；成功用服务端返回值（有的话）覆盖，失败回滚到提交前并给出“没保存上 · 原因”。
// 签署、定稿、外发、删除、关口放行不用这个（总成 2.7 做法 2），按钮显示“进行中”等服务端确认。
// prev 由调用方传当前值（React 的函数式更新在下次渲染才执行，不能靠它记回滚点）
export async function optimistic({ prev, set, apply, commit, page = "", action = "optimistic" }) {
  const before = prev;
  set(apply(prev));
  const t0 = now();
  try {
    const r = await commit();
    if (r !== undefined && r !== null) set(r);
    return { ok: true, data: r };
  } catch (e) {
    set(before);
    return { ok: false, error: e, message: `没保存上 · ${e?.message || "原因不明"}` };
  } finally {
    if (page) track(page, action, now() - t0);
  }
}

// ---------- 5. 长列表虚拟化 ----------
// 超过 VIRTUAL_MIN 行才虚拟化；行高按固定估计，上下用占位撑出滚动高度
export const VIRTUAL_MIN = 100;

export function windowRange({ count, rowH, top, height, overscan = 8, min = VIRTUAL_MIN }) {
  if (count <= min) return { start: 0, end: count, padTop: 0, padBottom: 0 };
  const first = Math.min(count, Math.max(0, Math.floor(top / rowH)));
  const start = Math.max(0, first - overscan);
  const end = Math.min(count, first + Math.ceil(height / rowH) + overscan);
  return { start: Math.min(start, end), end, padTop: Math.min(start, end) * rowH, padBottom: (count - end) * rowH };
}

// box 展开到滚动容器上（限高、自身滚动）；超过阈值才限高。占位行用 <tr className="vpad" style={{ "--vpad": `${padTop}px` }} />
export function useVirtual(count, { rowH = 36, height = 560, overscan = 8, min = VIRTUAL_MIN } = {}) {
  const [top, setTop] = useState(0);
  const on = count > min;
  const r = windowRange({ count, rowH, top, height, overscan, min });
  const onScroll = useCallback((e) => setTop(e.currentTarget.scrollTop), []);
  // 只经自定义属性传高度（issue 1406 口径），样式在 theme.css [data-vbox] / .vpad
  const box = on ? { onScroll, "data-vbox": "", style: { "--vbox": `${height}px` } } : {};
  return { ...r, on, box };
}

// ---------- 6. 交互耗时埋点 ----------
// 只记 { page, action, ms }：页面地址去掉查询串、项目编号归一成 :code；动作只收短标识，带内容的丢弃。
// 慢于 SLOW_MS 的次数单独计数，送到 系统 › 指标看板 “速度”块（接口由 A251 #1608 提供，送出函数在那里接上）
export const SLOW_MS = 100;
const BUF_MAX = 200;
let buf = [];
let slow = 0;
let sender = null;
const ACTION = /^[a-z][a-z0-9_.-]{0,39}$/;

function now() {
  return globalThis.performance?.now?.() ?? Date.now();
}

export function normalizePage(path) {
  return String(path || "").split(/[?#]/)[0]
    .replace(/^\/(project|chat)\/[^/]+/, "/$1/:code")
    .replace(/\/\d+(?=\/|$)/g, "/:id")
    .slice(0, 80);
}

export function track(page, action, ms) {
  if (!ACTION.test(String(action)) || !Number.isFinite(ms) || ms < 0) return;
  const row = { page: normalizePage(page), action, ms: Math.round(ms) };
  if (row.ms > SLOW_MS) slow += 1;
  buf.push(row);
  if (buf.length > BUF_MAX) buf = buf.slice(-BUF_MAX);
}

export async function timed(page, action, fn) {
  const t0 = now();
  try { return await fn(); } finally { track(page, action, now() - t0); }
}

export function perfBuffer() {
  return buf.slice();
}

export function slowCount() {
  return slow;
}

export function resetPerf() {
  buf = [];
  slow = 0;
}

export function setPerfSender(fn) {
  sender = fn;
}

export function flushPerf() {
  if (!sender || !buf.length) return;
  const rows = buf.map(({ page, action, ms }) => ({ page, action, ms }));
  buf = [];
  try { sender(rows); } catch { /* 可忽略：埋点送不出不影响页面 */ }
}

// 六期 F.11（#1844）：送到 /api/client-perf/batch 前归一：动作只分 nav / main（进入到主动作完成）/ click，路由不合规的丢弃
const ROUTE = /^\/[A-Za-z0-9/:_.-]*$/;
export function perfRows(rows) {
  return rows.filter((r) => ROUTE.test(r.page) && Number.isFinite(r.ms)).map((r) => ({
    route: r.page, action: r.action === "navigate" ? "nav" : r.action === "main" ? "main" : "click",
    ms: Math.min(600000, Math.max(0, Math.round(r.ms))) }));
}

// 定时（默认 60 秒）与离开页面时送一批；返回停止函数
export function startPerfSender(send, everyMs = 60000) {
  setPerfSender((rows) => { const out = perfRows(rows); if (out.length) send(out); });
  const id = setInterval(flushPerf, everyMs);
  const onHide = () => flushPerf();
  globalThis.addEventListener?.("pagehide", onHide);
  return () => { clearInterval(id); globalThis.removeEventListener?.("pagehide", onHide); setPerfSender(null); };
}

// 页面切换耗时：路由变化到下一帧绘制（有缓存或已预取时应 ≤100ms）
export function usePageTiming(pathname) {
  useEffect(() => {
    const t0 = navAt || now();
    navAt = 0;
    const raf = globalThis.requestAnimationFrame;
    if (!raf) return undefined;
    const id = raf(() => track(pathname, "navigate", now() - t0));
    return () => globalThis.cancelAnimationFrame?.(id);
  }, [pathname]);
}
