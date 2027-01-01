// #2566（总成 v3.7 6.1、6.10、附录 H；演示 v10.2 kpano）：知识全景 v10.2 版面与动作——AC-v102-kpano-*。
// 版面自动对比（H.3 第 1 条）：面板顺序、栅格比例 c-2-1、表格列、切换项；接口按附录 H.2 字段打桩，只用虚拟数据
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["knowledge_admin"];
const itemCalls = [];
const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const dom = (key, name, n, delta) => ({ key, name, controls: 3, checkpoints: 9, in_view: null, new_30d: n,
  cells: { 依据: n * 4, 方法: n, 实践: 0, 样例: 0, 行业参考: 1 }, ...(delta ? { delta } : {}) });
const PANO = (asOf) => ({
  view: "ontology", product: null, as_of: asOf || null, layers: LAYERS,
  domains: [dom("GOV", "治理与战略", 2, asOf && { 依据: 3, 方法: -1, 实践: 0, 样例: 0, 行业参考: 0 }),
    dom("MON", "安全监测与运营", 5, asOf && { 依据: 6, 方法: 2, 实践: 0, 样例: 1, 行业参考: 0 })],
  totals: { items: 30, controls: 6, checkpoints: 18, mounted_rate: 87, new_30d: 7, unmounted: 4, levels: { S1: 60, S2: 40 } },
  coverage: [{ key: "MLPS", label: "等保 2.0", rate: 92, controls: 5, clauses: 40 }],
  types: [], growth: [],
  reuse: { cited_30d: 1284, reuse_rate: 63, top10_share: 48, zero: 2, top: [
    { doc_id: "KB-001842", title: "虚拟甲", citations: 312 }, { doc_id: "KB-002317", title: "虚拟乙", citations: 204 },
    { doc_id: "KB-004490", title: "虚拟丙", citations: 150 }, { doc_id: "KB-000001", title: "虚拟丁", citations: 9 }] },
  capabilities: [{ key: "CAP-1", name: "虚拟能力项", ref: "", controls: ["SOC.MET.05"], cells: { 依据: 1, 方法: 0, 实践: 0, 样例: 0, 行业参考: 0 } }],
  options: { products: [{ code: "SOC", name: "SOC 运营体系设计" }, { code: "IRE", name: "IRE 事件响应" }], industries: [], regions: {} },
});
const ITEMS = Array.from({ length: 120 }, (_, i) => ({ doc_id: `KB-${String(i + 1).padStart(6, "0")}`, title: `虚拟条目 ${i + 1}`, layer: "方法",
  domain: "MON", current: { id: i + 1, version: 1 }, retired: false, citations: 0 }));
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    kbPanorama: async (qs) => PANO(new URLSearchParams(qs).get("as_of")),
    kbItemList: async (q = {}) => {
      itemCalls.push(q);
      if (q.status === "pending") return { items: [], offset: 0, total: 5 };
      const rows = ITEMS.filter((x) => !q.q || x.title.includes(q.q));
      return { items: rows.slice(q.offset, q.offset + q.limit), offset: q.offset, total: rows.length };
    },
    kbGapBoard: async () => ({ rows: [] }),
    kbHealthOverview: async () => ({ cells: [] }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; roles = ["knowledge_admin"]; itemCalls.length = 0; });
const render = async (url = "/kb/panorama") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
  await act(async () => {});
};
const segs = () => [...el.querySelectorAll(".u-seg")].map((g) => [...g.querySelectorAll("button")].map((b) => b.textContent.trim()).join("|"));
const btn = (t) => [...el.querySelectorAll("button")].find((b) => b.textContent.trim() === t);

