// 六期 B49② 补经验一句话题：只作为“我的任务”卡出现（负责人 12-08：不弹窗）；点卡开抽屉，点选项即答，重算后收卡；
// 链接 ?ask= 直接打开；作答失败留在抽屉报错。虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "vet", roles: ["consultant"] } }),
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

const TITLE = "“范围确认”类确认卡你没按 Agent 推荐选，主要原因是？";
const TASK = { kind: "ask_now", ref_id: 5, title: TITLE, link: "/my-tasks?ask=5", project_code: "", impact: 0.5,
  uncertainty: 0, score: 1, blocked: "", folded: false, returnable: false, fields: [], situation: "没按推荐选后 · 选一个选项即可",
  supplement: "", action: "去回答", impact_text: "", minutes: 2, layer: "week", group: "material", domain: "knowledge",
  priority: 30, know_type: "补经验", card: [] };
const MINE = (tasks) => ({ tasks, kinds: { ask_now: { name: "补经验", count: tasks.length } }, quota: 10,
  pending: tasks.length, minutes: 2, auto_done: 0, member_projects: 1, week: null });
const Q = { id: 5, trigger: "override", trigger_name: "没按推荐选", question: TITLE, status: "asked",
  options: ["客户实际情况与推荐前提不符", "公司惯例做法不同", "推荐依据过时或不准确", "跳过"] };

test("点卡打开抽屉，点选项即答，重算后收卡", async () => {
  let tasks = [TASK];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  stub.askNowQuestion = () => Promise.resolve(Q);
  const sent = [];
  stub.askNowAnswer = (id, i) => { sent.push([id, i]); tasks = []; return Promise.resolve({}); };
  const c = await render();
  expect(c.querySelector("dialog")).toBeNull();                       // 不自动弹
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "去回答").click(); });
  await tick();
  const dlg = c.querySelector('dialog[aria-label="补经验"]');
  expect(dlg.textContent).toContain("范围确认");
  expect([...dlg.querySelectorAll("button")].map((b) => b.textContent)).toContain("跳过");
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "公司惯例做法不同").click(); });
  await tick();
  expect(sent).toEqual([[5, 1]]);
  expect(c.querySelector('dialog[aria-label="补经验"]')).toBeNull();
  expect(c.textContent).not.toContain(TITLE);
});

test("链接直接打开；作答失败留在抽屉报错", async () => {
  stub.myTasks = () => Promise.resolve(MINE([TASK]));
  stub.askNowQuestion = () => Promise.resolve(Q);
  stub.askNowAnswer = () => Promise.reject(new Error("网络中断"));
  const c = await render("/my-tasks?ask=5");
  const dlg = c.querySelector('dialog[aria-label="补经验"]');
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "跳过").click(); });
  await tick();
  expect(c.querySelector('dialog[aria-label="补经验"] [role="alert"]').textContent).toContain("网络中断");
});
