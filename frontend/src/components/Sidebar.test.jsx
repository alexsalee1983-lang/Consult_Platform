// 六期 A139 左栏 v3（示意 52）：五块、账户区菜单、项目栏“← 我的项目”、面包屑可点与 ⇅ 切换项目（接口打桩，只用虚拟客户）
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

const stub = {};
let roles = ["consultant"];
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: new Proxy({}, { get: (_, k) => stub[k] || (() => new Promise(() => {})) }),
}));
vi.mock("../auth.jsx", async (orig) => ({
  ...(await orig()),
  useAuth: () => ({ status: "ok", user: { username: "li", displayName: "李工", roles }, logout: async () => {} }),
}));
const { default: Sidebar } = await import("./Sidebar.jsx");
const { default: Breadcrumb } = await import("./Breadcrumb.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
async function render(node, path = "/my-tasks") {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[path]}>{node}</MemoryRouter>); });
  return el;
}
afterEach(() => { act(() => root.unmount()); el.remove(); for (const k in stub) delete stub[k]; roles = ["consultant"]; });
const links = (c, sel = "nav a") => [...c.querySelectorAll(sel)].map((a) => [a.textContent, a.getAttribute("href")]);

test("A139 左栏五块：我的任务、我的项目、知识中心 4 项、系统、底部账户区", async () => {
  roles = ["consultant", "project_lead"];
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => ({ status: "ok", checks: {} });
  const c = await render(<Sidebar />);
  const ls = links(c, 'nav[aria-label="交付导航"] a');
  expect(ls.map(([t]) => t.replace(/\d+$/, ""))).toEqual(["我的任务", "项目列表", "项目总览", "资料删除", "知识全景", "健康总览", "缺口与补齐", "投料箱", "指标看板", "质量事件"]);
  const caps = [...c.querySelectorAll('nav[aria-label="交付导航"] .cap')].map((x) => x.textContent);
  expect(caps).toEqual(["我的项目", "知识中心", "系统"]);   // issue 2071：60-v10 左栏“我的项目”分组三项
  const acct = c.querySelector('[aria-label="账户"]');
  expect(acct.textContent).toContain("李工");
  expect(acct.textContent).toContain("业务负责人");
  expect(c.querySelector('[role="menu"][aria-label="账户菜单"]')).toBeNull();
  await act(async () => acct.querySelector("button[aria-haspopup]").click());
  const menu = c.querySelector('[role="menu"][aria-label="账户菜单"]');
  expect(links(menu, "a")).toEqual([["个人设置", "/settings"], ["规则与阈值", "/settings/rules?tab=kb"], ["保留期", "/settings/rules?tab=dlv"]].map(([t, h]) => [expect.stringContaining(t), h]));
  expect(menu.textContent).toContain("退出登录");
});

// 六期 A136（总成 2.3，54-v4 acc54）：菜单头像姓名角色；帮助与快捷键在退出登录之前，点开列出快捷键；系统状态一行在账户按钮上方
test("A136 账户菜单：头部姓名角色、帮助与快捷键、退出登录收尾，系统状态一行", async () => {
  roles = ["consultant", "project_lead"];
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => ({ status: "ok", checks: {} });
  const c = await render(<Sidebar />);
  expect(c.querySelector('[aria-label="系统状态"]').textContent).toContain("系统正常");
  const acct = c.querySelector('[aria-label="账户"]');
  await act(async () => acct.querySelector("button[aria-haspopup]").click());
  const menu = c.querySelector('[role="menu"][aria-label="账户菜单"]');
  const head = menu.querySelector(".acct-head");
  expect(head.textContent).toContain("李工");
  expect(head.textContent).toContain("业务负责人");
  const items = [...menu.querySelectorAll('[role="menuitem"]')].map((x) => x.textContent);
  expect(items.slice(-2).map((t) => t.replace(/\s/g, ""))).toEqual(["帮助与快捷键", "退出登录"]);
  expect(menu.querySelector('[aria-label="快捷键"]')).toBeNull();
  const help = [...menu.querySelectorAll('[role="menuitem"]')].find((x) => x.textContent.includes("帮助与快捷键"));
  await act(async () => help.click());
  const keys = c.querySelector('[aria-label="快捷键"]');
  expect(keys.textContent).toContain("Esc");
  expect(keys.textContent).toContain("顾问对话");
  // issue 2071：练习项目入口在帮助页，帮助展开里给“帮助页”链接
  expect([...menu.querySelectorAll("a")].find((x) => x.textContent.includes("帮助页")).getAttribute("href")).toBe("/help");
});

