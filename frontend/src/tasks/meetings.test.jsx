// 六期 A174（拍板 10，54-v4 我的任务右栏）→ A180（55-v3）改名“下次会议”：本周客户会——跨项目列本人所在项目本周的会，点项进对应会议节点；
// v4 自检：本周会议数与项目会议节点一致（条数 = 接口 items 条数）；顾问界面不显示节点编号与 D1～D8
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["consultant"] } }),
}));
const { default: MyTasks } = await import("../pages/MyTasks.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><Routes>
      <Route path="/my-tasks" element={<MyTasks />} />
      <Route path="/project/:code/:page" element={<div>会议节点页</div>} />
    </Routes></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });
const MINE = { tasks: [], kinds: {}, quota: 10, pending: 0, minutes: 0, auto_done: 0, member_projects: 2, week: null };
const WEEK = { from: "2027-01-11", to: "2027-01-17", items: [
  { project_code: "GRID-B", name: "启动会", stage: "启动", date: "2027-01-11", status: "current", slip_days: 0, strict: true,
    link: "/project/GRID-B/kickoff" },
  { project_code: "BANK-A", name: "中期汇报", stage: "分析", date: "2027-01-14", status: "upcoming", slip_days: 3, strict: false,
    link: "/project/BANK-A/pm" },
] };
const BANNED = /可写率|商机|⛔|够写|有短板|把握不大|够不够|\bD[1-8]\b/;

test("本周客户会：条数与接口会议节点一致，标日期、周几、项目，严格保护与顺延写明", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myMeetings = () => Promise.resolve(WEEK);
  const c = await render();
  const w = c.querySelector('[aria-label="下次会议"]');
  expect(w.textContent).toContain("我参与的项目");
  const rows = w.querySelectorAll("li");
  expect(rows.length).toBe(WEEK.items.length);
  expect(rows[0].textContent).toMatch(/11周一.*01-11/);
  expect(rows[0].textContent).toContain("GRID-B 启动会");
  expect(rows[0].textContent).toContain("严格保护");
  expect(rows[1].textContent).toMatch(/14周四.*01-14/);
  expect(rows[1].textContent).toContain("顺延 3 天");
  expect(w.textContent).not.toMatch(BANNED);
});

test("点一场会进对应会议节点", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myMeetings = () => Promise.resolve(WEEK);
  const c = await render();
  const a = c.querySelector('[aria-label="下次会议"] a');
  expect(a.getAttribute("href")).toBe("/project/GRID-B/kickoff");
  await act(async () => { a.click(); });
  expect(c.textContent).toContain("会议节点页");
});

test("本周没有客户会：写明“本周没有客户会”；不是任何项目成员：不显示该栏", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myMeetings = () => Promise.resolve({ ...WEEK, items: [] });
  let c = await render();
  expect(c.querySelector('[aria-label="下次会议"]').textContent).toContain("本周没有客户会");
  act(() => root.unmount()); el.remove();
  stub.myTasks = () => Promise.resolve({ ...MINE, member_projects: 0 });
  c = await render();
  expect(c.querySelector('[aria-label="下次会议"]')).toBeNull();
});
