// 六期 A97（总成 2.2、2.3）：专家工作台并入任务卡工作页——本周工时放我的任务右栏；从任务卡进的认可页只办这一张，办完回我的任务
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Route, Routes } from "react-router";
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
const { default: ExpertBench } = await import("../pages/ExpertBench.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
      <Route path="/kb/bench" element={<ExpertBench />} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });
const MINE = { tasks: [], kinds: {}, quota: 10, pending: 0, minutes: 0, auto_done: 0, member_projects: 1 };
const card = (id) => ({ version_id: id, doc_id: `K-${id}`, version: 1, title: `条目${id}`, kind_plain: "做法", status_plain: "待审",
  confidence_plain: "中", source_detail: "", questions: [{ id: "keep", kind: "keep", text: "值得收吗" }], template: { name: "做法", slots: [] }, folded: false });
const BENCH = { cards: [card(7), card(8)], quota: 10, plain: { source_detail: "来源", approved: "已认可" } };

test("知识专家：我的任务右栏显示本周工时（上限、已排）", async () => {
  roles = ["knowledge_expert"];
  stub.myTasks = () => Promise.resolve({ ...MINE, week: { cap_minutes: 240, planned_minutes: 90 } });
  const c = await render("/my-tasks");
  const w = c.querySelector('[aria-label="本周工时"]');
  expect(w.textContent).toContain("4 小时");
  expect(w.textContent).toContain("1.5 小时");
  expect(w.textContent).toContain("超出的排队");
});

test("非知识专家：没有本周工时栏", async () => {
  stub.myTasks = () => Promise.resolve({ ...MINE, week: null });
  const c = await render("/my-tasks");
  expect(c.querySelector('[aria-label="本周工时"]')).toBeNull();
});

test("从任务卡进入认可页：只显示这一张，面包屑回我的任务；交上去后回到我的任务", async () => {
  stub.benchCards = () => Promise.resolve(BENCH);
  stub.benchAnswer = () => Promise.resolve({ outcome: "approved" });
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render("/kb/bench?v=8");
  expect(c.querySelectorAll("section[aria-label^='条目']").length).toBe(1);
  expect(c.textContent).toContain("条目8");
  expect(c.textContent).toContain("我的任务 / 审批认可");
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "对").click(); });
  const submit = [...c.querySelectorAll("button")].find((b) => b.textContent === "提交");
  await act(async () => { submit.click(); });
  await tick();
  expect(c.querySelector('[aria-label="待办计数"]')).not.toBeNull();     // 已回到我的任务
  expect(c.textContent).toContain("已收 1 张");   // A156：回来提示已收
});

test("A156：直接打开专家工作台（不带任务卡）回我的任务，不另起一套待办列表", async () => {
  stub.benchCards = vi.fn(() => Promise.resolve(BENCH));
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render("/kb/bench");
  expect(c.querySelector('[aria-label="待办计数"]')).not.toBeNull();
  expect(c.querySelectorAll("section[aria-label^='条目']").length).toBe(0);
  expect(stub.benchCards).not.toHaveBeenCalled();
});

test("A156：认可页加载失败用统一出错态，带重试和回我的任务", async () => {
  stub.benchCards = () => Promise.reject(new Error("网络不通"));
  const c = await render("/kb/bench?v=8");
  expect(c.textContent).toContain("加载失败：网络不通");
  expect([...c.querySelectorAll("button")].some((b) => b.textContent === "重试")).toBe(true);
  expect(c.querySelector('a[href="/my-tasks"]')).not.toBeNull();
});

test("A156：知识专家在我的任务里有按组成批认可入口（有内容审核卡时）", async () => {
  roles = ["knowledge_expert"];
  stub.myTasks = () => Promise.resolve({ ...MINE, tasks: [{ kind: "kb_content", ref_id: 7, title: "条目7", link: "/kb/bench?v=7",
    group: "approve", domain: "knowledge", layer: "week" }] });
  const c = await render("/my-tasks");
  expect(c.querySelector('a[href="/kb/card/practice?view=groups"]')).not.toBeNull();
  expect(c.querySelector('a[href="/kb/card/practice?view=profile"]')).not.toBeNull();
});
