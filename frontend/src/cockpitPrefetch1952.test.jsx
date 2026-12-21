// 六期 issue 1952 回归：api.cockpit（prefetchCockpit）只预取进共用表、不返回 Promise。
// 左栏与驾驶舱首页给它挂 catch 时不能直接 .catch（undefined.catch 抛 TypeError，驾驶舱整页崩，compose 冒烟找不到标题）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

vi.mock("./api.js", async (orig) => {
  const o = await orig();
  const gone = () => () => { const r = Promise.reject(new o.ApiError(404, "项目不存在")); r.catch(() => {}); return r; };
  const me = async () => ({ username: "u-out", display_name: "虚拟用户", roles: ["consultant"], csrf_token: "t" });
  return { ...o, api: new Proxy({}, { get: (_, k) => (k === "me" ? me : k === "cockpit" ? () => undefined : gone()) }) };
});
const { default: App } = await import("./App.jsx");
const { AuthProvider } = await import("./auth.jsx");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; });

test("驾驶舱首页：预取不返回 Promise 时页面照常渲染（不抛 TypeError）", async () => {
  const errs = [];
  const spy = vi.spyOn(console, "error").mockImplementation((...a) => errs.push(a.map(String).join(" ")));
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={["/project/BANK-A"]}><AuthProvider><App /></AuthProvider></MemoryRouter>);
  });
  await vi.waitFor(() => expect(el.querySelector('[aria-label="项目不存在"]')).not.toBeNull(), { timeout: 4000, interval: 20 });
  spy.mockRestore();
  expect(errs.filter((e) => e.includes("TypeError"))).toHaveLength(0);
});
