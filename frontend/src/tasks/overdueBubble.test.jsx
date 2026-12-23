// 六期 issue 1910（总成第四节“逾期冒泡”、60-v10 tasks）：我的任务顶部逾期冒泡层，与下方分层同一数据源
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

test("有逾期时顶部冒泡层显示，计数正确，整行点击指向对应页", async () => {
  stub.myTasks = () => Promise.resolve(mine(T(true)));
  const c = await render();
  const b = c.querySelector('[aria-label="逾期冒泡"]');
  expect(b).toBeTruthy();
  expect(b.querySelector(".cnt").textContent).toBe("2");
  const items = [...b.querySelectorAll("li")];
  expect(items).toHaveLength(2);
  expect(items[0].textContent).toContain("会议行动项：补数据资产清单");
  const hrefs = items.map((li) => li.querySelector("a").getAttribute("href"));   // issue 2071：整行点击
  expect(hrefs[0]).toContain("/projects/BANK-A/meetings");
  expect(hrefs[1]).toContain("/projects/BANK-A/deliverables/2");
  expect(items[0].querySelector("a").textContent).toContain("会议行动项：补数据资产清单");
  // 冒泡层在待办面板之前（置顶）
  const todo = c.querySelector('section[aria-label="待办"]');
  expect(b.compareDocumentPosition(todo) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
});

test("无逾期时不显示冒泡层；逾期项完成（重算后不在清单）即消失", async () => {
  stub.myTasks = () => Promise.resolve(mine(T(false)));
  const c = await render();
  expect(c.querySelector('[aria-label="逾期冒泡"]')).toBeNull();
  expect(c.querySelector('section[aria-label="待办"]')).toBeTruthy();
});

test("只剩一项逾期时计数为 1", async () => {
  const ts = T(true);
  stub.myTasks = () => Promise.resolve(mine([ts[0], { ...ts[1], overdue: false }, ts[2]]));
  const c = await render();
  const b = c.querySelector('[aria-label="逾期冒泡"]');
  expect(b.querySelector(".cnt").textContent).toBe("1");
  expect(b.querySelectorAll("li")).toHaveLength(1);
});
