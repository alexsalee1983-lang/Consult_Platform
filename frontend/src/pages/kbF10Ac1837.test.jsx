// issue 1837（接 issue 1835，总成附录 F.10 续第三批续单）：条目详情字段（AC-kpano-09）、知识全景 / 健康总览首次进入“看示例（BANK-A）”
// （AC-kpano-04、F.2）、到期异常复核作者不能自审（AC-fresh-05）。接口打桩，只用虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["knowledge_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbPanorama } = await import("./KbPanorama.jsx");
const { default: KbHealth } = await import("./KbHealth.jsx");
const { SampleActions } = await import("./KbReview.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["knowledge_admin"]; });
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
const btn = (c, text) => [...c.querySelectorAll("button")].find((x) => x.textContent.trim() === text);
const NO_BAD = /undefined|NaN|null/;

const LAYERS = ["依据", "方法", "实践", "样例", "行业参考"];
const PANO = (n) => ({
  view: "ontology", product: null, as_of: null, layers: LAYERS,
  domains: [{ key: "MON", name: "安全监测与运营", controls: 3, checkpoints: 9, in_view: null, new_30d: n,
    cells: { 依据: n, 方法: 0, 实践: 0, 样例: 0, 行业参考: 0 } }],
  totals: { items: n, controls: 3, checkpoints: 9, mounted_rate: n ? 80 : 0, new_30d: n, levels: {} },
  coverage: [], types: [], growth: [], reuse: { top: [], zero: 0 },
  options: { products: [], industries: [], regions: {} },
});

test("AC-kpano-09：条目详情显示被引用次数、状态“已换版”、征求意见稿灰色“参考”", async () => {
  stub.kbPanorama = () => Promise.resolve(PANO(4));
  stub.kbItem = () => Promise.resolve({ doc_id: "KB-0001", title: "示范管理办法（征求意见稿，虚拟）", layer: "L4", products: ["SOC"],
    current: { id: 7, version: 2 }, citations: 3, state: "已换版", reference: true });
  stub.kbVersion = () => Promise.resolve({ title: "示范管理办法", body: "正文", ref_document: "示范管理办法（征求意见稿）" });
  const c = await render(<KbPanorama />, "/kb/panorama?item=KB-0001");
  await tick();
  const d = c.querySelector('[aria-label="条目详情"]');
  expect(d.querySelector('[aria-label="被引用次数"]').textContent).toBe("被引用 3 次");
  const st = d.querySelector('[aria-label="条目状态"]');
  expect(st.textContent).toBe("已换版");
  expect(st.className).toContain("c-a");
  const ref = [...d.querySelectorAll(".u-chip")].find((x) => x.textContent === "参考");
  expect(ref.className).toContain("c-n");
});

test("AC-kpano-09：待认可条目标“待认可”，没有引用写“被引用 0 次”，不是征求意见稿不标“参考”", async () => {
  stub.kbPanorama = () => Promise.resolve(PANO(4));
  stub.kbItem = () => Promise.resolve({ doc_id: "KB-0002", title: "考核指标写法", layer: "L3", products: ["SOC"],
    current: { id: 8, version: 1 }, citations: 0, state: "待认可", reference: false });
  stub.kbVersion = () => Promise.resolve({ title: "考核指标写法", body: "正文" });
  const c = await render(<KbPanorama />, "/kb/panorama?item=KB-0002");
  await tick();
  const d = c.querySelector('[aria-label="条目详情"]');
  expect(d.querySelector('[aria-label="条目状态"]').textContent).toBe("待认可");
  expect(d.textContent).toContain("被引用 0 次");
  expect([...d.querySelectorAll(".u-chip")].some((x) => x.textContent === "参考")).toBe(false);
});

test("AC-kpano-04：库里还没有条目——首次进入有“看示例（BANK-A）”，示例只读、不再调接口", async () => {
  roles = ["consultant"];
  stub.kbPanorama = vi.fn(() => Promise.resolve(PANO(0)));
  const c = await render(<KbPanorama />, "/kb/panorama");
  await tick();
  expect(c.textContent).toContain("知识库里还没有条目");
  await act(async () => { btn(c, "看示例（BANK-A）").click(); });
  const box = document.body.querySelector('[aria-label="只读示例"]');
  expect(box.textContent).toContain("示例");
  expect(box.querySelector('[aria-label="示例知识矩阵"] tbody tr')).not.toBeNull();
  expect(stub.kbPanorama).toHaveBeenCalledTimes(1);
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-kpano-04：库里有条目时不出“看示例”", async () => {
  stub.kbPanorama = () => Promise.resolve(PANO(4));
  stub.myTasks = () => Promise.resolve({ tasks: [] });
  const c = await render(<KbPanorama />, "/kb/panorama");
  await tick();
  expect(btn(c, "看示例（BANK-A）")).toBeUndefined();
});

const EMPTY_OVERVIEW = { rules_version: "r2", updated_at: "", filters: { industries: [], regions: [], products: [], default: {} },
  applied: {}, combo: {}, writable_rate: null, writable_rate_all: null, defined_rate: null, banners: [],
  trend: { points: [], eta: null, target: 70 }, domains: [{ key: "GOV", name: "治理与战略" }], cells: [] };

test("F.2：健康总览还没有产品可算——首次进入有“看示例（BANK-A）”，示例是只读热力图", async () => {
  roles = ["consultant"];
  stub.kbHealthOverview = vi.fn(() => Promise.resolve(EMPTY_OVERVIEW));
  const c = await render(<KbHealth />, "/kb/health");
  await tick();
  expect(c.textContent).toContain("还没有产品可算可写率");
  await act(async () => { btn(c, "看示例（BANK-A）").click(); });
  expect(document.body.querySelector('[aria-label="只读示例"] [aria-label="示例热力图"]')).not.toBeNull();
  expect(stub.kbHealthOverview).toHaveBeenCalledTimes(1);
  expect(c.textContent).not.toMatch(NO_BAD);
});

test("AC-fresh-05：到期异常复核卡——作者打开不给处理按钮，写“作者不能自审”", async () => {
  roles = ["knowledge_expert"];
  const v = { id: 9, created_by: "u1", submitted_by: "", expiry_diff: true, recheck_state: "pending" };
  const c = await render(<SampleActions v={v} onDone={() => {}} />);
  expect(c.textContent).toContain("作者不能自审");
  expect(btn(c, "抽检通过")).toBeUndefined();
  expect(btn(c, "不通过")).toBeUndefined();
});

test("AC-fresh-05：其他知识专家打开同一张卡可以处理", async () => {
  roles = ["knowledge_expert"];
  stub.kbSample = vi.fn(() => Promise.resolve({}));
  const v = { id: 9, created_by: "vx_author", submitted_by: "", expiry_diff: true, recheck_state: "pending" };
  const c = await render(<SampleActions v={v} onDone={() => {}} />);
  expect(c.textContent).not.toContain("作者不能自审");
  await act(async () => { btn(c, "抽检通过").click(); });
  expect(stub.kbSample).toHaveBeenCalledWith(9, "pass", "");
});
