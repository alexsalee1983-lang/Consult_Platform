// 六期 A198（issue 1442）：单一推送通道。整个页面只开一条 EventSource（/api/events），替代各页 3 秒轮询。
// 服务端只推两种事件：unread {unread, quiet} 未读数与此刻是否勿扰（issue 1822）；changed {tables} 哪些表变了（只有表名，取数仍走各自接口，权限由接口把关）。
// 收到 changed 先作废 A183 共用取数结果，再通知订阅了相关表的页面重取。
// 浏览器没有 EventSource、或连接被拒（如会话过期 401）时退回 FALLBACK_MS 一次的慢刷新，并顺带重连。
import { dropShared } from "./api.js";

export const EVENTS_PATH = "/api/events";
export const FALLBACK_MS = 30000;
export const JOBS = "jobs";               // 后台任务开始、结束（解析、生成、导出、评审……）
export const TASKS = "task_items";        // “我的任务”待办表重算了

const subs = new Set();                   // { tables: Set | null, fn }
const unreadSubs = new Set();
let es = null;
let fallback = 0;
let unread = null;
let quiet;                                // issue 1822：服务端随未读数推来的勿扰状态；本地改未读数时沿用上次

function fire(tables) {
  dropShared();
  for (const s of [...subs]) {
    if (!s.tables || !tables || tables.some((t) => s.tables.has(t))) s.fn(tables);
  }
}

function setUnread(n, q = quiet) {
  unread = n;
  quiet = q;
  for (const fn of [...unreadSubs]) fn(n, q);
}

function startFallback() {
  if (fallback) return;
  fallback = setInterval(() => {
    fire(null);
    if (!es || es.readyState === 2) connect();
  }, FALLBACK_MS);
}

function stopFallback() {
  clearInterval(fallback);
  fallback = 0;
}

function connect() {
  const ES = globalThis.EventSource;
  if (!ES) { startFallback(); return; }
  es?.close();
  es = new ES(EVENTS_PATH, { withCredentials: true });
  es.addEventListener("open", stopFallback);
  es.addEventListener("unread", (e) => { try { const d = JSON.parse(e.data); setUnread(d.unread, typeof d.quiet === "boolean" ? d.quiet : undefined); } catch { /* 坏数据：等下一条 */ } });
  es.addEventListener("changed", (e) => {
    let tables = null;
    try { tables = JSON.parse(e.data).tables; } catch { /* 坏数据：按全部变了处理 */ }
    fire(tables);
  });
  es.addEventListener("error", () => { if (es?.readyState === 2) startFallback(); });   // 2 = CLOSED：不再自动重连
}

function ensure() {
  if (!es && !fallback) connect();
}

function release() {
  if (subs.size || unreadSubs.size) return;
  es?.close();
  es = null;
  stopFallback();
}

// 订阅：tables 为表名数组（含 JOBS、TASKS），null 为任何变化；返回取消订阅
export function onChange(tables, fn) {
  const s = { tables: tables ? new Set(tables) : null, fn };
  subs.add(s);
  ensure();
  return () => { subs.delete(s); release(); };
}

// 未读数：订阅时已知就立即回一次
export function onUnread(fn) {
  unreadSubs.add(fn);
  ensure();
  if (unread != null) fn(unread, quiet);
  return () => { unreadSubs.delete(fn); release(); };
}

// 本页标了已读：先在本地更新（其他页签等下次推送）
export function localUnread(n, q) {
  setUnread(n, q);
}

// 等下一次相关变化（或 ms 毫秒兜底），给“发起后等结果”的循环用
export function nextChange(tables, ms = FALLBACK_MS) {
  return new Promise((resolve) => {
    let off = () => {};
    const t = setTimeout(() => { off(); resolve(null); }, ms);
    off = onChange(tables, (x) => { clearTimeout(t); off(); resolve(x); });
  });
}

// 测试用：复位模块状态
export function resetPush() {
  subs.clear();
  unreadSubs.clear();
  es?.close();
  es = null;
  stopFallback();
  unread = null;
  quiet = undefined;
}
