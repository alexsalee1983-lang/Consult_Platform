// issue 2401（总成 v3.5 6.9 知识全景验收用例）：AC-kpano 逐条对照。已有测试的条目在这里补齐尚未断言的分支：
// 02 两阶段、03 出错重试 → KbPanorama.test.jsx、kbF10Ac1835.test.jsx；04 空态（全景页、看示例）→ kbF10Ac1835 / kbF10Ac1837；
// 06 下钻真链接、07 对照某日、08 看缺口、11 批量条 → KbPanorama.test.jsx；10 能力视角 → kbViewsO8O9.test.jsx；12 状态环 → KbPanorama.test.jsx。
// 本文件补：04 下钻处空态（域无控制项、本域无条目、控制项无条目）、06 页顶回跳、07 as_of 进地址后刷新同一状态、
// 08 每格出口文案按角色、10 统一本体不出能力视角块、12 多产品时状态环 = 健康总览本域各产品合计（同一对账）。
// 02 / 03 / 11 再各测一条边界（02 出错前不出矩阵、03 重试仍失败照旧提示、11 退回理由只有空格不能提交）。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";
import { domainChapters } from "../kbPanorama.js";

const stub = {};
let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; for (const k in stub) delete stub[k]; roles = ["consultant"]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const render = async (url) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
  await tick();
  return el;
};
const NO_BAD = /undefined|NaN|null/;
const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const PANO = (extra = {}) => ({
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [{ key: "MON", name: "安全监测与运营", controls: 1, checkpoints: 1, in_view: null, new_30d: 2,
    cells: { 依据: 2, 方法: 1, 实践: 0, 样例: 0, 行业参考: 0 } }],
  totals: { items: 3, controls: 1, checkpoints: 1, mounted_rate: 80, new_30d: 2, levels: {} },
  coverage: [], types: [], growth: [], reuse: { top: [], zero: 0 },
  options: { products: [{ code: "SOC", name: "SOC 评估" }], industries: [], regions: {} }, ...extra,
});
const CTRL = { id: "SOC.MET.05", name: "告警分级与研判", products: ["SOC"], checkpoints: 1, citations: 0,
  clauses: { MLPS: [], ISO: [], CSF: [] }, cells: { 依据: 0, 方法: 0, 实践: 0, 样例: 0, 行业参考: 0 }, state: "不能写" };
const DOM = (controls) => ({ key: "MON", name: "安全监测与运营", items: 0, checkpoints: 1, products: ["SOC"], controls });
const base = (extra = {}) => Object.assign(stub, {
  myTasks: () => Promise.resolve({ tasks: [] }),
  kbPanorama: vi.fn(() => Promise.resolve(PANO())),
  kbItemList: () => Promise.resolve([]),
  kbHealthOverview: () => Promise.resolve({ cells: [] }),
  kbGapBoard: () => Promise.resolve({ rows: [] }),
  ...extra,
});

test("AC-kpano-02：全景数据未到时标题与待你处理先出、图表处只出加载提示，不出矩阵", async () => {
  base({ kbPanorama: () => new Promise(() => {}) });
  const c = await render("/kb/panorama");
  expect(c.textContent).toContain("知识全景");
  expect(c.querySelector("section[aria-label='待你处理']")).not.toBeNull();
  expect(c.textContent).toContain("加载中");
  expect(c.querySelector("table[aria-label='知识全景矩阵']")).toBeNull();
});

test("AC-kpano-03：重试仍失败时照旧写“这部分没取到 · 重试”，待你处理不受影响", async () => {
  base({ kbPanorama: vi.fn(() => Promise.reject(new Error("HTTP 500"))) });
  const c = await render("/kb/panorama");
  expect(c.textContent).toContain("知识全景：这部分没取到");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent.trim() === "重试").click(); });
  await tick();
  expect(stub.kbPanorama).toHaveBeenCalledTimes(2);
  expect(c.textContent).toContain("知识全景：这部分没取到");
  expect(c.querySelector("section[aria-label='待你处理']")).not.toBeNull();
});

test("AC-kpano-04：下钻处空态——域无控制项或本域无条目都写“本域控制项下还没有条目”", async () => {
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([])) });
  let c = await render("/kb/panorama?domain=MON");
  expect(c.textContent).toContain("本域控制项下还没有条目");
  expect(c.textContent).not.toMatch(NO_BAD);
  act(() => root.unmount()); el.remove();
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])) });
  c = await render("/kb/panorama?domain=MON");
  expect(c.textContent).toContain("本域控制项下还没有条目");
  expect(c.textContent).toContain("本域还没有定义章节需求");
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-kpano-04：控制项还没有挂条目——写“该控制项还没有挂条目”，不出 undefined / NaN / null", async () => {
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])),
    kbPanoramaControl: () => Promise.resolve({ id: "SOC.MET.05", name: "告警分级与研判", domain: "MON", total: 0, checkpoints: [], items: [] }) });
  const c = await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  expect(c.textContent).toContain("该控制项还没有挂条目");
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-kpano-06：领域页、控制项页页顶有回跳真链接（回到知识全景 / 本域）", async () => {
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])),
    kbPanoramaControl: () => Promise.resolve({ id: "SOC.MET.05", name: "告警分级与研判", domain: "MON", total: 0, checkpoints: [], items: [] }) });
  const c = await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  const nav = c.querySelector("nav[aria-label='下钻路径']");
  const links = [...nav.querySelectorAll("a")];
  const top = links.find((a) => a.textContent === "知识全景");
  const dom = links.find((a) => a.textContent === "安全监测与运营");
  expect(top.getAttribute("href")).not.toMatch(/domain=|control=/);                     // 回全景
  expect(dom.getAttribute("href")).toMatch(/domain=MON/);                               // 回本域
  expect(dom.getAttribute("href")).not.toMatch(/control=/);
});

