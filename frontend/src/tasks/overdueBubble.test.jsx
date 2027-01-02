// 六期 issue 1910（总成第四节“逾期冒泡”）→ issue 2621（v10.2 普查）：演示 tasks 没有顶部冒泡层，逾期项在任务列表里标红“逾期”并整行点进处理页，
// 问候区分层计数含逾期；冒泡层是重复块，已删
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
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
  uncertainty: 0, impact_text: "", action: "去处理", score: 2, card: [], know_type: "", domain: "project",
  group: "material", minutes: 10, priority: 5, project_code: "BANK-A" };
const T = (over) => [
  { ...base, kind: "action_item", ref_id: 1, title: "会议行动项：补数据资产清单", layer: "today", overdue: over, link: "/projects/BANK-A/meetings" },
  { ...base, kind: "deliverable_review", ref_id: 2, title: "现状评估报告待审", layer: "week", overdue: over, link: "/projects/BANK-A/deliverables/2" },
  { ...base, kind: "material", ref_id: 3, title: "补资料：网络安全制度", layer: "wait", overdue: false, link: "/projects/BANK-A/materials" },
];
const mine = (tasks) => ({ tasks, kinds: {}, quota: 10, folded: 0, pending: tasks.length, minutes: 30, auto_done: 0,
  member_projects: 1, layers: {}, groups: {}, domains: {} });

test("逾期项不再单独冒泡：在任务列表里标红“逾期”，整行指向处理页", async () => {
  stub.myTasks = () => Promise.resolve(mine(T(true)));
  const c = await render();
  expect(c.querySelector('[aria-label="逾期冒泡"]')).toBeNull();
  const todo = c.querySelector('section[aria-label="待办"]');
  const rows = [...todo.querySelectorAll("a.tk")].filter((a) => a.querySelector(".due.r"));
  expect(rows).toHaveLength(2);
  expect(rows[0].textContent).toContain("会议行动项：补数据资产清单");
  expect(rows[0].querySelector(".due.r").textContent).toBe("逾期");
  expect(rows[0].getAttribute("href")).toContain("/projects/BANK-A/meetings");
  expect(rows[1].getAttribute("href")).toContain("/projects/BANK-A/deliverables/2");
});

test("无逾期时列表里没有红色“逾期”标", async () => {
  stub.myTasks = () => Promise.resolve(mine(T(false)));
  const c = await render();
  expect(c.querySelector('section[aria-label="待办"] .due.r')).toBeNull();
});
