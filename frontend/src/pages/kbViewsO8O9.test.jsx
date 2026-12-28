// 六期 O8、O9（#1665，总成 v3.5 6.9 第 3、4 条）：健康总览、知识全景按能力视角展开；条目详情列条目关系。接口打桩，只用虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }) }));
const { default: KbHealth } = await import("./KbHealth.jsx");
const { default: KbPanorama } = await import("./KbPanorama.jsx");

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

const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const OVERVIEW = { rules_version: "r4", applied: { industry: "银行", region: "中国大陆", product: "SOC" },
  combo: { product: "SOC", industry: "银行", region: "中国大陆", is_default: true },
  filters: { industries: ["银行"], regions: ["中国大陆"], products: ["SOC"], default: { product: "SOC", industry: "银行", region: "中国大陆" } },
  writable_rate: 60, defined_rate: 70, banners: [], trend: { points: [], target: 70 },
  domains: [{ key: "MON", name: "安全监测与运营" }],
  cells: [{ product: "SOC", rate: 60, view_kind: "能力", domains: { MON: { writable: 1, weak: 1 } }, domain_rates: { MON: 50 } }],
  views: [{ product: "SOC", view_kind: "能力", nodes: [
    { key: "CAP.BUS.02", name: "治理、指标与管理汇报", ref: "Business 4", counts: { writable: 1, weak: 1, blocked: 0, reasons: { stale: 1 } } },
    { key: "CAP.X.01", name: "虚拟公司自设能力", ref: "", counts: { undefined: 1 } }] }] };

test("O8 健康总览：能力视角产品另出一行能力项热力格，格子口径同上（可写/影响章节、原因角标、未定义灰格）", async () => {
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve(OVERVIEW) });
  const c = await render(<KbHealth />, "/kb/health");
  const t = c.querySelector("table[aria-label='SOC 能力视角热力图']");
  expect(t).not.toBeNull();
  expect(c.textContent).toContain("SOC 按能力视角展开 · 2 个能力项（已定义 1 个）");
  expect(t.querySelector("[aria-label='SOC × 治理、指标与管理汇报 勉强']").textContent).toContain("1/2");
  expect(t.querySelector("[aria-label='SOC × 治理、指标与管理汇报 勉强']").textContent).toContain("过时");
  expect(t.querySelectorAll(".hc-n").length).toBe(1);
  expect(c.textContent).not.toMatch(/测评结论|认证结论/);
});

test("O8 健康总览：没有能力视角产品时不出能力视角块（降级为只看统一控制域）", async () => {
  Object.assign(stub, { kbHealthOverview: () => Promise.resolve({ ...OVERVIEW, views: undefined }) });
  const c = await render(<KbHealth />, "/kb/health");
  expect(c.querySelector("[aria-label='SOC 能力视角']")).toBeNull();
  expect(c.querySelector("table[aria-label='知识健康热力图']")).not.toBeNull();
});

const PANO = (extra = {}) => ({ view: "product", product: "SOC", view_kind: "能力", as_of: null, layers: LAYERS,
  domains: [{ key: "MON", name: "安全监测与运营", controls: 3, checkpoints: 9, in_view: 3, new_30d: 1, cells: { 依据: 2, 方法: 1, 实践: 0, 样例: 0, 行业参考: 0 } }],
  totals: { items: 3, controls: 3, checkpoints: 9, mounted_rate: 100, new_30d: 1, levels: { S1: 100 } },
  coverage: [], types: [], growth: [{ date: "2026-12-01", n: 3 }], reuse: { top: [], zero: 3 },
  options: { products: [{ code: "SOC", name: "SOC 评估" }], industries: [], regions: {} }, ...extra });

test("AC-kpano-10：O8 知识全景：产品视图选能力视角时出能力项 × 知识层矩阵，控制项可点下钻；空时给空态", async () => {
  Object.assign(stub, { kbPanorama: () => Promise.resolve(PANO({ capabilities: [
    { key: "CAP.BUS.02", name: "治理、指标与管理汇报", ref: "Business 4", controls: ["SOC.MET.01"], items: 2,
      cells: { 依据: 1, 方法: 1, 实践: 0, 样例: 0, 行业参考: 0 } }] })) });
  const c = await render(<KbPanorama />, "/kb/panorama?view=product&product=SOC");
  const t = c.querySelector("table[aria-label='能力视角矩阵']");
  expect(t.textContent).toContain("治理、指标与管理汇报");
  expect(t.textContent).toContain("Business 4");
  expect(t.querySelector("a[href*='control=SOC.MET.01']")).not.toBeNull();
  act(() => root.unmount()); el.remove();
  Object.assign(stub, { kbPanorama: () => Promise.resolve(PANO({ capabilities: [] })) });
  const d = await render(<KbPanorama />, "/kb/panorama?view=product&product=SOC");
  expect(d.textContent).toContain("该产品的能力视角还没有挂到控制项");
});

const ITEM = { doc_id: "KB-000001", title: "虚拟告警分级锚定", layer: "L3", products: ["SOC"], control_ids: ["SOC.MET.05"], retired: false, current: null };

test("O9 条目详情：列出指出去与指进来的关系，库外文号只显示文号，看不到的只计数", async () => {
  Object.assign(stub, { kbPanorama: () => Promise.resolve(PANO()), kbItem: () => Promise.resolve(ITEM),
    kbItemRelations: () => Promise.resolve({ doc_id: "KB-000001", hidden: 1, relations: [
      { relation: "佐证", direction: "out", doc_id: "KB-000002", title: "虚拟佐证样例", retired: false, ref: "" },
      { relation: "取代", direction: "out", doc_id: null, title: "", retired: false, ref: "虚拟旧文号 2017" },
      { relation: "被细化", direction: "in", doc_id: "KB-000003", title: "虚拟细化做法", retired: true, ref: "" }] }) });
  const c = await render(<KbPanorama />, "/kb/panorama?item=KB-000001");
  const box = c.querySelector("[aria-label='条目关系']");
  expect(box.textContent).toContain("佐证");
  expect(box.querySelector("a[href*='item=KB-000002']").textContent).toContain("虚拟佐证样例");
  expect(box.textContent).toContain("虚拟旧文号 2017（库外文号）");
  expect(box.textContent).toContain("被细化");
  expect(box.textContent).toContain("已下线");
  expect(box.textContent).toContain("另有 1 条关系指向你无权查看的条目");
});

test("O9 条目关系：没有关系给空态，接口失败只提示、不挡详情", async () => {
  Object.assign(stub, { kbPanorama: () => Promise.resolve(PANO()), kbItem: () => Promise.resolve(ITEM),
    kbItemRelations: () => Promise.resolve({ doc_id: "KB-000001", hidden: 0, relations: [] }) });
  const c = await render(<KbPanorama />, "/kb/panorama?item=KB-000001");
  expect(c.textContent).toContain("还没有登记与其他条目的关系");
  act(() => root.unmount()); el.remove();
  Object.assign(stub, { kbItemRelations: () => Promise.reject(new Error("网络错误")) });
  const d = await render(<KbPanorama />, "/kb/panorama?item=KB-000001");
  expect(d.textContent).toContain("条目关系暂时取不到");
  expect(d.querySelector("[aria-label='条目详情']")).not.toBeNull();
});
