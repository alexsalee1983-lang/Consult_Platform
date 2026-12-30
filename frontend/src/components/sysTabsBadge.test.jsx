// v10 padmin / rules-*：运行状况页签带告警条数。接口打桩，只用虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "admin1", roles: ["sys_admin"] } }),
}));
const { default: SysTabs } = await import("./SysTabs.jsx");
const { ADMIN_TABS } = await import("../systemTabs.js");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render() {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter><SysTabs tabs={ADMIN_TABS} label="平台管理" /></MemoryRouter>); });
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

test("有告警时运行状况页签带条数", async () => {
  stub.adminAlerts = async () => ({ alerts: [{ name: "a" }] });
  await render();
  expect([...el.querySelectorAll("a")].map((a) => a.textContent)).toContain("运行状况 1");
});

test("没有告警时不带数字", async () => {
  stub.adminAlerts = async () => ({ alerts: [] });
  await render();
  expect([...el.querySelectorAll("a")].map((a) => a.textContent)).toContain("运行状况");
});
