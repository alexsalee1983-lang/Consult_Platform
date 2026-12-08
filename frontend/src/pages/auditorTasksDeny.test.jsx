// #962（54-v4 P21）：安全审计员打开“我的任务”给无权限页，指回审计日志；业务角色照常进。只用虚拟账号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const who = { roles: [] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "me" ? async () => ({ username: "u1", roles: who.roles }) : () => new Promise(() => {})) }),
}));
const { AuthProvider, RequireBusiness } = await import("../auth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(path) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[path]}><AuthProvider><RequireBusiness><div>内页</div></RequireBusiness></AuthProvider></MemoryRouter>);
  });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

test("审计员打开我的任务：标题是我的任务，看不到本页，指回审计日志", async () => {
  who.roles = ["security_auditor"];
  const c = await render("/my-tasks");
  expect(c.querySelector("h1").textContent).toBe("我的任务");
  expect(c.textContent).toContain("这个角色看不到本页");
  expect(c.querySelector('a[href="/audit"]')).not.toBeNull();
  expect(c.textContent).not.toContain("内页");
});

test("顾问打开我的任务照常显示", async () => {
  who.roles = ["consultant"];
  const c = await render("/my-tasks");
  expect(c.textContent).toContain("内页");
});

test("系统管理员仍是原来的无业务权限说明", async () => {
  who.roles = ["sys_admin"];
  const c = await render("/my-tasks");
  expect(c.textContent).toContain("没有业务数据访问权限");
});
