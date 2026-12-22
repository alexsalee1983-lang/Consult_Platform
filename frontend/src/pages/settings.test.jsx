// 六期 A88 设置页：个人设置人人可见，平台设置按角色显示；系统块各角色直达（A142 取消运行与审计中转页，见 systemTabs.test.jsx）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
let prefs = null;
const savePrefs = vi.fn(async () => {});
const refresh = vi.fn(async () => {});
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: () => () => new Promise(() => {}) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles, prefs }, savePrefs, refresh }),
}));

const { default: Settings, platformSettingsFor } = await import("./Settings.jsx");
const { systemPagesFor } = await import("./SystemHub.jsx");
const { default: Sidebar } = await import("../components/Sidebar.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);
let root, el;
async function render(node, path = "/") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root?.unmount()); el?.remove(); root = el = null; roles = ["consultant"]; prefs = null; savePrefs.mockClear(); refresh.mockClear(); });
const labels = (r) => platformSettingsFor({ roles: r }).map((p) => p.label);

test("A88 平台设置按角色显示", () => {
  expect(labels(["consultant"])).toEqual([]);
  expect(labels(["knowledge_expert"])).toEqual([]);
  expect(labels(["security_auditor"])).toEqual([]);
  expect(labels(["consultant", "project_lead"])).toEqual(["保留期", "资料删除"]);   // 规则与阈值移到账户区（#917）
  expect(labels(["sys_admin"])).toEqual(["保留期"]);   // 其余在“平台管理”页签
  // #1092 走查：保留期登记在 结项汇报 › 收尾（原“设置 · 验收与保留期”已挪走）
  const keep = platformSettingsFor({ roles: ["project_lead"] }).find((p) => p.label === "保留期");
  expect(keep.desc).toContain("结项汇报 › 收尾");
  expect(keep.desc).not.toContain("设置 · 验收与保留期");
});

test("A88 设置页：个人设置人人有修改口令；顾问没有平台设置", async () => {
  const c = await render(<Settings />, "/settings");
  const personal = c.querySelector('[aria-label="个人设置"]');
  expect(personal.querySelector('a[href="/account/password"]').textContent).toContain("修改口令");
  expect(c.querySelector('[aria-label="平台设置"]')).toBeNull();
});

test("P20 设置页：系统管理员只剩保留期只读，用户、模型、运行配置在平台管理", async () => {
  roles = ["sys_admin"];
  const c = await render(<Settings />, "/settings");
  const pf = c.querySelector('[aria-label="平台设置"]');
  expect(pf.querySelectorAll("a").length).toBe(0);
  expect(pf.textContent).toContain("只读");
});

test("A88 设置页：咨询业务负责人看到保留期只读说明，资料删除单独链接（六期 A151）", async () => {
  roles = ["consultant", "project_lead"];
  const c = await render(<Settings />, "/settings");
  const pf = c.querySelector('[aria-label="平台设置"]');
  const links = [...pf.querySelectorAll("a")].map((a) => [a.textContent, a.getAttribute("href")]);
  expect(links).toEqual([["资料删除", "/projects?tab=deletions"]]);   // 保留期不再落到删除队列
  expect(pf.textContent).toContain("保留期只读");
});

test("A142 系统块不再列用户、模型、运行层，系统管理员只有平台管理一项", () => {
  const all = systemPagesFor({ roles: ["sys_admin", "project_lead", "security_auditor", "knowledge_admin"] }).map((p) => p.label);
  expect(all.some((l) => /用户|模型|运行层/.test(l))).toBe(false);
  expect(systemPagesFor({ roles: ["sys_admin"] }).map((p) => p.label)).toEqual(["平台管理"]);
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

const PREFS = { notify_mode: "urgent", notify_digest: true, home_page: "my-tasks",
  home_options: [{ key: "my-tasks", label: "我的任务" }, { key: "projects", label: "我的项目" }, { key: "kb-intake", label: "投料箱" }] };

test("C3 个人设置：通知方式、每日汇总、默认首页，改动即保存；不设健康总览开关", async () => {
  prefs = PREFS;
  const c = await render(<Settings />, "/settings");
  const personal = c.querySelector('[aria-label="个人设置"]');
  const radios = [...personal.querySelectorAll("input[name=notify_mode]")];
  expect(radios.map((r) => r.checked)).toEqual([true, false]);
  expect(personal.textContent).toContain("只推“今天必须”和超时升级");
  expect(personal.textContent).toContain("其余每天一封汇总（08:30）");
  expect(personal.textContent).not.toContain("健康总览");
  await act(async () => radios[1].click());
  expect(savePrefs).toHaveBeenLastCalledWith({ notify_mode: "all" });
  await act(async () => personal.querySelector("input[name=notify_digest]").click());
  expect(savePrefs).toHaveBeenLastCalledWith({ notify_digest: false });
  const sel = personal.querySelector("select");
  expect([...sel.options].map((o) => o.textContent)).toEqual(["我的任务", "我的项目", "投料箱"]);
  await act(async () => { sel.value = "projects"; sel.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(savePrefs).toHaveBeenLastCalledWith({ home_page: "projects" });
});

test("C3 个人设置：系统管理员没有默认首页可选", async () => {
  roles = ["sys_admin"];
  prefs = { ...PREFS, home_options: [] };
  const c = await render(<Settings />, "/settings");
  expect(c.querySelector('[aria-label="默认首页"]')).toBeNull();
  expect(c.querySelector('[aria-label="通知"]')).not.toBeNull();
});

test("C3 默认首页：按个人设置跳转，选项外的值和系统角色不受影响", async () => {
  const { homePath } = await import("../auth.jsx");
  expect(homePath({ roles: ["consultant"], prefs: { ...PREFS, home_page: "projects" } })).toBe("/projects");
  expect(homePath({ roles: ["consultant"], prefs: { ...PREFS, home_page: "kb-health" } })).toBe("/my-tasks");
  expect(homePath({ roles: ["consultant"] })).toBe("/my-tasks");
  expect(homePath({ roles: ["sys_admin"], prefs: { ...PREFS, home_page: "projects" } })).toBe("/my-tasks");
});

test("单1199余项：偏好没取到时个人设置给“没取到 · 重试”，点重试再取一次", async () => {
  prefs = null;
  const c = await render(<Settings />, "/settings");
  const personal = c.querySelector('[aria-label="个人设置"]');
  expect(personal.textContent).toContain("个人偏好：这部分没取到");
  const retry = [...personal.querySelectorAll("button")].find((b) => b.textContent === "重试");
  expect(retry).toBeTruthy();
  await act(async () => retry.click());
  expect(refresh).toHaveBeenCalledTimes(1);
});

test("#2009 个人设置对齐 60-v10：有“界面密度”标准/紧凑开关，全平台一个，切换写 <html data-density>", async () => {
  prefs = PREFS;
  localStorage.clear();
  const c = await render(<Settings />);
  const g = c.querySelector('[aria-label="界面密度"]');
  expect(g).not.toBeNull();
  expect([...g.querySelectorAll("button")].map((b) => b.textContent)).toEqual(["标准", "紧凑"]);
  await act(async () => { [...g.querySelectorAll("button")].find((b) => b.textContent === "紧凑").click(); });
  expect(document.documentElement.dataset.density).toBe("compact");
  expect(localStorage.getItem("cp.density")).toBe("compact");
});
