// 五期 A51 知识中心页面重组：侧栏只留人要用的页面，知识健康按角色给明细，运行与审计按角色列卡片。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: KbHealth } = await import("./KbHealth.jsx");
const { systemPagesFor } = await import("./SystemHub.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });

const STATS = { published: 3, in_review: 0, drafts: 0, review_due: 0, review_due_30d: 0, zero_hit_searches_30d: 0,
  searches_30d: 0, published_30d: 0, retired: 0, by_source: {}, coverage: {}, matrix: [], gaps: [], stages: ["通用"] };
const META = { industries: ["银行"], stages: ["通用"], doc_types: {}, products: {} };
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent);

test("顾问看知识健康：只有覆盖与就绪度两页，不拉待复审，不显示贡献统计", async () => {
  const due = vi.fn(() => Promise.resolve([]));
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: due });
  const c = await render(<KbHealth />, "/kb/health");
  expect(texts(c, "[role=tab]")).toEqual(["覆盖与缺口", "就绪度"]);
  expect(due).not.toHaveBeenCalled();
  expect(c.textContent).not.toContain("贡献统计");
});

test("知识专家看知识健康：多一页使用与反馈", async () => {
  roles = ["knowledge_expert"];
  Object.assign(stub, { kbStats: () => Promise.resolve(STATS), kbMeta: () => Promise.resolve(META), kbDue: () => Promise.resolve([]) });
  const c = await render(<KbHealth />, "/kb/health");
  expect(texts(c, "[role=tab]")).toEqual(["覆盖与缺口", "就绪度", "使用与反馈"]);
  expect(c.textContent).toContain("贡献统计");
});

test("运行与审计按角色列页面", () => {
  const labels = (r) => systemPagesFor({ roles: r }).map((p) => p.label);
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["指标看板", "质量事件"]);
  expect(labels(["security_auditor"])).toEqual(["审计日志"]);
  expect(labels(["knowledge_admin"])).toEqual(["入库批次", "来源登记"]);
});

test("侧栏：知识中心只留检索、投料箱、知识健康；负责人多规划与规则和运行与审计", async () => {
  let c = await render(<Sidebar />);
  let items = texts(c, "a");
  expect(items.some((t) => t.includes("知识健康"))).toBe(true);
  expect(items.some((t) => /审批队列|知识地图|就绪度看板|规划与规则|运行与审计/.test(t))).toBe(false);
  act(() => root.unmount()); el.remove();
  roles = ["consultant", "project_lead"];
  c = await render(<Sidebar />);
  items = texts(c, "a");
  expect(items.some((t) => t.includes("规划与规则"))).toBe(true);
  expect(items.some((t) => t.includes("运行与审计"))).toBe(true);
  expect(items.some((t) => /指标看板|质量事件/.test(t))).toBe(false);
});
