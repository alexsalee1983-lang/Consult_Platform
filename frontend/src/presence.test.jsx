// 六期 #1859（总成附录 F.4）：“正在编辑”通用 hook 与纯逻辑。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { resetPush } from "./push.js";
import { HEARTBEAT_MS, othersBySection, presenceLabel, presencePath, usePresence } from "./presence.js";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

class FakeES {
  static all = [];
  constructor(url) { this.url = url; this.readyState = 0; this.h = {}; FakeES.all.push(this); }
  addEventListener(name, fn) { (this.h[name] ||= []).push(fn); }
  emit(name, data) { for (const fn of this.h[name] || []) fn({ data: JSON.stringify(data) }); }
  close() { this.readyState = 2; }
}

const realES = globalThis.EventSource;
const realFetch = globalThis.fetch;
let root, el, calls, listing;
beforeEach(() => {
  FakeES.all = [];
  globalThis.EventSource = FakeES;
  calls = [];
  listing = [];
  globalThis.fetch = vi.fn(async (url, opt = {}) => {
    calls.push([(opt.method || "GET").toUpperCase(), String(url), opt.body ? JSON.parse(opt.body) : null]);
    return { ok: true, status: 200, json: async () => ({ items: listing }) };
  });
});
afterEach(() => {
  if (root) act(() => root.unmount());
  el?.remove();
  root = el = null;
  resetPush();
  globalThis.EventSource = realES;
  globalThis.fetch = realFetch;
  vi.useRealTimers();
});

const flush = () => act(async () => { for (let i = 0; i < 5; i++) await Promise.resolve(); });

test("纯逻辑：本人不算、按段分组去重、提示文字", () => {
  const items = [
    { section: "s1", display_name: "顾问甲", mine: false },
    { section: "s1", display_name: "顾问甲", mine: false },
    { section: "s1", display_name: "我", mine: true },
    { section: "s2", display_name: "顾问乙", mine: false },
  ];
  expect(othersBySection(items)).toEqual({ s1: ["顾问甲"], s2: ["顾问乙"] });
  expect(othersBySection(null)).toEqual({});
  expect(presenceLabel([])).toBe("");
  expect(presenceLabel(["顾问甲"])).toBe("顾问甲正在编辑");
  expect(presenceLabel(["顾问甲", "顾问乙"])).toBe("顾问甲、顾问乙正在编辑");
  expect(presenceLabel(["甲", "乙", "丙"])).toBe("甲、乙等 3 人正在编辑");
  expect(presencePath("BANK-A", "deliverable", "D3", "s1")).toBe("/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=s1");
});

let hook;
function Probe() { hook = usePresence("BANK-A", "deliverable", "D3"); return <span>{hook.label("s1")}</span>; }

async function mount() {
  el = document.createElement("div");
  document.body.appendChild(el);
  root = createRoot(el);
  act(() => root.render(<Probe />));
  await flush();
}

test("挂载取列表；推送 presence 变化后重取并显示别人", async () => {
  await mount();
  expect(calls[0][0]).toBe("GET");
  expect(calls[0][1]).toContain("/api/projects/BANK-A/presence?kind=deliverable&obj=D3");
  listing = [{ section: "s1", display_name: "顾问乙", mine: false }];
  FakeES.all[0].emit("changed", { tables: ["presence"] });
  await flush();
  expect(el.textContent).toBe("顾问乙正在编辑");
  const n = calls.length;
  FakeES.all[0].emit("changed", { tables: ["jobs"] });   // 别的表变了不重取
  await flush();
  expect(calls.length).toBe(n);
});

test("enter 登记、心跳续期、leave 释放；卸载时释放仍持有的段", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  await mount();
  act(() => { hook.enter("s1"); hook.enter("s1"); hook.enter("s2"); });
  await flush();
  const posts = () => calls.filter((c) => c[0] === "POST");
  expect(posts().map((c) => c[2].section)).toEqual(["s1", "s2"]);   // 重复 enter 不重复登记
  expect(posts()[0][2]).toEqual({ kind: "deliverable", obj: "D3", section: "s1" });
  act(() => vi.advanceTimersByTime(HEARTBEAT_MS));
  await flush();
  expect(posts()).toHaveLength(4);
  act(() => hook.leave("s1"));
  await flush();
  const dels = () => calls.filter((c) => c[0] === "DELETE").map((c) => c[1]);
  expect(dels()).toEqual(["/api/projects/BANK-A/presence?kind=deliverable&obj=D3&section=s1"]);
  act(() => vi.advanceTimersByTime(HEARTBEAT_MS));
  await flush();
  expect(posts().slice(4).map((c) => c[2].section)).toEqual(["s2"]);   // 离开的段不再续期
  act(() => root.unmount());
  root = null;
  await flush();
  expect(dels()).toHaveLength(2);
  expect(dels()[1]).toContain("section=s2");
});