test("AC-v102-kpano-01 版面：状态行 → 进展汇总 · 只读（热力图 | 三卡，c-2-1）→ 工作区条目表；五格关键数卡不再单画", async () => {
  await render();
  const st = el.querySelector("[aria-label='状态行']").textContent;
  for (const x of ["时点", "条目 30", "行业参考 2", "待认可 5（已发布，计勉强）", "未挂 4"]) expect(st).toContain(x);
  expect(el.querySelector(".kpis")).toBeNull();
  const caps = [...el.querySelectorAll(".cap")].map((x) => x.textContent);
  expect(caps.indexOf("进展汇总 · 只读")).toBeLessThan(caps.indexOf("工作区"));
  const pair = el.querySelector("[data-testid='pano-summary']");
  expect(pair.className).toBe("ch-pair c-2-1");
  expect([...pair.querySelectorAll("h3")].map((x) => x.textContent)).toEqual(["12 域 × 4 层", "标准映射", "引用与复用", "行业参考"]);
  expect([...el.querySelectorAll("table[aria-label='条目列表'] th")].map((x) => x.textContent).slice(-7))
    .toEqual(["条目", "标题", "域", "层", "来源", "被引用", "状态"]);
  expect(segs()).toEqual(expect.arrayContaining(["统一本体|按产品", "现状|对照某日"]));
  expect(el.querySelector("input[aria-label='反查']")).not.toBeNull();
  for (const x of ["认可", "抽检", "裁决", "补这个"]) expect(btn(x)).toBeUndefined();
});

test("AC-v102-kpano-02 能力矩阵只在“按产品”视角出；按产品时出产品选择", async () => {
  await render();
  expect(el.querySelector("section[aria-label='能力视角']")).toBeNull();
  expect(el.querySelector("select[aria-label='产品']")).toBeNull();
  await act(async () => { btn("按产品").click(); });
  await act(async () => {});
  expect(el.querySelector("select[aria-label='产品']").value).toBe("SOC");
  expect(el.querySelector("section[aria-label='能力视角']")).not.toBeNull();
});

test("AC-v102-kpano-03 对照某日：格子显示 ±增减（单色），不显示那天的绝对数", async () => {
  await render("/kb/panorama?mode=asof&as_of=2026-12-01");
  const t = el.querySelector("table[aria-label='知识全景矩阵']");
  const gov = [...t.querySelectorAll("tbody tr")][0];
  expect([...gov.querySelectorAll("td.hm-c b")].map((b) => b.textContent)).toEqual(["+3", "−1", "±0", "±0", "±0"]);
  expect(el.textContent).toContain("与 2026-12-01 相比 ±增减");
  expect(t.innerHTML).not.toMatch(/--ok|--crim|--red|--green/);
});

test("AC-v102-kpano-04 引用卡：被引前 3（编号 + 次数）；零引用 → 归档候选，知识管理员可点、顾问只读", async () => {
  await render();
  const r = el.querySelector("[aria-label='引用 · 复用']");
  expect(r.querySelector("[aria-label='引用前 3']").textContent).toBe("KB-001842 312 · KB-002317 204 · KB-004490 150");
  expect(r.querySelector("[aria-label='零引用'] a").getAttribute("href")).toBe("/kb/gaps?kind=archive");
  act(() => root.unmount()); el.remove(); root = undefined;
  roles = ["consultant"];
  await render();
  const r2 = el.querySelector("[aria-label='引用 · 复用']");
  expect(r2.querySelector("[aria-label='零引用'] a")).toBeNull();
  expect(r2.querySelector("[aria-label='零引用']").textContent).toBe("2 条 → 归档候选");
});

test("AC-v102-kpano-05 条目表服务端分页：每页 50、按 offset 取，总数取 total（超 500 也对），搜索与筛选交服务端", async () => {
  await render("/kb/panorama?p=3");
  const page = itemCalls.find((q) => q.offset !== undefined && q.status !== "pending");
  expect(page).toMatchObject({ offset: 100, limit: 50, status: "active" });
  expect(el.querySelectorAll("table[aria-label='条目列表'] tbody tr")).toHaveLength(20);
  expect(el.querySelector("[aria-label='分页']").textContent).toContain("第 3 / 3 页 · 共 120 条（第 101–120 条）");
  itemCalls.length = 0;
  await act(async () => { [...el.querySelectorAll("[aria-label='列表筛选'] button")].find((b) => b.textContent.startsWith("行业参考")).click(); });
  await act(async () => {});
  expect(itemCalls.at(-1)).toMatchObject({ layer: "行业参考", offset: 0, limit: 50 });
  expect(itemCalls.at(-1).status).toBeUndefined();
});
