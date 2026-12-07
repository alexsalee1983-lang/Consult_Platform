// 六期 A88 设置页：个人设置人人可见，平台设置按角色显示；运行与审计分“审计 / 运行”两个页签，只留五项（另加投毒上报卡）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: () => () => new Promise(() => {}) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles } }),
}));

const { default: Settings, platformSettingsFor } = await import("./Settings.jsx");
const { default: SystemHub, systemPagesFor } = await import("./SystemHub.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; roles = ["consultant"]; });
const texts = (c, sel) => [...c.querySelectorAll(sel)].map((x) => x.textContent);
const labels = (r) => platformSettingsFor({ roles: r }).map((p) => p.label);

test("A88 平台设置按角色显示", () => {
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["knowledge_expert"])).toEqual([]);
  expect(labels(["security_auditor"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["规则与阈值", "保留期"]);
  expect(labels(["sys_admin"])).toEqual(["用户与角色", "模型配置", "运行层门槛与开关", "保留期"]);
});

test("A88 设置页：个人设置人人有修改口令；顾问没有平台设置", async () => {
  const c = await render(<Settings />, "/settings");
  const personal = c.querySelector('[aria-label="个人设置"]');
  expect(personal.querySelector('a[href="/account/password"]').textContent).toContain("修改口令");
  expect(c.querySelector('[aria-label="平台设置"]')).toBeNull();
});

test("A88 设置页：系统管理员看到用户、模型、运行层，保留期只读", async () => {
  roles = ["sys_admin"];
  const c = await render(<Settings />, "/settings");
  const pf = c.querySelector('[aria-label="平台设置"]');
  const hrefs = [...pf.querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toEqual(["/admin/users", "/admin/models", "/admin/runtime-config"]);
  expect(pf.textContent).toContain("只读");
});

test("A88 设置页：项目负责人看到规则与阈值和保留期（链到资料删除）", async () => {
  roles = ["consultant", "project_lead"];
  const c = await render(<Settings />, "/settings");
  const hrefs = [...c.querySelector('[aria-label="平台设置"]').querySelectorAll("a")].map((a) => a.getAttribute("href"));
  expect(hrefs).toEqual(["/kb/rules", "/deletions"]);
});

test("A88 运行与审计不再列用户、模型、运行层", () => {
  const all = systemPagesFor({ roles: ["sys_admin", "project_lead", "security_auditor", "knowledge_admin"] }).map((p) => p.label);
  expect(all.some((l) => /用户|模型|运行层/.test(l))).toBe(false);
  expect(systemPagesFor({ roles: ["sys_admin"] })).toEqual([]);
});

test("A88 运行与审计分审计 / 运行两个页签", async () => {
  roles = ["consultant", "project_lead", "knowledge_admin", "security_auditor"];
  let c = await render(<SystemHub />, "/system");
  expect(texts(c, "[role=tab]")).toEqual(["审计", "运行"]);
  expect(texts(c, "ul a")).toEqual(["审计日志", "质量事件"]);
  await act(async () => c.querySelectorAll("[role=tab]")[1].click());
  expect(texts(c, "ul a")).toEqual(["指标看板", "入库批次", "投毒处置", "来源与采集"]);
});

test("A88 运行与审计：审计员只有审计页签，知识专家只有运行页签（投毒上报卡照旧）", async () => {
  roles = ["security_auditor"];
  let c = await render(<SystemHub />, "/system");
  expect(texts(c, "[role=tab]")).toEqual(["审计"]);
  expect(texts(c, "ul a")).toEqual(["审计日志"]);
  act(() => root.unmount()); el.remove();
  roles = ["knowledge_expert"];
  c = await render(<SystemHub />, "/system");
  expect(texts(c, "[role=tab]")).toEqual(["运行"]);
  expect(texts(c, "ul a")).toEqual(["报告疑似投毒", "来源与采集"]);
});

test("A88/A139 左栏：所有角色从底部账户区进个人设置，左栏导航里不再单列设置、修改口令、规划与规则", async () => {
  for (const r of [["consultant"], ["consultant", "project_lead"], ["sys_admin"], ["security_auditor"]]) {
    roles = r;
    const c = await render(<Sidebar />);
    const ls = [...c.querySelectorAll("nav a")].map((a) => [a.textContent, a.getAttribute("href")]);
    expect(ls.some(([t, h]) => t.includes("设置") || h === "/settings")).toBe(false);
    expect(ls.some(([t]) => /修改口令|规划与规则/.test(t))).toBe(false);
    await act(async () => c.querySelector('[aria-label="账户"] button[aria-haspopup]').click());
    const menu = [...c.querySelectorAll('[role="menu"][aria-label="账户菜单"] a')].map((a) => [a.textContent, a.getAttribute("href")]);
    expect(menu.some(([t, h]) => t.includes("个人设置") && h === "/settings")).toBe(true);
    act(() => root.unmount()); el.remove(); root = el = null;
  }
});
