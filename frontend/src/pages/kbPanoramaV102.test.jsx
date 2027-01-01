// 六期 #2562（总成 v3.7 6.1、附录 H.1 第一行；演示 60-v10.2 kpano）：知识全景按 v10.2 改版。接口打桩，只用虚拟数据
// 五格关键数进状态行；删条目表上方四个通用按钮；能力矩阵只在“按产品”视角出；对照某日显示 ±增减（单色）；
// 保留反查与“统一本体 | 按产品”；引用卡加被引前 3、零引用 N → 归档候选（知识管理员可点进我的任务，其他角色只读）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
const calls = [];
let withDelta = false;
const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const dom = (key, name, n, extra = {}) => ({ key, name, controls: 3, checkpoints: 9, in_view: null, new_30d: n,
  cells: { 依据: n * 4, 方法: n, 实践: 0, 样例: 0, 行业参考: 1 }, ...extra });
const PANO = (q) => {
  const asof = q.includes("as_of=");
  return {
    view: q.includes("view=product") ? "product" : "ontology", product: q.includes("product=SOC") ? "SOC" : null,
    as_of: asof ? "2026-12-01" : null, layers: LAYERS,
    domains: asof
      ? [dom("GOV", "治理与战略", 1, withDelta ? { delta: { 依据: 9, 方法: 0, 实践: 0, 样例: 0, 行业参考: 0 } } : {}), dom("MON", "安全监测与运营", 5)]
      : [dom("GOV", "治理与战略", 2), dom("MON", "安全监测与运营", 5)],
    totals: { items: 30, pending: 1, controls: 6, checkpoints: 18, mounted_rate: 87, new_30d: 7, levels: { S1: 60, S2: 40 }, unmounted: 4 },
    coverage: [{ key: "MLPS", label: "等保 2.0", rate: 92, controls: 5, clauses: 40 }],
    reuse: { top: [
      { doc_id: "KB-000009", title: "虚拟告警分级模板", citations: 37, last_cited: "2026-12-07" },
      { doc_id: "KB-000010", title: "虚拟值班表", citations: 20, last_cited: "2026-12-06" },
      { doc_id: "KB-000011", title: "虚拟复盘模板", citations: 8, last_cited: "2026-12-05" },
      { doc_id: "KB-000012", title: "虚拟四号", citations: 2, last_cited: "2026-12-01" }], zero: 3,
    cited_30d: 1284, reuse_rate: 63, top10_share: 48 },
    capabilities: [{ key: "CAP-1", name: "虚拟能力项", ref: "", controls: ["SOC.MET.05"], cells: { 依据: 1 } }],
    options: { products: [{ code: "SOC", name: "SOC 评估" }, { code: "IRE", name: "IRE 事件响应" }], industries: [], regions: {} },
  };
};
const ITEMS = [
  { doc_id: "KB-000001", title: "虚拟一", domain: "GOV", layer: "依据", current: { id: 1 }, state: "现行" },
  { doc_id: "KB-000002", title: "虚拟二", domain: "GOV", layer: "方法", current: null },
  { doc_id: "KB-000003", title: "虚拟三", domain: "MON", layer: "行业参考", current: { id: 3 } },
];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    kbPanorama: async (q) => { calls.push(q); return PANO(q); },
    kbItemList: async () => ITEMS,
    myTasks: async () => ({ tasks: [] }),
  },
}));
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; roles = ["consultant"]; calls.length = 0; withDelta = false; });
const render = async (url = "/kb/panorama") => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><KbPanorama /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
};
const click = async (b) => { await act(async () => { b.click(); }); await act(async () => { await new Promise((r) => setTimeout(r, 0)); }); };
const cellsOf = (name) => {
  const row = [...el.querySelectorAll("table[aria-label='知识全景矩阵'] tbody tr")].find((r) => r.textContent.includes(name));
  return [...row.querySelectorAll("td.hm-c b")].map((b) => b.textContent);
};

test("H.1：五格关键数收进状态行（时点 · 条目 · 行业参考 · 待认可），不再画关键数卡", async () => {
  roles = ["knowledge_admin"];
  await render();
  const st = el.querySelector("[aria-label='状态行']");
  expect(st).not.toBeNull();
  for (const x of ["现状", "条目 30", "行业参考 2", "待认可 1（已发布，计勉强）", "控制项 · 检查点 6 · 18", "已挂到本体 87%", "未挂 4", "近 30 天新增 +7", "S1 60%"]) {
    expect(st.textContent).toContain(x);
  }
  expect(el.querySelector(".kpis")).toBeNull();
});

