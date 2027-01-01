// #2590：AC-v102-05 知识全景条目表服务端分页与地址还原（总成 F.10、6.10 条目表行）。
// 120 条已发布条目：每页 50 行，第 2 页请求 offset=50，总数取响应 total（不取前端长度）；搜索与筛选交服务端，
// 筛选、搜索、页码写进地址，搜索回第 1 页，带地址打开可还原。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const calls = [];
const item = (n) => ({ doc_id: `KB-${String(n).padStart(6, "0")}`, title: `虚拟条目 ${n}`, domain: "GOV", layer: "依据", current: { id: n }, state: "现行" });
const TOTAL = { "": 120, pending_approval: 7 };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    kbPanorama: async () => ({ view: "ontology", product: null, as_of: null, layers: ["依据"], domains: [{ key: "GOV", name: "治理与战略", controls: 1, checkpoints: 1, cells: { 依据: 120 } }],
      totals: { items: 120, pending: 7, controls: 1, checkpoints: 1, levels: {} }, coverage: [], reuse: { top: [], zero: 0 }, capabilities: [], options: { products: [], industries: [], regions: {} } }),
    kbItemList: async (a) => {
      if (!a) return [];   // 页内别处（不带参数）的整表取数，不算条目表请求
      calls.push(a);
      const total = a.q ? 12 : TOTAL[a.status || ""];
      const n = Math.max(0, Math.min(a.limit, total - a.offset));
      return { items: Array.from({ length: n }, (_, i) => item(a.offset + i + 1)), total };
    },
    myTasks: async () => ({ tasks: [] }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el, loc;
function Loc() { loc = useLocation(); return null; }
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; calls.length = 0; });
const flush = (ms = 0) => act(async () => { await new Promise((r) => setTimeout(r, ms)); });
const render = async (url = "/kb/panorama") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /><Loc /></MemoryRouter>); });
  await flush(); await flush();
};
const rows = () => el.querySelectorAll("table[aria-label='条目列表'] tbody tr");
const pager = () => el.querySelector("[aria-label='分页']");
const btn = (box, t) => [...box.querySelectorAll("button")].find((b) => b.textContent.startsWith(t));
const qp = () => Object.fromEntries(new URLSearchParams(loc.search));

test("AC-v102-05 每页 50 行，翻到第 2 页请求 offset=50，总数取响应 total，页码写进地址", async () => {
  await render();
  expect(calls[0]).toMatchObject({ limit: 50, offset: 0 });
  expect(rows().length).toBe(50);
  expect(pager().textContent).toContain("第 1 / 3 页 · 共 120");
  await act(async () => { btn(pager(), "下一页").click(); });
  await flush();
  expect(calls.at(-1)).toMatchObject({ limit: 50, offset: 50 });
  expect(rows().length).toBe(50);
  expect(rows()[0].textContent).toContain("KB-000051");
  expect(pager().textContent).toContain("第 2 / 3 页 · 共 120");
  expect(qp().p).toBe("2");
});

test("AC-v102-05 筛选芯片“待认可”交服务端、总数按筛选后算、回第 1 页；搜索交服务端并回第 1 页；都写进地址", async () => {
  await render("/kb/panorama?p=2");
  expect(calls.at(-1)).toMatchObject({ offset: 50 });
  const chips = el.querySelector("[aria-label='列表筛选']");
  await act(async () => { btn(chips, "待认可").click(); });
  await flush();
  expect(calls.at(-1)).toMatchObject({ status: "pending_approval", offset: 0 });
  expect(pager().textContent).toContain("共 7");
  expect(qp()).toEqual({ f: "wait" });
  const box = el.querySelector("input[aria-label='搜索条目']");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(box, "访问控制");
    box.dispatchEvent(new Event("input", { bubbles: true }));
  });
  await flush(300);
  expect(calls.at(-1)).toMatchObject({ q: "访问控制", status: "pending_approval", offset: 0 });
  expect(pager().textContent).toContain("共 12");
  expect(qp()).toEqual({ f: "wait", q: "访问控制" });
});

test("AC-v102-05 带地址打开可还原：筛选、搜索、页码从地址取，首个请求即带上", async () => {
  await render("/kb/panorama?q=%E8%AE%BF%E9%97%AE&p=2");
  await flush(300);
  expect(calls.at(-1)).toMatchObject({ q: "访问", offset: 50, limit: 50 });
  expect(el.querySelector("input[aria-label='搜索条目']").value).toBe("访问");
  el.remove(); act(() => root.unmount()); root = undefined; calls.length = 0;
  await render("/kb/panorama?f=wait");
  expect(calls[0]).toMatchObject({ status: "pending_approval", offset: 0 });
  expect(btn(el.querySelector("[aria-label='列表筛选']"), "待认可").getAttribute("aria-pressed")).toBe("true");
});
