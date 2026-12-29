// 六期 issue 2406：总成 6.9 知识动作表（AC-kact）里“不写”的期望补断言。
// 已有用例覆盖跳转与显示（见 KbPanorama.test.jsx、kbIntakeSimple.test.jsx、KbProduct.test.jsx），
// 这里用记录全部接口调用的打桩，断言点完只调用读取类接口、不发任何修改请求。只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const called = [];
const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (...a) => { called.push(k); return stub[k] ? stub[k](...a) : new Promise(() => {}); } }),
}));
let roles = ["consultant"];
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => ({ status: "ok", user: { username: "u1", roles } }) }));
const { default: KbPanorama } = await import("./KbPanorama.jsx");
const { default: KbIntake } = await import("./KbIntake.jsx");

// 读取类接口（全是 GET）；出现别的名字即视为写
const READS = new Set(["myTasks", "kbPanorama", "kbPanoramaDomain", "kbPanoramaControl", "kbItem", "kbVersion",
  "kbItemRelations", "kbHealthOverview", "kbProduct", "kbUploads", "kbWanted", "kbGapBoard", "projects", "kbRouted", "kbItemList"]);
const writes = () => called.filter((k) => !READS.has(k));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => {
  if (root) act(() => root.unmount());
  el?.remove(); root = el = undefined; roles = ["consultant"]; called.length = 0;
  for (const k in stub) delete stub[k];
});
const render = async (node, url) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}>{node}</MemoryRouter>); });
};

test("AC-kact-13 投料箱“补这个”：预填挂载位置，?gap= 换成可读名称；不写", async () => {
  Object.assign(stub, {
    kbUploads: async () => [],
    kbWanted: async () => [{ id: 3, label: "SOC · SOC.MET.05-b", need: "方法", demand: 2 },
      { id: 4, label: "IRE · IRE.RSK.02-a", need: "实践", demand: 1 }],
  });
  await render(<KbIntake />, "/kb/intake?gap=4");
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("IRE · IRE.RSK.02-a");
  const pick = [...el.querySelectorAll('[aria-label="现在最缺"] button')].find((b) => b.textContent === "补这个");
  await act(async () => { pick.click(); });
  expect(el.querySelector('[aria-label="补缺口"]').textContent).toContain("SOC · SOC.MET.05-b");
  expect(called).toContain("kbWanted");
  expect(writes()).toEqual([]);
});

test("AC-kact-14 知识全景条目行：点条目一跳进条目详情；不写", async () => {
  Object.assign(stub, {
    myTasks: async () => ({ tasks: [] }),
    kbPanorama: async () => ({ view: "ontology", layers: ["依据", "方法", "实践", "样例", "行业参考"], domains: [],
      totals: { items: 1, controls: 1, checkpoints: 1, mounted_rate: 100, new_30d: 0, levels: {} }, coverage: [], types: [],
      growth: [], reuse: { top: [], zero: 0 }, options: { products: [], industries: [], regions: {} } }),
    kbPanoramaDomain: async () => ({ key: "MON", name: "安全监测与运营", items: 1, checkpoints: 1, products: ["SOC"],
      controls: [{ id: "SOC.MET.05", name: "告警分级与研判", products: ["SOC"], checkpoints: 1, citations: 0, clauses: {},
        cells: { 依据: 0, 方法: 1, 实践: 0, 样例: 0, 行业参考: 0 }, state: "勉强" }] }),
    kbPanoramaControl: async () => ({ id: "SOC.MET.05", name: "告警分级与研判", domain: "MON", total: 1, checkpoints: [],
      items: [{ doc_id: "KB-000001", title: "虚拟告警分级锚定", layer: "方法", level: "公司实践", version: 3, review_date: "2027-06-01", citations: 0 }] }),
    kbItem: async (doc) => ({ doc_id: doc, title: "虚拟告警分级锚定", layer: "L3", domain: "OPS", product: "SOC", products: ["SOC"],
      doc_type: "MTD", stage: "通用", control_ids: ["SOC.MET.05"], retired: false, current: { id: 41, version: 3, review_date: "2027-06-01" } }),
    kbVersion: async () => ({ id: 41, title: "虚拟告警分级锚定", summary: "虚拟摘要。", body: "虚拟正文。", ref_document: "虚拟标准" }),
    kbItemRelations: async () => ({ doc_id: "KB-000001", relations: [], hidden: 0 }),
  });
  await render(<KbPanorama />, "/kb/panorama?domain=MON&control=SOC.MET.05");
  const item = [...el.querySelectorAll("tbody a")].find((a) => a.textContent === "KB-000001");
  await act(async () => { item.click(); });
  expect(el.querySelector("[aria-label='条目详情']").textContent).toContain("虚拟正文");
  expect(writes()).toEqual([]);
});

test("AC-kact-19 产品页“待审基线候选 N”：知识管理员看到并链到版本与审批；不写", async () => {
  roles = ["knowledge_admin"];
  Object.assign(stub, {
    myTasks: async () => ({ tasks: [] }),
    kbPanorama: async () => ({ options: { products: [{ code: "SOC", name: "SOC 运营体系设计" }] } }),
    kbProduct: async () => ({ code: "SOC", name: "SOC 运营体系设计", coverage: { rate: 76, covered: 19, total: 25 },
      baseline: { version: "v0", expert_review: "pending" }, in_use: 1, candidates: 2,
      tabs: { scope: [], roles: [], questions: [], observe: [], docs: [], outputs: [] }, samples: [] }),
  });
  await render(<KbPanorama />, "/kb/panorama?view=product&product=SOC&page=product");
  expect(el.textContent).toContain("待审基线候选 2");
  const a = [...el.querySelectorAll("a")].find((x) => x.textContent.includes("版本与审批"));
  expect(a.getAttribute("href")).toBe("/settings/rules?tab=ver");
  expect(called).toContain("kbProduct");
  expect(writes()).toEqual([]);
});