test("A139 非业务负责人看不到系统块的指标看板、质量事件", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  for (const r of [["consultant"], ["knowledge_expert"], ["knowledge_admin"]]) {
    roles = r;
    const c = await render(<Sidebar />);
    const hrefs = links(c).map(([, h]) => h);
    expect(hrefs).not.toContain("/indicators");
    expect(hrefs).not.toContain("/quality-incidents");
    act(() => root.unmount()); el.remove();
  }
  el = document.body.appendChild(document.createElement("div")); root = createRoot(el);
});

test("A139 项目栏顶部固定“← 我的项目”，一点回列表", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  const c = await render(<Sidebar />, "/project/BANK-A/analysis");
  const back = c.querySelector('nav[aria-label="项目导航"] a[href="/projects"]');
  expect(back.textContent).toContain("← 我的项目");
});

test("A139 面包屑每段可点，项目名旁 ⇅ 切换到另一个项目", async () => {
  stub.projects = async () => [{ code: "BANK-A", name: "SOC 差距分析" }, { code: "GRID-B", name: "IRE 应急能力评估" }];
  const c = await render(<Breadcrumb />, "/project/BANK-A/n3-report?part=facts");  // 交付件页由页内面包屑显示，顶部一行不重复
  const nav = c.querySelector('nav[aria-label="面包屑"]');
  expect(links(nav, "a")).toEqual([["我的项目", "/projects"], ["BANK-A", "/project/BANK-A"]]);
  expect(nav.textContent).toContain("中期汇报 › 材料");   // 当前页不做链接
  await act(async () => nav.querySelector('button[aria-label="切换项目"]').click());
  await act(async () => { await new Promise((r) => setTimeout(r, 0)); });
  const menu = c.querySelector('[role="menu"][aria-label="切换项目"]');
  expect(links(menu, "a")).toEqual([[expect.stringContaining("GRID-B"), "/project/GRID-B"]]);
});

test("A139 不在项目里不显示面包屑", async () => {
  const c = await render(<Breadcrumb />, "/my-tasks");
  expect(c.querySelector('nav[aria-label="面包屑"]')).toBeNull();
});

test("A124 项目内图标条：当前页所在的“我的项目”组常亮，其他组不亮；Logo 副标题中文", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  stub.project = async () => ({ code: "BANK-A", deliverables: [] });
  const c = await render(<Sidebar />, "/project/BANK-A");
  const cur = [...c.querySelectorAll('.strip .gi[aria-current="true"]')].map((b) => b.getAttribute("aria-label"));
  expect(cur).toEqual(["我的项目"]);
  expect(c.querySelector(".logo").textContent).not.toContain("内部 · 安全咨询");   // issue 1406：57-v3 去副标
  expect(c.querySelector(".logo [style]")).toBeNull();
  expect(c.querySelector(".logo").textContent).not.toContain("ADVISORY");
});

// #1198（#1194 中-4、低-5）：质量事件角标取未关闭数；平台管理第二个页签左栏仍高亮
test("1198 质量事件未关闭数角标，系统块页签保持高亮", async () => {
  roles = ["consultant", "project_lead"];
  stub.myTasks = async () => ({ tasks: [] });
  stub.health = async () => ({ status: "ok", checks: {} });
  const asked = [];
  stub.qualityIncidents = async (status) => { asked.push(status); return { items: [{ id: 1, status: "open" }, { id: 2, status: "open" }] }; };
  const c = await render(<Sidebar />, "/indicators");
  expect(asked).toEqual(["open"]);
  const q = [...c.querySelectorAll("nav a")].find((a) => a.textContent.startsWith("质量事件"));
  expect(q.querySelector(".n").textContent).toBe("2");
  act(() => root.unmount()); el.remove();
  roles = ["sys_admin"];
  const c2 = await render(<Sidebar />, "/admin/models");
  const on = [...c2.querySelectorAll("nav a.on")].map((a) => a.textContent);
  expect(on).toEqual(["平台管理"]);
});

test("issue 1406 左栏可收起：« 收起后加 mini 类，» 展开还原", async () => {
  stub.myTasks = async () => ({ tasks: [] });
  const c = await render(<Sidebar />);
  const btn = c.querySelector("button.side-fold");
  expect(btn.getAttribute("aria-label")).toBe("收起左栏");
  await act(async () => btn.click());
  expect(c.querySelector("aside").classList.contains("mini")).toBe(true);
  expect(btn.getAttribute("aria-label")).toBe("展开左栏");
  await act(async () => btn.click());
  expect(c.querySelector("aside").classList.contains("mini")).toBe(false);
});
