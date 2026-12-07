// 六期 F2（走查 14 条）：?project= 只看本项目；?focus= 定位并高亮那张卡，不在本人清单里提示在谁那里；
// 从“去处理”出去，页顶有“回到我的任务”，办完（待办变化后这张卡不在了）自动回我的任务
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes, useLocation } from "react-router";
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
const { default: TaskBack } = await import("../components/TaskBack.jsx");
const { notifyTodos } = await import("../cockpit/view.js");
const { startTask } = await import("./view.js");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
function Where() { const l = useLocation(); return <i data-testid="where">{l.pathname + l.search}</i>; }
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><TaskBack /><Where /><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
      <Route path="/project/:code" element={<div>驾驶舱</div>} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; sessionStorage.clear(); });
const t = (kind, ref_id, project_code, extra = {}) => ({ kind, ref_id, project_code, title: `${project_code || "知识"} ${kind} ${ref_id}`,
  link: `/project/${project_code}?focus=card:${ref_id}`, blocked: "", folded: false, layer: "today", group: "sign",
  domain: project_code ? "project" : "knowledge", minutes: 2, priority: 1, fields: [], ...extra });
const MINE = (tasks) => ({ tasks, kinds: {}, quota: 10, pending: tasks.length, minutes: 0, auto_done: 0, member_projects: 1 });

test("?project= 只看本项目，可清除；逾期卡标“逾期”", async () => {
  stub.myTasks = () => Promise.resolve(MINE([t("confirmation", 1, "BANK-A", { overdue: true }), t("confirmation", 2, "GRID-B")]));
  const c = await render("/my-tasks?project=BANK-A");
  expect(c.querySelectorAll('[aria-label="任务卡"]').length).toBe(1);
  expect(c.textContent).toContain("只看 BANK-A");
  expect(c.querySelector('[data-task="confirmation:1"]').textContent).toContain("逾期");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "清除").click(); });
  expect(c.querySelectorAll('[aria-label="任务卡"]').length).toBe(2);
});

test("?focus= 定位并高亮那张卡（折叠的也展开出来）", async () => {
  stub.myTasks = () => Promise.resolve(MINE([t("confirmation", 1, "BANK-A"), t("confirmation", 2, "BANK-A", { folded: true })]));
  const c = await render("/my-tasks?focus=confirmation:2");
  const card = c.querySelector('[data-task="confirmation:2"]');
  expect(card).not.toBeNull();
  expect(card.className).toContain("flash");
});

test("?focus= 的卡不在本人清单里：提示在谁那里", async () => {
  stub.myTasks = () => Promise.resolve(MINE([]));
  stub.locateTask = (kind, ref) => Promise.resolve(kind === "kb_gap" && ref === 9
    ? { state: "other", who: "陈专家", title: "征集卡：SOC 值班" } : { state: "none", who: "", title: "" });
  const c = await render("/my-tasks?focus=kb_gap:9");
  await tick();
  expect(c.textContent).toContain("这张卡在 陈专家 的“我的任务”里");
});

test("去处理出去后页顶可回我的任务；办完这张卡不在了就自动回", async () => {
  const card = t("confirmation", 5, "BANK-A");
  startTask(card);
  let open = true;
  stub.myTasks = () => Promise.resolve(MINE(open ? [card] : []));
  const c = await render("/project/BANK-A?focus=card:5");
  expect(c.querySelector('[aria-label="回到我的任务"]')).not.toBeNull();
  await act(async () => { notifyTodos(); });
  await tick();
  expect(c.querySelector('[data-testid="where"]').textContent).toBe("/project/BANK-A?focus=card:5");   // 还没办完，不走
  open = false;
  await act(async () => { notifyTodos(); });
  await tick();
  expect(c.querySelector('[data-testid="where"]').textContent).toBe("/my-tasks?done=1");
  expect(c.textContent).toContain("刚办完的那一项已收卡");
  expect(c.querySelector('[aria-label="回到我的任务"]')).toBeNull();
});