test("H.1：条目表上方四个通用按钮（认可、抽检、裁决、补这个）删去", async () => {
  roles = ["knowledge_admin", "business_lead"];
  await render();
  expect(el.querySelector("[aria-label='知识动作']")).toBeNull();
  const list = el.querySelector("[aria-label='条目列表区']");
  for (const x of ["认可", "抽检", "裁决", "补这个"]) {
    expect([...list.querySelectorAll("a,button")].some((b) => b.textContent.trim() === x)).toBe(false);
  }
});

test("H.1：能力矩阵只在“按产品”视角出，统一本体视角即使接口带 capabilities 也不出", async () => {
  await render();
  expect(el.querySelector("section[aria-label='能力视角']")).toBeNull();
  el.remove(); act(() => root.unmount()); root = undefined;
  await render("/kb/panorama?view=product&product=SOC");
  expect(el.querySelector("section[aria-label='能力视角']")).not.toBeNull();
});

test("AC-v102-01 AC-v102-02 H.1：保留反查与“统一本体 | 按产品”；选按产品出产品选择并取该产品数", async () => {
  await render();
  expect(el.querySelector("input[aria-label='反查']")).not.toBeNull();
  const seg = el.querySelector(".u-seg[aria-label='视图']");
  expect([...seg.querySelectorAll("button")].map((b) => b.textContent.trim()).join("|")).toBe("统一本体|按产品");
  expect(el.querySelector("select[aria-label='产品']")).toBeNull();
  await click([...seg.querySelectorAll("button")].find((b) => b.textContent.includes("按产品")));
  expect(calls.at(-1)).toBe("view=product&product=SOC");
  const sel = el.querySelector("select[aria-label='产品']");
  expect([...sel.options].map((o) => o.value)).toEqual(["SOC", "IRE"]);
  expect(sel.value).toBe("SOC");
});

test("AC-v102-02 H.1：对照某日格子显示与该日相比的 ±增减（现状 − 对照日），单色深浅按幅度", async () => {
  await render("/kb/panorama?mode=asof&as_of=2026-12-01");
  expect(calls).toContain("view=ontology");   // 取现状作差（后端 delta 未上线前）
  expect(calls.at(-1)).toBe("view=ontology&as_of=2026-12-01");
  expect(cellsOf("治理与战略")).toEqual(["+4", "+1", "±0", "±0", "±0"]);
  expect(cellsOf("安全监测与运营")).toEqual(["±0", "±0", "±0", "±0", "±0"]);
  const sec = el.querySelector("table[aria-label='知识全景矩阵']").closest("section");
  expect(sec.textContent).toContain("与 2026-12-01 相比的增减");
  expect(sec.innerHTML).not.toMatch(/--red|--green|c-r|c-g/);   // 单色，不用红绿
});

test("H.2 接口位：后端给了 delta 时直接用", async () => {
  withDelta = true;
  await render("/kb/panorama?mode=asof&as_of=2026-12-01");
  expect(cellsOf("治理与战略")[0]).toBe("+9");
});

test("AC-v102-04 H.1：引用卡加被引前 3 与零引用 N → 归档候选；知识管理员可点进我的任务，顾问只读", async () => {
  roles = ["knowledge_admin"];
  await render();
  let r = el.querySelector("[aria-label='引用 · 复用']");
  const top3 = r.querySelector("[aria-label='被引前 3']");
  expect(top3.textContent).toContain("KB-000009 37 · KB-000010 20 · KB-000011 8");
  expect(top3.textContent).not.toContain("KB-000012");
  const a = [...r.querySelectorAll("a")].find((x) => x.textContent.includes("3 条 → 归档候选"));
  expect(a.getAttribute("href")).toBe("/my-tasks");
  act(() => root.unmount()); el.remove(); root = undefined;
  roles = ["consultant"];
  await render();
  r = el.querySelector("[aria-label='引用 · 复用']");
  expect(r.textContent).toContain("3 条 → 归档候选");
  expect([...r.querySelectorAll("a")].some((x) => x.textContent.includes("归档候选"))).toBe(false);
});
