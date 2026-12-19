// 六期 总成附录 F.6（issue 1732）：通知中心勿扰时段与同类合并显示。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import NotifyCenter from "./components/NotifyCenter.jsx";
import { resetPush } from "./push.js";
import { DEFAULT_QUIET, inQuiet, isQuiet, loadQuiet, mergeNotes, onDuty, saveQuiet, setOnDuty } from "./quiet.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);   // Node 自带的 localStorage 未启用，用 jsdom 的
const who = vi.hoisted(() => ({ user: null }));
vi.mock("./auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ user: who.user }) }));

class FakeES {
  static all = [];
  constructor(url) { this.url = url; this.h = {}; FakeES.all.push(this); }
  addEventListener(name, fn) { (this.h[name] ||= []).push(fn); }
  emit(name, data) { for (const fn of this.h[name] || []) fn({ data: JSON.stringify(data) }); }
  close() { this.closed = true; }
}

// 北京时间 = UTC+8：周三 2026-12-16 10:00 北京 = 02:00 UTC
const bj = (iso) => new Date(`${iso}+08:00`);
const realES = globalThis.EventSource;
const realFetch = globalThis.fetch;
let root, el;
beforeEach(() => { localStorage.clear(); FakeES.all = []; globalThis.EventSource = FakeES; });
afterEach(() => {
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
  resetPush();
  globalThis.EventSource = realES;
  globalThis.fetch = realFetch;
  vi.useRealTimers();
});

test("默认勿扰：北京时间 20:00～次日 08:00 与周末", () => {
  expect(DEFAULT_QUIET).toEqual({ from: "20:00", to: "08:00", weekend: true });
  expect(inQuiet(bj("2026-12-16T10:00:00"), DEFAULT_QUIET)).toBe(false);   // 周三上午
  expect(inQuiet(bj("2026-12-16T19:59:00"), DEFAULT_QUIET)).toBe(false);
  expect(inQuiet(bj("2026-12-16T20:00:00"), DEFAULT_QUIET)).toBe(true);
  expect(inQuiet(bj("2026-12-17T07:59:00"), DEFAULT_QUIET)).toBe(true);
  expect(inQuiet(bj("2026-12-17T08:00:00"), DEFAULT_QUIET)).toBe(false);
  expect(inQuiet(bj("2026-12-19T11:00:00"), DEFAULT_QUIET)).toBe(true);    // 周六
  expect(inQuiet(bj("2026-12-20T11:00:00"), DEFAULT_QUIET)).toBe(true);    // 周日
  expect(inQuiet(bj("2026-12-19T11:00:00"), { ...DEFAULT_QUIET, weekend: false })).toBe(false);
  expect(inQuiet(bj("2026-12-16T13:00:00"), { from: "12:00", to: "14:00", weekend: false })).toBe(true);   // 不跨夜
  expect(inQuiet(bj("2026-12-16T13:00:00"), { from: "09:00", to: "09:00", weekend: false })).toBe(false);  // 起止相同 = 不设时段
});

test("个人时段存浏览器本地；坏值退回默认", () => {
  expect(loadQuiet()).toEqual(DEFAULT_QUIET);
  saveQuiet({ from: "22:00", to: "07:00", weekend: false });
  expect(loadQuiet()).toEqual({ from: "22:00", to: "07:00", weekend: false });
  localStorage.setItem("notify.quiet", "{坏");
  expect(loadQuiet()).toEqual(DEFAULT_QUIET);
  localStorage.setItem("notify.quiet", JSON.stringify({ from: "25:00", to: "07:00", weekend: true }));
  expect(loadQuiet()).toEqual(DEFAULT_QUIET);
});

test("本人是进行中场次的主问或记录人时自动勿扰，场次结束即解除", () => {
  const now = bj("2026-12-16T10:00:00");
  expect(isQuiet(now)).toBe(false);
  setOnDuty("BANK-A:7", true, now);
  expect(onDuty(now)).toBe(true);
  expect(isQuiet(now)).toBe(true);
  expect(onDuty(new Date(now.getTime() + 13 * 3600e3))).toBe(false);   // 忘了收尾也不会一直勿扰
  setOnDuty("BANK-A:7", false, now);
  expect(isQuiet(now)).toBe(false);
});

const n = (key, kind, link, read = false, code = "BANK-A") => ({ key, kind, title: `卡 ${key}`, link, project_code: code, layer: "today", read });

test("同项目同类、同去处合并为一条“新增 N 张”；每场、每关口各一张", () => {
  const out = mergeNotes([
    n("c:1", "confirmation", "/project/BANK-A/confirm"),
    n("c:2", "confirmation", "/project/BANK-A/confirm", true),
    n("c:3", "confirmation", "/project/BANK-A/confirm"),
    n("c:4", "confirmation", "/project/GRID-B/confirm", false, "GRID-B"),
    n("w:1", "wrap", "/project/BANK-A/research?s=1"),
    n("w:2", "wrap", "/project/BANK-A/research?s=2"),
  ]);
  expect(out).toHaveLength(4);
  expect(out[0]).toMatchObject({ title: "新增 3 张：卡 c:1 等", keys: ["c:1", "c:3"], read: false, count: 3 });
  expect(out[1]).toMatchObject({ title: "卡 c:4", count: 1 });
  expect(out[2].title).toBe("卡 w:1");
  expect(out[3].title).toBe("卡 w:2");
  const allRead = mergeNotes([n("a", "x", "/l", true), n("b", "x", "/l", true)]);
  expect(allRead[0]).toMatchObject({ read: true, keys: [] });
});

test("F.6 15 分钟窗口：同类同去处超过 15 分钟的卡不合并", () => {
  const t = (key, ts) => ({ ...n(key, "confirmation", "/p/confirm"), ts });
  const out = mergeNotes([t("a", 1000), t("b", 1000 + 14 * 60), t("c", 1000 + 16 * 60 + 600)]);
  expect(out).toHaveLength(2);
  expect(out[0]).toMatchObject({ count: 2, title: "新增 2 张：卡 a 等" });
  expect(out[1]).toMatchObject({ count: 1, title: "卡 c" });
});

const user = { username: "u1", roles: ["consultant"] };
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    who.user = user;
    root.render(<MemoryRouter><NotifyCenter /></MemoryRouter>);
  });
}

