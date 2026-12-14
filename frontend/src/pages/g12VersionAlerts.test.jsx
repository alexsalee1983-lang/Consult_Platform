// 六期 G12（#1427）：运行状况页“正在触发的告警”（BS29）与账号菜单版本自证（BS28）。接口打桩，只用虚拟数据。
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
  useAuth: () => ({ status: "ok", user: { username: "admin1", displayName: "管理员", roles: ["sys_admin"] }, logout: async () => {} }),
}));
vi.mock("../version.js", async (orig) => ({ ...(await orig()), FRONTEND_SHA: "aaaaaaa1111" }));

const { default: AdminStatus } = await import("./AdminStatus.jsx");
const { default: AccountMenu } = await import("../components/AccountMenu.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; });

test("运行状况：列出正在触发的告警（严重在前，带接口路由）", async () => {
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminAlerts = async () => ({ configured: true, available: true, alerts: [
    { name: "后端不可用", severity: "critical", summary: "后端指标端口抓不到", active_at: "2026-12-13T08:00:00Z", labels: {} },
    { name: "单个接口变慢", severity: "warning", summary: "接口 /api/my-tasks 的 p95 超过 3 秒", active_at: "2026-12-13T08:01:00Z", labels: { route: "/api/my-tasks" } },
  ] });
  const c = await render(<AdminStatus />);
  const sec = c.querySelector('[aria-label="正在触发的告警"]');
  expect(sec.textContent).toContain("2 条");
  const rows = [...sec.querySelectorAll("tbody tr")].map((r) => r.textContent);
  expect(rows[0]).toContain("后端不可用");
  expect(rows[0]).toContain("严重");
  expect(rows[1]).toContain("接口 /api/my-tasks");
});

test("运行状况：没开监控时说明怎么开，不挡住其他内容", async () => {
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminAlerts = async () => ({ configured: false, available: false, alerts: [] });
  const c = await render(<AdminStatus />);
  expect(c.querySelector('[aria-label="正在触发的告警"]').textContent).toContain("COMPOSE_PROFILES=monitoring");
  expect(c.querySelector('[aria-label="组件状况"]')).not.toBeNull();
});

test("运行状况：监控连不上给出原因", async () => {
  stub.health = async () => ({ status: "ok", checks: {} });
  stub.adminAlerts = async () => ({ configured: true, available: false, error: "ConnectError", alerts: [] });
  const c = await render(<AdminStatus />);
  expect(c.querySelector('[aria-label="正在触发的告警"]').textContent).toContain("ConnectError");
});

test("账号菜单显示版本；前后端一致不提示刷新", async () => {
  stub.version = async () => ({ sha: "aaaaaaa1111", built_at: "2026-12-13T08:00:00Z" });
  const c = await render(<AccountMenu />);
  expect(c.querySelector('[role="status"]')).toBeNull();
  await act(async () => c.querySelector("button[aria-haspopup]").click());
  const v = c.querySelector('[aria-label="版本"]');
  expect(v.textContent).toContain("版本 aaaaaaa");
  expect(v.textContent).not.toContain("后端");
  expect(v.textContent).not.toContain("刷新");
});

test("前后端提交号不一致：账户按钮出“请刷新”，菜单里并列后端版本并给刷新按钮", async () => {
  stub.version = async () => ({ sha: "bbbbbbb2222", built_at: "" });
  const c = await render(<AccountMenu />);
  expect(c.querySelector('[role="status"]').textContent).toContain("请刷新");
  await act(async () => c.querySelector("button[aria-haspopup]").click());
  const v = c.querySelector('[aria-label="版本"]');
  expect(v.textContent).toContain("后端 bbbbbbb");
  expect([...v.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["有新版本，刷新"]);
});
