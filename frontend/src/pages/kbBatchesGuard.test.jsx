// #978 CX21 / A189：入库批次在路由上用 RequirePage page="kbBatches" 守卫，复用统一无权限面板；只用虚拟账号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const who = { roles: [] };
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "me" ? async () => ({ username: "u1", roles: who.roles }) : () => new Promise(() => {})) }),
}));
const { AuthProvider, RequirePage } = await import("../auth.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter><AuthProvider><RequirePage page="kbBatches"><div>批次页</div></RequirePage></AuthProvider></MemoryRouter>);
  });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); });

test.each([["knowledge_expert"], ["consultant"], ["project_lead"]])("%s 打开入库批次看到统一无权限面板", async (role) => {
  who.roles = [role];
  const c = await render();
  expect(c.querySelector('[aria-label="无权限"] h1').textContent).toBe("只有知识管理员能使用入库批次");
  expect(c.textContent).not.toContain("批次页");
});

test("知识管理员照常进入", async () => {
  who.roles = ["knowledge_admin"];
  const c = await render();
  expect(c.textContent).toContain("批次页");
  expect(c.querySelector('[aria-label="无权限"]')).toBeNull();
});
