// 六期 A140 → issue 2071（60-v10 左栏三项入口）：项目列表 / 项目总览 / 资料删除各一页，页签互链；接口打桩，只用虚拟客户
import { act } from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router";
import { afterEach, expect, test, vi } from "vitest";

let auth;
vi.mock("../auth.jsx", async (orig) => ({ ...(await orig()), useAuth: () => auth }));
const row = (code, is_member) => ({
  code, industry: "银行", product_name: "等保差距分析", tier: "standard", phase_name: "分析", week: 2, total_weeks: 8,
  managers: ["pm1"], member_count: 3, deliverables: {}, retention_state: "active", deletion_status: "", deleted: false, is_member,
});
const ONE = [{ code: "BANK-A", service: "差距分析", tier: "standard", industry: "银行", week: 1, total_weeks: 8, phase: 1, phase_name: "启动", next_milestone: "启动会" }];
let projs = ONE;
let health = {};
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    projects: async () => projs,
    projectsHealth: async () => health,
    teamLoad: async () => ({ rows: [], normal: { projects: 3, reviews: 3 } }),
    confirmations: async () => [],
    portfolio: async () => [row("BANK-A", true), row("GRID-B", false)],
    earlyStarts: async () => [],
    kbTradeoffs: async () => [],   // #1128
    deletions: async () => [],
    kbLine: () => new Promise(() => {}),
  },
}));
const { default: Projects, PortfolioPage, DeletionsPage } = await import("./Projects.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { projs = ONE; if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async (url, Page = Projects) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><Page /></MemoryRouter>); });
};
const tabs = () => [...el.querySelectorAll('[role="tab"]')];
const names = (scope) => scope.map((b) => b.textContent);

test("非负责人只有项目列表，没有项目总览页签", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render("/projects");
  expect(names(tabs())).toEqual(["项目列表"]);
  expect(el.textContent).toContain("点击进入项目驾驶舱");
  expect(el.textContent).not.toContain("GRID-B");
});

test("issue 910 走查：我的项目页头副标题按 54-v4", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render("/projects");
  expect(el.querySelector(".sub").textContent).toBe("只列你参与的项目；点进去落到驾驶舱（会议时间线）");
});

test("负责人三页签（60-v10）：项目列表（默认）/ 项目总览 / 资料删除；页头没有重复的“项目总览”按钮", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/projects");
  expect(names(tabs())).toEqual(["项目列表", "项目总览", "资料删除"]);
  expect(tabs().map((a) => a.getAttribute("href"))).toEqual(["/projects", "/portfolio", "/deletions"]);   // issue 2071：各是一页
  expect(el.textContent).not.toContain("练习项目");   // issue 2071：练习项目移到帮助页
  expect([...el.querySelectorAll("a.u-btn")].some((a) => a.textContent === "项目总览")).toBe(false);
  expect(el.querySelector("h1").textContent).toBe("项目列表");
  expect(tabs()[0].getAttribute("aria-selected")).toBe("true");
});

test("项目总览：非成员项目置灰且不可点击，成员项目可进入", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/portfolio", PortfolioPage);
  const rows = [...el.querySelectorAll('[aria-label="项目明细"] tbody tr')];
  const grid = rows.find((r) => r.textContent.includes("GRID-B"));
  const bank = rows.find((r) => r.textContent.includes("BANK-A"));
  expect(grid.getAttribute("aria-disabled")).toBe("true");
  expect(grid.querySelector("a")).toBeNull();
  expect(bank.querySelector("a")?.getAttribute("href")).toBe("/project/BANK-A");
});

test("项目总览页高亮“项目总览”页签、没有先行启动与知识取舍（issue 2071 迁到我的任务）；资料删除页高亮“资料删除”", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/portfolio", PortfolioPage);
  expect(tabs()[1].getAttribute("aria-selected")).toBe("true");
  expect(el.textContent).toContain("GRID-B");
  expect(el.querySelector('[aria-label="先行启动"]')).toBeNull();
  expect(el.querySelector('[aria-label="知识取舍"]')).toBeNull();
  act(() => root.unmount()); el.remove();
  await render("/deletions", DeletionsPage);
  expect(tabs()[2].getAttribute("aria-selected")).toBe("true");
  expect(el.textContent).toContain("没有删除申请");
  expect(el.querySelector("h1").textContent).toBe("资料删除");
});

