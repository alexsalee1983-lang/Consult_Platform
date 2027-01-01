// #2590：AC-v102-24 去重复页签（总成 2.13 第 4 条、F.10）。业务负责人左栏“我的项目”下 项目列表 / 项目总览 / 资料删除 三页：
// 顶部都没有页签，只留左栏三项导航；老链接 ?tab= 照常打开对应页；顾问左栏没有项目总览、资料删除，直接访问出无权限页。
// 走整站路由（App + AuthProvider），接口打桩，只用虚拟客户。
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, useLocation } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let roles = ["project_lead"];
vi.mock("./api.js", async (orig) => {
  const o = await orig();
  const me = async () => ({ username: "u-lead", display_name: "虚拟负责人", roles, csrf_token: "t" });
  const empty = async () => [];
  const known = { me, projects: empty, portfolio: empty, deletions: empty, earlyStarts: empty, kbTradeoffs: empty, confirmations: empty,
    myTasks: async () => ({ tasks: [] }), projectsHealth: async () => ({}), teamLoad: async () => ({ rows: [], normal: { projects: 3, reviews: 3 } }) };
  return { ...o, api: new Proxy({}, { get: (_, k) => known[k] || (() => new Promise(() => {})) }) };
});
const { default: App } = await import("./App.jsx");
const { AuthProvider } = await import("./auth.jsx");
globalThis.IS_REACT_ACT_ENVIRONMENT = true;
vi.stubGlobal("localStorage", globalThis.jsdom.window.localStorage);

let root, el, loc;
function Loc() { loc = useLocation(); return null; }
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = null; roles = ["project_lead"]; });
async function open(url) {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => {
    root = createRoot(el);
    root.render(<MemoryRouter initialEntries={[url]}><AuthProvider><App /><Loc /></AuthProvider></MemoryRouter>);
  });
  await vi.waitFor(() => expect(el.querySelector("nav[aria-label='交付导航']")).not.toBeNull(), { timeout: 4000, interval: 20 });
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  return el;
}
const navLabels = (c) => [...c.querySelectorAll("nav[aria-label='交付导航'] a")].map((a) => a.textContent.replace(/\d+$/, ""));
const mainTabs = (c) => [...c.querySelectorAll("[role='tab'], .u-tabs")].filter((x) => !x.closest("nav, aside"));
const title = (c) => c.querySelector("h1")?.textContent || "";

test("AC-v102-24 业务负责人：项目列表 / 项目总览 / 资料删除三页顶部都没有页签，左栏“我的项目”三项导航", async () => {
  for (const [url, t] of [["/projects", "项目列表"], ["/portfolio", "项目总览"], ["/deletions", "资料删除"]]) {
    const c = await open(url);
    expect(navLabels(c)).toEqual(expect.arrayContaining(["项目列表", "项目总览", "资料删除"]));
    await vi.waitFor(() => expect(title(c)).toContain(t), { timeout: 4000, interval: 20 });
    expect(mainTabs(c)).toEqual([]);
    act(() => root.unmount()); el.remove(); root = null;
  }
});

test("AC-v102-24 老链接 /projects?tab=overview、?tab=deletions 照常打开对应页", async () => {
  for (const [url, to, t] of [["/projects?tab=overview", "/portfolio", "项目总览"], ["/projects?tab=deletions", "/deletions", "资料删除"]]) {
    const c = await open(url);
    await vi.waitFor(() => expect(loc.pathname).toBe(to), { timeout: 4000, interval: 20 });
    await vi.waitFor(() => expect(title(c)).toContain(t), { timeout: 4000, interval: 20 });
    expect(mainTabs(c)).toEqual([]);
    act(() => root.unmount()); el.remove(); root = null;
  }
});

test("AC-v102-24 换顾问登录：左栏没有项目总览、资料删除；直接访问出无权限页", async () => {
  roles = ["consultant"];
  let c = await open("/projects");
  expect(navLabels(c)).toContain("项目列表");
  expect(navLabels(c)).not.toContain("项目总览");
  expect(navLabels(c)).not.toContain("资料删除");
  act(() => root.unmount()); el.remove(); root = null;
  for (const url of ["/portfolio", "/deletions"]) {
    c = await open(url);
    await vi.waitFor(() => expect(c.textContent).toContain("这个角色看不到本页"), { timeout: 4000, interval: 20 });
    expect(c.textContent).not.toContain("终确认");
    act(() => root.unmount()); el.remove(); root = null;
  }
});
