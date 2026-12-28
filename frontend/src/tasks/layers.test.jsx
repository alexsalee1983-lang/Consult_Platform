// 五期 A84 我的任务：急缓三层 × 四类；卡片带“项目 / 知识”标签可一键筛选；知识卡固定 5 项、排序值收进 title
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_expert"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MyTasks /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const base = { blocked: "", folded: false, returnable: false, fields: [], situation: "", supplement: "", impact: 1,
  uncertainty: 0, impact_text: "", action: "去处理", link: "/", score: 2, card: [], know_type: "" };
const TASKS = [
  { ...base, kind: "deliverable_review", ref_id: 1, title: "D4 现状评估报告", project_code: "BANK-A", layer: "today",
    group: "sign", domain: "project", minutes: 15, priority: 8 },
  { ...base, kind: "poison", ref_id: 2, title: "投毒事件 #2 待核实", project_code: "", layer: "today",
    group: "exception", domain: "knowledge", minutes: 5, priority: 72 },
  { ...base, kind: "kb_content", ref_id: 3, title: "L2-OPS v1 告警分级评分锚定", project_code: "", layer: "week",
    group: "approve", domain: "knowledge", minutes: 5, priority: 24, know_type: "认可",
    card: [["what", "做什么", "认可：L2-OPS v1 告警分级评分锚定"], ["why", "为什么", "被 1 个在办项目、1 份交付件引用"],
      ["draft", "初稿", "已有待审版本，改稿后认可"], ["estimate", "预计耗时", "约 5 分钟"], ["due", "截止", "2026-12-10"]]
      .map(([name, label, value]) => ({ name, label, value })) },
];
const MINE = { tasks: TASKS, kinds: {}, quota: 10, folded: 0, pending: 3, minutes: 25, auto_done: 0, member_projects: 1,
  layers: {}, groups: {}, domains: { project: 1, knowledge: 2 } };

test("三层按急缓、层内按四类顺序排（57-v3：同一个“待办”面板里分层，不再一层一个面板）；空层写“这一层没有待办”", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const todo = c.querySelector('section.pnl[aria-label="待办"]');
  expect(c.querySelectorAll("section[data-layer]")).toHaveLength(0);
  const layers = [...todo.querySelectorAll("[data-layer]")];
  // issue 1999（60-v10）：层名“今天 / 本周”，“以后再说”没有卡时不出
  expect(layers.map((s) => s.querySelector(".tier").textContent)).toEqual([expect.stringContaining("今天"), expect.stringContaining("本周")]);
  expect(layers[0].textContent.indexOf("D4 现状评估报告")).toBeLessThan(layers[0].textContent.indexOf("投毒事件"));
  expect(layers[0].textContent).toContain("投毒事件");
  expect(todo.querySelector('[data-layer="wait"]')).toBeNull();
});

test("卡片带项目 / 知识标签，点“知识”只看知识卡；紧凑单行不列卡内 5 项（进处理页看），排序值在 title", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const cards = () => [...c.querySelectorAll('li[aria-label="任务卡"]')];
  expect(cards()).toHaveLength(3);
  expect(cards()[0].textContent).toContain("项目");
  const kb = cards().find((li) => li.textContent.includes("告警分级"));
  expect(kb.querySelectorAll("dt")).toHaveLength(0);
  expect(kb.querySelector(".tk .tt").textContent).toContain("知识");
  expect(kb.querySelector('[title^="排序值 24"]')).not.toBeNull();   // 六期 F2：排序值收进 title，不在卡面
  const seg = c.querySelector('[role=group][aria-label="按项目筛选"]');
  await act(async () => [...seg.querySelectorAll("button")].find((b) => b.textContent.startsWith("知识中心")).click());
  expect(cards()).toHaveLength(2);
  expect(c.textContent).not.toContain("D4 现状评估报告");
  const types = c.querySelector('[role=group][aria-label="按类型筛选"]');
  await act(async () => [...types.querySelectorAll("button")].find((b) => b.textContent.startsWith("审批与认可")).click());
  expect(cards()).toHaveLength(1);
});

