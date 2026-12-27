// issue 2071（负责人 12-23“按建议”，60-v10 data-page="tasks"）：我的任务不显示每日额度、超出折叠、预估工时字样与专家本周工时；
// 逾期冒泡整行点击；先行启动、知识取舍迁入 我的任务›审批与认可（整卡点开抽屉办）。排序仍用后端的额度与工时估算。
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["project_lead", "knowledge_expert"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path = "/my-tasks") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}><MyTasks /></MemoryRouter>); });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; document.body.innerHTML = ""; });

const base = { blocked: "", folded: false, returnable: false, fields: [], situation: "", supplement: "", impact: 1,
  uncertainty: 0, impact_text: "", action: "去处理", score: 2, card: [], know_type: "", domain: "project",
  group: "approve", minutes: 10, priority: 5, project_code: "BANK-A", layer: "today", overdue: false };
const MINE = (tasks, extra = {}) => ({ tasks, kinds: {}, quota: 1, folded: 1, pending: tasks.length, minutes: 30, auto_done: 0,
  member_projects: 0, layers: {}, groups: {}, domains: {}, ...extra });

test("超出额度折叠的卡照常列出，不再有“已折叠 / 展开”；不显示已排队行和本周工时", async () => {
  stub.myTasks = () => Promise.resolve(MINE([
    { ...base, kind: "confirmation", ref_id: 1, title: "确认卡一", link: "/project/BANK-A?focus=card:1" },
    { ...base, kind: "confirmation", ref_id: 2, title: "确认卡二", link: "/project/BANK-A?focus=card:2", folded: true },
  ], { queued: 12, week: { cap_minutes: 240, planned_minutes: 300 } }));
  const c = await render();
  expect(c.querySelectorAll('li[aria-label="任务卡"]')).toHaveLength(2);
  for (const w of ["已折叠", "已全部展开", "已排队", "本周工时", "每日额度", "分钟"]) expect(c.textContent).not.toContain(w);
  expect(c.querySelector('[aria-label="本周工时"]')).toBeNull();
  expect(c.querySelector('[aria-label="已排队"]')).toBeNull();
  for (const n of c.querySelectorAll("[title]")) expect(n.getAttribute("title")).not.toMatch(/分钟|小时/);   // 排序口径可留，工时数字不显示
});

test("逾期冒泡整行点击进处理页，行内不再有“去处理”按钮", async () => {
  stub.myTasks = () => Promise.resolve(MINE([
    { ...base, kind: "action_item", ref_id: 1, title: "会议行动项：补资产清单", overdue: true, link: "/project/BANK-A/n2-run" }]));
  const c = await render();
  const b = c.querySelector('[aria-label="逾期冒泡"]');
  const a = b.querySelector("li a");
  expect(a.textContent).toContain("会议行动项：补资产清单");
  expect(a.getAttribute("href")).toContain("/project/BANK-A/n2-run");
  expect(b.querySelector(".u-btn")).toBeNull();
});

test("先行启动卡：整卡点开抽屉，只列这个项目，可确认", async () => {
  stub.myTasks = () => Promise.resolve(MINE([
    { ...base, kind: "early_start", ref_id: 7, title: "BANK-A 合同未签先行启动，第 3 天待确认", link: "/my-tasks?focus=early_start:7" }]));
  stub.earlyStarts = () => Promise.resolve([
    { code: "BANK-A", service: "等保差距分析", manager: "pm1", days: 3, approved: false, allowed_actions: ["approve"] },
    { code: "GRID-B", service: "SOC", manager: "pm2", days: 1, approved: false, allowed_actions: ["approve"] }]);
  const c = await render("/my-tasks?focus=early_start:7");
  const card = c.querySelector('[data-task="early_start:7"]');
  expect(card.className).toContain("flash");
  await act(async () => card.querySelector("button.tk").click());
  await tick();
  const dr = document.querySelector('section[aria-label="先行启动"]');
  expect(dr.textContent).toContain("BANK-A");
  expect(dr.textContent).not.toContain("GRID-B");
  expect([...dr.querySelectorAll("button")].some((x) => x.textContent === "确认先行启动")).toBe(true);
});

test("知识取舍卡：整卡点开抽屉，按钮在抽屉里", async () => {
  stub.myTasks = () => Promise.resolve(MINE([
    { ...base, kind: "kb_tradeoff", ref_id: 9, title: "BANK-A 2 章知识不能写，是否等补齐", link: "/my-tasks?focus=kb_tradeoff:9" }]));
  stub.kbTradeoffs = () => Promise.resolve([{ code: "BANK-A", service: "SOC", manager: "pm1", blocked: 2, expected_by: null, late: false,
    notes: [], options: [{ key: "wait", label: "等补齐" }, { key: "go", label: "不等，按勉强写" }], allowed_actions: ["decide"] }]);
  const c = await render();
  expect(c.querySelector('[data-task="kb_tradeoff:9"] a')).toBeNull();
  await act(async () => c.querySelector('[data-task="kb_tradeoff:9"] button.tk').click());
  await tick();
  const dr = document.querySelector('section[aria-label="知识取舍"]');
  expect([...dr.querySelectorAll("button")].map((x) => x.textContent)).toEqual(["等补齐", "不等，按勉强写"]);
});