test("AC-kpano-07：地址里带 as_of 打开（刷新 / 复制链接）——取数带同一 as_of", async () => {
  base();
  await render("/kb/panorama?mode=asof&as_of=2026-12-01");
  expect(stub.kbPanorama).toHaveBeenCalled();
  expect(JSON.stringify(stub.kbPanorama.mock.calls.at(-1))).toContain("2026-12-01");
});

test("AC-kpano-08：每格出口——顾问到健康总览同格，知识侧到缺口与补齐", async () => {
  base();
  let c = await render("/kb/panorama");
  let gap = [...c.querySelectorAll("a")].filter((a) => a.textContent.includes("看缺口"));
  expect(gap.length).toBeGreaterThan(0);
  expect(gap.every((a) => /health/.test(a.getAttribute("href")))).toBe(true);
  act(() => root.unmount()); el.remove();
  roles = ["knowledge_admin"];
  base();
  c = await render("/kb/panorama");
  gap = [...c.querySelectorAll("a")].filter((a) => a.textContent.includes("看缺口"));
  expect(gap.length).toBeGreaterThan(0);
  expect(gap.every((a) => /gaps/.test(a.getAttribute("href")))).toBe(true);
});

test("AC-kpano-10：统一本体视图不出能力视角块（后端不给 capabilities）", async () => {
  base();
  const c = await render("/kb/panorama");
  expect(c.querySelector("section[aria-label='能力视角']")).toBeNull();
});

test("AC-kpano-11：退回理由只填空格不能提交；顾问在控制项页看不到全选框", async () => {
  const ctl = { id: "SOC.MET.05", name: "告警分级与研判", domain: "MON", total: 1, checkpoints: [],
    items: [{ doc_id: "KB-000001", title: "虚拟告警分级锚定", layer: "方法", level: "公司实践", version: 1, review_date: null, citations: 0 }] };
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])), kbPanoramaControl: () => Promise.resolve(ctl) });
  let c = await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  expect(c.querySelector("input[aria-label='全选条目']")).toBeNull();
  act(() => root.unmount()); el.remove();
  roles = ["knowledge_admin"];
  const calls = [];
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])), kbPanoramaControl: () => Promise.resolve(ctl),
    kbItemsBatch: (ids, action, extra) => { calls.push({ ids, action, ...extra }); return Promise.resolve({ done: ids, skipped: [] }); } });
  c = await render("/kb/panorama?domain=MON&control=SOC.MET.05");
  await act(async () => { c.querySelector("input[aria-label='选择条目 KB-000001']").click(); });
  await act(async () => { [...c.querySelectorAll("[aria-label='批量操作'] button")].find((b) => b.textContent === "退回").click(); });
  const inp = c.querySelector("[aria-label='批量退回'] input[aria-label='一句理由']");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(inp, "   ");
    inp.dispatchEvent(new Event("input", { bubbles: true }));
  });
  const go = [...c.querySelectorAll("[aria-label='批量退回'] button")].find((b) => b.textContent === "退回");
  expect(go.disabled).toBe(true);
  expect(calls).toEqual([]);
});

test("AC-kpano-12：多产品时领域页状态环 = 健康总览本域各产品可写 / 勉强 / 不能写合计（取同一对账）", async () => {
  const ov = { cells: [
    { product: "SOC", domains: { MON: { writable: 3, weak: 1, blocked: 2 }, GOV: { writable: 9 } } },
    { product: "IRE", domains: { MON: { writable: 2, weak: 0, blocked: 1 } } },
    { product: "DSA", domains: {} }] };
  const hq = [];
  base({ kbPanoramaDomain: () => Promise.resolve(DOM([CTRL])), kbHealthOverview: (q) => { hq.push(q); return Promise.resolve(ov); } });
  const c = await render("/kb/panorama?domain=MON");
  expect(hq.length).toBe(1);   // 只取一次对账
  expect(domainChapters(ov, "MON")).toEqual({ writable: 5, weak: 1, blocked: 3 });
  const ring = c.querySelector("[aria-label='本域章节状态']");
  expect(ring.querySelector("svg text").textContent).toBe("5/9");
  expect(ring.textContent).toContain("可写 5");
  expect(ring.textContent).toContain("勉强 1");
  expect(ring.textContent).toContain("不能写 3");
});