// issue 2032（60-v10 tasks A-4-1）：类型条带“全部”、用“审批与认可”；第二条按项目：全部项目 / 各项目代号 / 知识中心
test("60-v10 切换项：全部 + 四类；全部项目 + 项目代号 + 知识中心，点项目代号只看该项目", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const names = (lab) => [...c.querySelector(`[role=group][aria-label="${lab}"]`).querySelectorAll("button")].map((b) => b.textContent.replace(/\s*\d+$/, ""));
  expect(names("按类型筛选")).toEqual(["全部", "签署与确认", "审批与认可", "例外与处置", "补资料"]);
  expect(names("按项目筛选")).toEqual(["全部项目", "BANK-A", "知识中心"]);
  const seg = c.querySelector('[role=group][aria-label="按项目筛选"]');
  await act(async () => [...seg.querySelectorAll("button")].find((b) => b.textContent.startsWith("BANK-A")).click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect([...c.querySelectorAll('li[aria-label="任务卡"]')].map((li) => li.textContent.includes("D4 现状评估报告"))).toEqual([true]);
  const seg2 = c.querySelector('[role=group][aria-label="按项目筛选"]');
  expect(seg2.querySelector('[aria-pressed="true"]').textContent).toContain("BANK-A");
  await act(async () => [...seg2.querySelectorAll("button")].find((b) => b.textContent.startsWith("全部项目")).click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelectorAll('li[aria-label="任务卡"]')).toHaveLength(3);
  const types = c.querySelector('[role=group][aria-label="按类型筛选"]');
  await act(async () => [...types.querySelectorAll("button")].find((b) => b.textContent.startsWith("签署与确认")).click());
  expect(c.querySelectorAll('li[aria-label="任务卡"]')).toHaveLength(1);
  await act(async () => [...types.querySelectorAll("button")].find((b) => b.textContent.startsWith("全部")).click());
  expect(c.querySelectorAll('li[aria-label="任务卡"]')).toHaveLength(3);
});

test("issue 2071（60-v10 无）：超出每人上限的知识卡排队照旧，但界面不再显示“已排队”一行", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, queued: 4756 });
  const c = await render();
  expect(c.querySelector('[aria-label="已排队"]')).toBeNull();
  expect(c.querySelectorAll('li[aria-label="任务卡"]')).toHaveLength(3);
});

test("六期 我的项目去确认块：签署卡“去处理”进交付件时带上从任务进入的标记，别的卡链接不变", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, tasks: [
    { ...TASKS[0], link: "/project/BANK-A/deliverables/D4" }, { ...TASKS[1], link: "/kb/poison?id=2" }] });
  const c = await render("/my-tasks");
  expect(c.querySelector('a[href="/project/BANK-A/deliverables/D4?from=tasks"]')).toBeTruthy();
  expect(c.querySelector('a[href="/kb/poison?id=2"]')).toBeTruthy();
});

// issue 2335（总账 1228 G4 结果证据）：细类图标按 60-v10 只有四类，一类一图、互不相同、不落兜底圆点；任务行图标与所在类筛选按钮同一个
test("四类细类图标：签署与确认 / 审批与认可 / 例外与处置 / 补资料各一图，任务行图标与所属类按钮一致", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  const btns = [...c.querySelector('[role=group][aria-label="按类型筛选"]').querySelectorAll("button")].slice(1);
  expect(btns.map((b) => b.textContent.replace(/\s*\d+$/, ""))).toEqual(["签署与确认", "审批与认可", "例外与处置", "补资料"]);
  const svg = (n) => n.querySelector("svg").innerHTML;
  const icons = btns.map(svg);
  expect(new Set(icons).size).toBe(4);
  for (const s of icons) expect(s).not.toBe('<circle cx="12" cy="12" r="4"></circle>');
  const byLabel = Object.fromEntries(btns.map((b, i) => [b.textContent.replace(/\s*\d+$/, ""), icons[i]]));
  const row = (title) => [...c.querySelectorAll('li[aria-label="任务卡"]')].find((li) => li.textContent.includes(title));
  expect(svg(row("D4 现状评估报告").querySelector(".ico"))).toBe(byLabel["签署与确认"]);
  expect(svg(row("告警分级").querySelector(".ico"))).toBe(byLabel["审批与认可"]);
  expect(svg(row("投毒事件").querySelector(".ico"))).toBe(byLabel["例外与处置"]);
});
