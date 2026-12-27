// 六期 #2036 v10 对齐（健康总览、投料箱）：页签“总览”“月度计划”；总览区块 30 天趋势 / 四态 · 域 × 层 / 各域可写率 / 逐产品可写率；
// 待办动作按钮 认可 / 定义 / 拍板；投料箱没有投料时进展汇总环也在。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_admin"] } }),
}));

const { default: KbHealth } = await import("./KbHealth.jsx");
const { default: KbIntake } = await import("./KbIntake.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent.trim());

const OVERVIEW = { rules_version: "r2", updated_at: "每日 06:00",
  filters: { industries: ["银行"], regions: ["中国大陆"], products: ["SOC"], default: { product: "SOC", industry: "银行", region: "中国大陆" } },
  applied: { industry: "银行", region: "中国大陆", product: "全部" },
  combo: { product: "SOC", industry: "银行", region: "中国大陆", is_default: true },
  writable_rate: 62, defined_rate: 74, banners: [],
  trend: { points: [{ date: "2026-12-05", rate: 60, rules_version: "r2" }, { date: "2026-12-06", rate: 62, rules_version: "r2" }], eta: null, target: 70 },
  domains: [{ key: "GOV", name: "治理与战略" }, { key: "MON", name: "安全监测与运营" }],
  cells: [{ product: "SOC", rate: 75, domains: { GOV: { writable: 1, blocked: 1, reasons: { missing: 2 } }, MON: { writable: 3 } },
    domain_rates: { GOV: 50, MON: 100 } }] };

test("health：页签“总览”“月度计划”，h3 四块，认可 / 定义 / 拍板三个动作按钮", async () => {
  Object.assign(stub, { myTasks: () => Promise.resolve({ tasks: [] }), kbHealthOverview: () => Promise.resolve(OVERVIEW),
    kbTrialCalibration: () => Promise.resolve(null), kbGapBoard: () => Promise.resolve({ flow: {}, rows: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  expect(texts(c, "[role=tab]")).toEqual(["总览", "月度计划"]);
  const h3 = texts(c, "h3");
  for (const t of ["30 天趋势", "四态 · 域 × 层", "各域可写率", "逐产品可写率"]) expect(h3).toContain(t);
  const btn = texts(c, "button, a[href]");
  for (const t of ["认可", "定义", "拍板"]) expect(btn).toContain(t);
  const href = (t) => [...c.querySelectorAll("a[href]")].find((a) => a.textContent.trim() === t).getAttribute("href");
  expect(href("认可")).toContain("/kb/gaps");
  expect(href("定义")).toContain("/kb/gaps");
  expect(href("拍板")).toBe("/my-tasks");
});

test("health：趋势点不足时 30 天趋势区块仍在，写空态", async () => {
  Object.assign(stub, { myTasks: () => Promise.resolve({ tasks: [] }),
    kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, trend: { points: [], eta: null, target: 70 } }),
    kbTrialCalibration: () => Promise.resolve(null), kbGapBoard: () => Promise.resolve({ flow: {}, rows: [] }) });
  const c = await render(<KbHealth />, "/kb/health");
  expect(texts(c, "h3")).toContain("30 天趋势");
  expect(c.textContent).toContain("待后端补字段");
});

test("intake：没有投料时进展汇总环（svg role=img）仍在，中心 0", async () => {
  Object.assign(stub, { kbWanted: async () => [], kbRouted: async () => [], kbUploads: async () => [], myTasks: async () => ({ tasks: [] }) });
  const c = await render(<KbIntake />, "/kb/intake");
  const svg = c.querySelector('[aria-label="进展汇总"] svg[role="img"]');
  expect(svg).not.toBeNull();
  expect(svg.querySelector("text").textContent).toBe("0");
});
