// 六期 A88 设置页：个人设置人人可见，平台设置按角色显示；系统块各角色直达（A142 取消运行与审计中转页，见 systemTabs.test.jsx）。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["consultant"];
let prefs = null;
let notesFn = null;
const savePrefs = vi.fn(async () => {});
const refresh = vi.fn(async () => {});
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => (k === "notifications" && notesFn ? notesFn : () => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "u1", roles, prefs }, savePrefs, refresh }),
}));

const { default: Settings } = await import("./Settings.jsx");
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

test("六期 2009 设置页按 60-v10 个人设置：各角色都不再有“平台设置”区块（保留期在账户区、资料删除在我的项目，总成 2.3）", async () => {
  for (const r of [["consultant"], ["consultant", "project_lead"], ["sys_admin"], ["security_auditor"]]) {
    roles = r;
    const c = await render(<Settings />, "/settings");
    expect([...c.querySelectorAll('[aria-label="个人设置"] button')].some((b) => b.textContent === "修改口令")).toBe(true);   // issue 2621：v10.2 是按钮
    expect(c.querySelector('[aria-label="平台设置"]')).toBeNull();
    expect(c.textContent).not.toContain("资料删除");
    act(() => root.unmount()); el.remove();
  }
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
  const seg = personal.querySelector('[aria-label="默认首页"]');   // issue 2621：v10.2 默认首页是分段
  expect([...seg.querySelectorAll("button")].map((o) => o.textContent)).toEqual(["我的任务", "我的项目", "投料箱"]);
  await act(async () => [...seg.querySelectorAll("button")].find((b) => b.textContent === "我的项目").click());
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

test("六期 2009 个人设置对齐 60-v10：有“界面密度”标准/紧凑开关，全平台一个，切换写 <html data-density>", async () => {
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

test("六期 2009 个人设置补“近 7 天通知”：按要你动手/推进分日堆叠，只统计通知条数", async () => {
  const now = Date.now() / 1000;
  const { NotifyTrend } = await import("./Settings.jsx");
  notesFn = async () => ({ unread: 1, items: [
    { key: "a", layer: "today", ts: now }, { key: "b", layer: "note", ts: now }, { key: "c", layer: "note", ts: now - 86400 },
    { key: "old", layer: "today", ts: now - 30 * 86400 },
  ] });
  const c = await render(<NotifyTrend />, "/settings");
  notesFn = null;
  const sec = c.querySelector('[aria-label="近 7 天通知"]');
  expect(sec).not.toBeNull();
  expect(sec.textContent).toContain("要你动手");
  expect(sec.textContent).toContain("推进");
  expect(sec.querySelectorAll("svg rect").length).toBe(3);   // 7 天窗口外的 old 不计
});

test("issue 2628 近 7 天通知改用后端 week（分日计数不受列表截断）", async () => {
  const { NotifyTrend } = await import("./Settings.jsx");
  notesFn = async () => ({ unread: 0, items: [], week: { days: ["12-27", "12-28", "12-29", "12-30", "12-31", "01-01", "01-02"],
    action: [0, 0, 3, 2, 4, 3, 3], progress: [1, 0, 4, 5, 3, 6, 2] } });
  const c = await render(<NotifyTrend />, "/settings");
  notesFn = null;
  const sec = c.querySelector('[aria-label="近 7 天通知"]');
  expect(sec.querySelector("svg").getAttribute("aria-label")).toBe("近 7 天通知（12-27～01-02）");
  expect(sec.querySelectorAll("svg rect").length).toBe(11);
  expect(sec.textContent).toContain("15");   // 要你动手合计
  expect(sec.textContent).toContain("21");   // 推进合计
});
