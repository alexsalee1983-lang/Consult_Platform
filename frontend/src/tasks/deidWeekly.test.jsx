// 六期 #922（#910 C5，建议 4 / B62）：咨询业务负责人在我的任务看到去标识周汇总卡（只有计数）；其他角色不调接口
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["project_lead"];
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
const tick = () => act(async () => { await new Promise((r) => setTimeout(r, 0)); });
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/my-tasks"]}><MyTasks /></MemoryRouter>);
  });
  await tick();
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["project_lead"]; });
const MINE = { tasks: [], kinds: {}, quota: 10, pending: 0, minutes: 0, auto_done: 0, member_projects: 1 };
const WEEK = { days: 7, total: 12, passed: 11, rejected: 1, auto: 8, one_step: 3, two_step: 1,
  categories: { "客户名称": 5, "人名": 2, "": 0 } };

test("负责人：我的任务显示去标识周汇总卡（处置件数、自动 / 一步 / 两步、类别计数）", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbDeidWeekly = vi.fn(() => Promise.resolve(WEEK));
  const c = await render();
  const card = c.querySelector('[aria-label="去标识周汇总"]');
  expect(card).not.toBeNull();
  expect(card.textContent).toContain("近 7 天");
  expect(card.textContent).toContain("12");
  expect(card.textContent).toContain("自动通过 8");
  expect(card.textContent).toContain("管理员一步 3");
  expect(card.textContent).toContain("转负责人批准 1");
  expect(card.textContent).toContain("退回 1");
  expect(card.textContent).toContain("客户名称 5");
  expect(card.textContent).not.toContain("未分类");
});

test("本周没有处置件时不出卡；非负责人不调周汇总接口", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.kbDeidWeekly = vi.fn(() => Promise.resolve({ ...WEEK, total: 0, categories: {} }));
  let c = await render();
  expect(c.querySelector('[aria-label="去标识周汇总"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  roles = ["consultant"];
  stub.kbDeidWeekly = vi.fn(() => Promise.resolve(WEEK));
  c = await render();
  expect(stub.kbDeidWeekly).not.toHaveBeenCalled();
  expect(c.querySelector('[aria-label="去标识周汇总"]')).toBeNull();
});

test("单1199余项：周汇总取数失败显示“没取到 · 重试”，重试成功后出卡", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  let n = 0;
  stub.kbDeidWeekly = vi.fn(() => (n++ ? Promise.resolve(WEEK) : Promise.reject(new Error("x"))));
  const c = await render();
  expect(c.textContent).toContain("去标识周汇总：这部分没取到");
  const retry = [...c.querySelectorAll("button")].find((b) => b.textContent === "重试");
  await act(async () => retry.click());
  await tick();
  expect(c.querySelector('[aria-label="去标识周汇总"]').textContent).toContain("近 7 天");
});
