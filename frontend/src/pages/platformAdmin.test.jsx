// #968（54-v4 第 4 条、P20）：系统管理员左栏“我的任务 + 系统 › 平台管理”；平台管理第四页签“运行状况”（A142 已建四页签）
// 补网关排队与后台任务；系统管理员我的任务只出例外卡。只用虚拟账号。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["sys_admin"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "admin1", roles } }),
}));

const { default: AdminStatus } = await import("./AdminStatus.jsx");
const { default: MyTasks } = await import("./MyTasks.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["sys_admin"]; });
const links = (c) => [...c.querySelectorAll("nav a")].map((a) => [a.textContent, a.getAttribute("href")]);

test("系统管理员左栏：我的任务、平台管理；没有项目、知识中心和运行与审计", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  const c = await render(<Sidebar />);
  const ls = links(c);
  expect(ls.some(([t, h]) => t.includes("我的任务") && h === "/my-tasks")).toBe(true);
  expect(ls.some(([t]) => t.includes("平台管理"))).toBe(true);
  expect(ls.some(([t]) => /我的项目|投料箱|运行与审计/.test(t))).toBe(false);
});

test("业务角色左栏没有平台管理", async () => {
  roles = ["consultant", "project_lead"];
  const c = await render(<Sidebar />);
  expect(links(c).some(([t]) => t.includes("平台管理"))).toBe(false);
});

test("系统管理员我的任务：只有例外卡，不提示加入项目", async () => {
  stub.myTasks = async () => ({ tasks: [{ kind: "gateway_queue", ref_id: 0, title: "网关排队 25 个模型调用，最久已等 3 秒",
    link: "/admin/status", urgent: true, situation: "排队 25 个（阈值 20）" }], member_projects: 0 });
  const c = await render(<MyTasks />, "/my-tasks");
  expect(c.textContent).toContain("全部 1");
  expect(c.textContent).not.toMatch(/用户开通|还不是任何项目的成员/);
});

test("运行状况：排队与后台任务加载中，不挡组件状况", async () => {
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  const c = await render(<AdminStatus />);
  expect(c.querySelector('[aria-label="组件状况"]').textContent).toContain("数据库正常");
  expect(c.textContent).toContain("排队与后台任务");
});

test("运行状况：排队超阈值标出，失败的后台任务计数", async () => {
  stub.health = async () => ({ status: "degraded", checks: { database: "ok", worker: "down: 没有在线的 worker", rerank: "not enabled" } });
  stub.adminModels = async () => ({ queue: { waiting: 26, oldest_seconds: 130, alert: 20, alert_seconds: 120 } });
  stub.adminJobs = async () => ({ summary: { "kb.parse": { done: 5, failed: 2 } }, recent: [] });
  const c = await render(<AdminStatus />);
  const q = c.querySelector('[aria-label="网关排队"]').textContent;
  expect(q).toContain("26 / 20");
  expect(q).toContain("超阈值");
  expect(q).toContain("最久已等 2 分钟");
  expect(c.querySelector('[aria-label="组件状况"]').textContent).toContain("重排服务未启用");
  const jobs = c.querySelector('[aria-label="后台任务"]').textContent;
  expect(jobs).toContain("kb.parse");
  expect(jobs).toMatch(/失败.*2/);
});

test("运行状况：排队与任务失败显示原因，重试后恢复", async () => {
  let n = 0;
  stub.health = async () => ({ status: "ok", checks: { database: "ok" } });
  stub.adminModels = async () => { n += 1; if (n === 1) throw new Error("网络中断"); return { queue: { waiting: 0, oldest_seconds: 0, alert: 20, alert_seconds: 120 } }; };
  stub.adminJobs = async () => ({ summary: {}, recent: [] });
  const c = await render(<AdminStatus />);
  expect(c.textContent).toContain("排队与后台任务加载失败：网络中断");
  await act(async () => { c.querySelector('[role="alert"] button').click(); });
  expect(c.textContent).toContain("没有排队");
  expect(c.textContent).toContain("还没有后台任务");
});
