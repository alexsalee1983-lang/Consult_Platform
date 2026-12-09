// #791（总成 2.3“排不上，需取舍”、知识中心 v3.2 4.3、示意 27 d:trade）：负责人在我的任务就地取舍，选加人 / 延期 / 放弃该章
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
  useAuth: () => ({ status: "ok", user: { username: "lead", roles: ["project_lead"] } }),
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

const TRADE = { kind: "capacity_trade", ref_id: 42, title: "取舍：知识专家 专家甲 本周 4 小时已排满，另有 3 张卡（共 15 分钟）排不上",
  link: "/my-tasks?trade=42", project_code: "", impact: 2, uncertainty: 0, score: 2, blocked: "", folded: false, returnable: false,
  fields: [], situation: "知识专家本周可用工时已排满", supplement: "可选：加人 / 延期 / 放弃该章", action: "去取舍",
  impact_text: "影响 2 个在办项目", minutes: 5, layer: "week", group: "exception", domain: "knowledge", priority: 24, know_type: "", card: [] };
const MINE = (tasks) => ({ tasks, kinds: { capacity_trade: { name: "排不上，需取舍", count: tasks.length } }, quota: 10,
  pending: tasks.length, minutes: 5, auto_done: 0, member_projects: 1, week: null });

test("负责人：取舍卡就地打开抽屉，选一项确定后重算收卡", async () => {
  let tasks = [TRADE];
  stub.myTasks = () => Promise.resolve(MINE(tasks));
  const sent = [];
  stub.tradeTask = (id, choice) => { sent.push([id, choice]); tasks = []; return Promise.resolve({ id: 1, choice: "延期" }); };
  const c = await render();
  const open = [...c.querySelectorAll("button")].find((b) => b.textContent === "去取舍");
  await act(async () => { open.click(); });
  const dlg = c.querySelector('dialog[aria-label="排不上，需取舍"]');
  expect(dlg.textContent).toContain("加人");
  expect(dlg.textContent).toContain("放弃该章");
  await act(async () => { dlg.querySelector('input[value="delay"]').click(); });
  await act(async () => { [...dlg.querySelectorAll("button")].find((b) => b.textContent === "确定").click(); });
  await tick();
  expect(sent).toEqual([[42, "delay"]]);
  expect(dlg.textContent).toContain("去组合看板改项目计划");      // F2：记下后给落实入口，关抽屉再重算收卡
  await act(async () => { dlg.querySelector('button[aria-label="关闭"]').click(); });
  await tick();
  expect(c.textContent).not.toContain("另有 3 张卡");
});

test("从链接 ?trade= 进来直接打开对应抽屉", async () => {
  stub.myTasks = () => Promise.resolve(MINE([TRADE]));
  const c = await render("/my-tasks?trade=42");
  expect(c.querySelector('dialog[aria-label="排不上，需取舍"]')).not.toBeNull();
});