// 总成附录 C“我的项目 · 项目卡、筛选：筛选写地址”（收口第 2 道复核 issue 1897）
test("我的项目筛选：按代号 / 名称、保护档、阶段筛，筛选写进地址可存视图", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  projs = [ONE[0], { ...ONE[0], code: "GRID-B", service: "数据安全评估", tier: "strict", phase_name: "调研" }];
  await render("/projects?tier=strict");
  const cards = () => [...el.querySelectorAll("article.pjc")].map((a) => a.getAttribute("aria-label"));
  expect(cards()).toEqual(["项目 GRID-B"]);
  expect(el.querySelector('select[aria-label="保护档"]').value).toBe("strict");
  expect(el.textContent).toContain("共 2 个，筛出 1 个");
  const phase = el.querySelector('select[aria-label="阶段"]');
  expect([...phase.options].map((o) => o.value)).toEqual(["", "启动", "调研"]);
  await act(async () => { const t = el.querySelector('select[aria-label="保护档"]'); t.value = ""; t.dispatchEvent(new Event("change", { bubbles: true })); });
  expect(cards()).toEqual(["项目 BANK-A", "项目 GRID-B"]);
  const q = el.querySelector('input[aria-label="按代号或名称筛"]');
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(q, "评估"); q.dispatchEvent(new Event("input", { bubbles: true })); });
  expect(cards()).toEqual(["项目 GRID-B"]);
  expect([...el.querySelectorAll("button")].find((b) => b.textContent === "保存当前视图").disabled).toBe(false);
});

// issue 1906：项目不足 2 个时，地址带筛选仍显示工具条可清除；地址里不在选项内的阶段值忽略
test("只有 1 个项目但地址带了排除它的筛选：工具条照常显示，能清掉", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render("/projects?q=不存在的项目");
  const q = el.querySelector('input[aria-label="按代号或名称筛"]');
  expect(q).not.toBeNull();
  expect(el.querySelectorAll("article.pjc").length).toBe(0);
  await act(async () => { Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(q, ""); q.dispatchEvent(new Event("input", { bubbles: true })); });
  expect(el.querySelectorAll("article.pjc").length).toBe(1);
});

test("地址里的阶段值不在选项内：忽略，不筛掉项目", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  projs = [ONE[0], { ...ONE[0], code: "GRID-B", phase_name: "调研" }];
  await render("/projects?phase=乱写");
  expect(el.querySelectorAll("article.pjc").length).toBe(2);
});

// issue 2007（60-v10 projects）：页头“保存视图”、顶部“本周客户会”只列本周的下一场会，严格保护标出
test("项目列表：页头有保存视图；本周客户会按日期列出本周的会，链到会议页", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  const { bjToday } = await import("../localDate.js");
  const today = bjToday();   // issue 2311：“今天”按服务器北京时间
  const far = "2099-01-05";
  projs = [ONE[0], { ...ONE[0], code: "GRID-B", tier: "strict" }, { ...ONE[0], code: "MFG-C" }];
  const H = (m) => ({ lights: [], issues: [], next_meeting: m });
  health = { "BANK-A": H({ date: today, name: "中期会", page: "n4-mid-mtg" }),
    "GRID-B": H({ date: today, name: "现场", page: "n2-onsite" }),
    "MFG-C": H({ date: far, name: "启动会", page: "n1-kick" }) };
  await render("/projects");
  const head = el.querySelector('[aria-label="保存视图"]');
  expect(head).not.toBeNull();
  expect(el.querySelectorAll('[aria-label="保存视图"]').length).toBe(1);
  const wk = el.querySelector('[aria-label="本周客户会"]');
  const links = [...wk.querySelectorAll("a")];
  expect(links.map((a) => a.getAttribute("href"))).toEqual(["/project/BANK-A/n4-mid-mtg", "/project/GRID-B/n2-onsite"]);
  expect(links[1].textContent).toContain("严格保护");
  expect(wk.textContent).not.toContain("MFG-C");
  expect(el.querySelector('[aria-label="团队负载"]')).toBeNull();
  health = {};
});
