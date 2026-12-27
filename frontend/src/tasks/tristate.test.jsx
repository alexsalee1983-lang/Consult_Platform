// 六期 #1199 #6：我的任务三态。取数失败给 LoadFail 带重试（页头照常）；没有任何待办时出整体 EmptyState。只用虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "u1", roles: ["knowledge_admin"] } }),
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
const MINE = { tasks: [], kinds: {}, quota: 10, pending: 0, minutes: 0, auto_done: 0, member_projects: 1 };

test("主列表取数失败：页头照常，LoadFail 带重试，重试成功后恢复", async () => {
  let n = 0;
  stub.myTasks = () => (n++ ? Promise.resolve(MINE) : Promise.reject(new Error("boom")));
  const c = await render();
  expect(c.textContent).toContain("我的任务");
  const alert = c.querySelector('[role="alert"]');
  expect(alert.textContent).toContain("这部分没取到");
  expect(c.textContent).not.toContain("boom");
  await act(async () => { [...alert.querySelectorAll("button")].find((b) => b.textContent === "重试").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  expect(c.querySelector('[role="alert"]')).toBeNull();
  expect(c.querySelector('[aria-label="待办计数"]')).not.toBeNull();
});

test("没有任何待办：整体 EmptyState，不再出三层“这一层没有待办”", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  const c = await render();
  expect(c.querySelector(".empty")).not.toBeNull();
  expect(c.textContent).not.toContain("这一层没有待办");
});

test("全组队列取数失败：LoadFail 带重试", async () => {
  stub.myTasks = () => Promise.resolve(MINE);
  stub.myTasksGroup = () => Promise.reject(new Error("boom"));
  const c = await render();
  await act(async () => { [...c.querySelectorAll("button")].find((b) => b.textContent === "全组").click(); });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const alert = c.querySelector('[role="alert"]');
  expect(alert.textContent).toContain("全组队列");
  expect([...alert.querySelectorAll("button")].some((b) => b.textContent === "重试")).toBe(true);
});
