// 五期 A64③ 我的任务“我的 / 全组”：全组只给知识专家 / 知识管理员，是同一批知识待办的全组表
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
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><MyTasks /></MemoryRouter>); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });
const MINE = { tasks: [], kinds: {}, quota: 10, pending: 0, minutes: 0, auto_done: 0, member_projects: 1 };
const GROUP = { kinds: { kb_gap: 1 }, rows: [{ kind: "kb_gap", kind_name: "知识缺口", ref_id: 7, title: "萃取题：k-x",
  link: "/kb/intake?gap=7", assignee: "专家甲", impact: 2, overdue: "已提醒", days: 4 }] };

test("顾问只有“我的”，不拉全组", async () => {
  const g = vi.fn(() => Promise.resolve(GROUP));
  Object.assign(stub, { myTasks: () => Promise.resolve(MINE), myTasksGroup: g });
  const c = await render();
  expect(c.querySelector('[role=tablist][aria-label="我的 / 全组"]')).toBeNull();
  expect(g).not.toHaveBeenCalled();
});

test("知识专家切到全组：表格列出派给谁、等了几天、超时状态", async () => {
  roles = ["knowledge_expert"];
  const g = vi.fn(() => Promise.resolve(GROUP));
  Object.assign(stub, { myTasks: () => Promise.resolve(MINE), myTasksGroup: g });
  const c = await render();
  const tabs = [...c.querySelectorAll("[role=tab]")];
  expect(tabs.map((t) => t.textContent)).toEqual(["我的", "全组"]);
  expect(g).not.toHaveBeenCalled();                       // #902：首屏只拉“我的”，点“全组”才拉
  await act(async () => { tabs[1].click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const t = c.querySelector('[aria-label="知识工作队列 · 全组"]');
  const cells = [...t.querySelectorAll("tbody td")].map((x) => x.textContent);
  expect(cells).toEqual(["知识缺口", "萃取题：k-x", "专家甲", "4 天", "已提醒", "去看"]);
});

test("全组超过上限只给前 N 条：表头写“显示前 N 条 / 共 M 条”（单 1403）", async () => {
  roles = ["knowledge_admin"];
  const g = vi.fn(() => Promise.resolve({ ...GROUP, total: 18000, limit: 200 }));
  Object.assign(stub, { myTasks: () => Promise.resolve(MINE), myTasksGroup: g });
  const c = await render();
  await act(async () => { [...c.querySelectorAll("[role=tab]")][1].click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const t = c.querySelector('[aria-label="知识工作队列 · 全组"]');
  expect(t.querySelector("h2").textContent).toContain("18000");
  expect(t.textContent).toContain("显示前 1 条 / 共 18000 条");
});