test("工作时段：未读数增加时弹提示条；勿扰时只累计计数不弹", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(bj("2026-12-16T10:00:00"));
  await render();
  await act(async () => FakeES.all[0].emit("unread", { unread: 1 }));
  await act(async () => FakeES.all[0].emit("unread", { unread: 3 }));
  const toast = el.querySelector(".ntf-t");
  expect(toast?.textContent).toContain("2 条新通知");
  act(() => root.unmount()); root = null; resetPush(); FakeES.all = [];

  vi.setSystemTime(bj("2026-12-16T21:00:00"));
  await render();
  await act(async () => FakeES.all[0].emit("unread", { unread: 1 }));
  await act(async () => FakeES.all[0].emit("unread", { unread: 4 }));
  expect(el.querySelector(".ntf-t")).toBeNull();
  expect(el.querySelector(".ntf-b .n").textContent).toBe("4");          // 计数照常
  expect(el.querySelector(".ntf-b .n").classList.contains("pop")).toBe(false);
});

test("通知中心列表按同类合并显示，点合并项把组内未读一起记已读", async () => {
  const calls = [];
  globalThis.fetch = vi.fn(async (path, init) => {
    calls.push([path, init.body]);
    if (path === "/api/notifications/read") return { ok: true, status: 200, json: async () => ({ unread: 0 }) };
    return { ok: true, status: 200, json: async () => ({ unread: 2, items: [
      n("c:1", "confirmation", "/project/BANK-A/confirm"), n("c:2", "confirmation", "/project/BANK-A/confirm")] }) };
  });
  await render();
  await act(async () => el.querySelector(".ntf-b").click());
  const li = el.querySelectorAll(".ntf-l li");
  expect(li).toHaveLength(1);
  expect(li[0].textContent).toContain("新增 2 张");
  await act(async () => li[0].querySelector("a").click());
  expect(calls.some(([p, b]) => p === "/api/notifications/read" && b === JSON.stringify({ keys: ["c:1", "c:2"] }))).toBe(true);
});
