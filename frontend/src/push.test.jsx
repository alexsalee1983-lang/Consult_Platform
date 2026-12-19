// 六期 A198（issue 1442）：单一推送通道与通知中心。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import NotifyCenter from "./components/NotifyCenter.jsx";
import { FALLBACK_MS, JOBS, nextChange, onChange, onUnread, resetPush } from "./push.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
const who = vi.hoisted(() => ({ user: null }));
vi.mock("./auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: who.user }) }));

class FakeES {
  static all = [];
  constructor(url) { this.url = url; this.readyState = 0; this.h = {}; FakeES.all.push(this); }
  addEventListener(name, fn) { (this.h[name] ||= []).push(fn); }
  emit(name, data) { for (const fn of this.h[name] || []) fn({ data: JSON.stringify(data) }); }
  close() { this.readyState = 2; this.closed = true; }
}

const realES = globalThis.EventSource;
const realFetch = globalThis.fetch;
let root, el;
beforeEach(() => { FakeES.all = []; globalThis.EventSource = FakeES; });
afterEach(() => {
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
  resetPush();
  globalThis.EventSource = realES;
  globalThis.fetch = realFetch;
  vi.useRealTimers();
});

test("整页只开一条连接；按表名分发，取消全部订阅后关闭", () => {
  const a = vi.fn(), b = vi.fn(), any = vi.fn();
  const offA = onChange([JOBS], a), offB = onChange(["kb_versions"], b), offAny = onChange(null, any);
  expect(FakeES.all).toHaveLength(1);
  expect(FakeES.all[0].url).toBe("/api/events");
  FakeES.all[0].emit("changed", { tables: ["jobs", "projects"] });
  expect(a).toHaveBeenCalledTimes(1);
  expect(b).not.toHaveBeenCalled();
  expect(any).toHaveBeenCalledTimes(1);
  offA(); offB(); offAny();
  expect(FakeES.all[0].closed).toBe(true);
});

test("收到变化先作废共用取数结果，页面重取拿到新数据", async () => {
  const { api } = await import("./api.js");
  let n = 0;
  globalThis.fetch = vi.fn(async () => ({ ok: true, status: 200, json: async () => ({ n: ++n }) }));
  expect((await api.kbBatches()).n).toBe(1);
  expect((await api.kbBatches()).n).toBe(1);          // 2.5 秒内共用
  onChange(null, () => {});
  FakeES.all[0].emit("changed", { tables: ["kb_versions"] });
  expect((await api.kbBatches()).n).toBe(2);
});

test("未读数推送：订阅后立即拿到已知值", () => {
  const seen = [];
  onUnread((x) => seen.push(x));
  FakeES.all[0].emit("unread", { unread: 3 });
  const late = [];
  onUnread((x) => late.push(x));
  expect(seen).toEqual([3]);
  expect(late).toEqual([3]);
});

test("没有 EventSource 时退回 30 秒慢刷新，不是 3 秒轮询", () => {
  vi.useFakeTimers();
  globalThis.EventSource = undefined;
  const f = vi.fn();
  onChange(null, f);
  vi.advanceTimersByTime(3000);
  expect(f).not.toHaveBeenCalled();
  vi.advanceTimersByTime(FALLBACK_MS);
  expect(f).toHaveBeenCalledTimes(1);
});

test("nextChange：等到相关变化即返回，无关变化不算", async () => {
  const p = nextChange([JOBS]);
  FakeES.all[0].emit("changed", { tables: ["projects"] });
  FakeES.all[0].emit("changed", { tables: ["jobs"] });
  expect(await p).toEqual(["jobs"]);
});

const user = { username: "u1", roles: ["consultant"] };
const notes = { unread: 1, items: [
  { key: "confirmation:1", kind: "confirmation", title: "确认 D4 范围", link: "/project/BANK-A", project_code: "BANK-A", layer: "today", read: false },
  { key: "confirmation:2", kind: "confirmation", title: "签署 D2", link: "/project/BANK-A/sign", project_code: "BANK-A", layer: "today", read: true },
] };

async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    who.user = user;
    root.render(<MemoryRouter><NotifyCenter /></MemoryRouter>);
  });
}

test("通知中心：铃上的未读数随推送实时变；点开列出卡，全部标为已读", async () => {
  const calls = [];
  globalThis.fetch = vi.fn(async (path, init) => {
    calls.push([init.method, path, init.body]);
    if (path === "/api/notifications/read") return { ok: true, status: 200, json: async () => ({ unread: 0 }) };
    return { ok: true, status: 200, json: async () => notes };
  });
  await render();
  const bell = el.querySelector(".ntf-b");
  expect(bell.querySelector(".n")).toBeNull();
  await act(async () => FakeES.all[0].emit("unread", { unread: 2 }));
  expect(bell.querySelector(".n").textContent).toBe("2");
  expect(bell.getAttribute("aria-label")).toBe("通知，2 条未读");
  await act(async () => bell.click());
  expect(el.querySelectorAll(".ntf-l li")).toHaveLength(2);
  expect(el.querySelectorAll(".ntf-l li.un")).toHaveLength(1);
  expect(bell.querySelector(".n").textContent).toBe("1");          // 打开时以接口为准
  const btn = [...el.querySelectorAll("button")].find((b) => b.textContent === "全部标为已读");
  await act(async () => btn.click());
  expect(calls.some(([m, p, body]) => m === "POST" && p === "/api/notifications/read" && body === "{}")).toBe(true);
  expect(globalThis.fetch).not.toHaveBeenCalledWith(expect.stringMatching(/my-tasks/), expect.anything());
});

test("通知中心：无业务角色、非系统管理员不显示", async () => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    who.user = { username: "a", roles: ["auditor"] };
    root.render(<MemoryRouter><NotifyCenter /></MemoryRouter>);
  });
  expect(el.querySelector(".ntf")).toBeNull();
  expect(FakeES.all).toHaveLength(0);
});
