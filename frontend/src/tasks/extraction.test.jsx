// #923 萃取页并入补经验抽屉：萃取题卡在“我的任务”点卡开抽屉就地办，链接 ?extraction= 直接打开，不再跳 /kb/extraction。虚拟数据。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "kexp", roles: ["knowledge_expert"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path = "/my-tasks") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes><Route path="/my-tasks" element={<MyTasks />} /></Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

const TASK = { kind: "extraction", ref_id: 7, title: "卡片选择：虚拟主题7", link: "/my-tasks?extraction=7", project_code: "", impact: 1,
  uncertainty: 0, score: 1, blocked: "", folded: false, returnable: false, fields: [], situation: "候选做法待认可",
  supplement: "", action: "去认可", impact_text: "", minutes: 5, layer: "week", group: "approve", domain: "knowledge",
  priority: 30, know_type: "认可", card: [] };
const MINE = (tasks) => ({ tasks, kinds: { extraction: { name: "萃取题与候选做法", count: tasks.length } }, quota: 10,
  pending: tasks.length, minutes: 5, auto_done: 0, member_projects: 0, week: null });
const QS = { weekly_cap: 3, questions: [{ id: 7, signal: "silent_card", signal_name: "卡片选择", topic: "虚拟主题7", projects: 2,
  count: 3, question: "问题7", due_at: null, candidate: "候选做法：先补日志源" }] };

test("点卡打开抽屉，一键认可后关抽屉并收卡，不跳页", async () => {
  let tasks = [TASK];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  stub.extractionQuestions = () => Promise.resolve(QS);
  stub.extractionEndorse = vi.fn(() => { tasks = []; return Promise.resolve({}); });
  const c = await render();
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.querySelector('a[href^="/kb/extraction"]')).toBeNull();
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "去认可").click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="认可候选做法"]');
  expect(dlg.textContent).toContain("先补日志源");
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "一键认可").click(); });
  await tick();
  expect(stub.extractionEndorse).toHaveBeenCalledWith(7);
  expect(c.querySelector("dialog")).toBeNull();
  expect(c.textContent).not.toContain("虚拟主题7");
});

test("链接 ?extraction= 直接打开抽屉", async () => {
  stub.myTasks = () => Promise.resolve(MINE([TASK]));
  stub.extractionQuestions = () => Promise.resolve(QS);
  const c = await render("/my-tasks?extraction=7");
  expect(c.querySelector('dialog[aria-label="认可候选做法"]').textContent).toContain("虚拟主题7");
});
