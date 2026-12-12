// 六期 A140：我的项目两页签（项目列表 / 项目总览），删除记录并入项目总览；接口打桩，只用虚拟客户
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
vi.mock("../api.js", async (orig) => ({
  ...(await orig()),
  api: {
    projects: async () => [{ code: "BANK-A", service: "差距分析", tier: "standard", industry: "银行", week: 1, total_weeks: 8, phase: 1, phase_name: "启动", next_milestone: "启动会" }],
    confirmations: async () => [],
    portfolio: async () => [row("BANK-A", true), row("GRID-B", false)],
    earlyStarts: async () => [],
    kbTradeoffs: async () => [],   // #1128
    deletions: async () => [],
    kbLine: () => new Promise(() => {}),
  },
}));
const { default: Projects } = await import("./Projects.jsx");

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
let root, el;
afterEach(() => { if (root) act(() => root.unmount()); el?.remove(); root = el = undefined; });
const render = async (url) => {
  el = document.body.appendChild(document.createElement("div"));
  await act(async () => { root = createRoot(el); root.render(<MemoryRouter initialEntries={[url]}><Projects /></MemoryRouter>); });
};
const tabs = () => [...el.querySelectorAll('[role="tab"]')];
const names = (scope) => scope.map((b) => b.textContent);
const click = async (t) => { await act(async () => { tabs().find((b) => b.textContent.includes(t)).click(); }); };

test("非负责人只有项目列表，没有项目总览页签；?tab=overview 也回到列表", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render("/projects?tab=overview");
  expect(names(tabs())).toEqual(["项目列表"]);
  expect(el.textContent).toContain("点击进入项目驾驶舱");
  expect(el.textContent).not.toContain("GRID-B");
});

test("issue 910 走查：我的项目页头副标题按 54-v4", async () => {
  auth = { user: { username: "c1", roles: ["consultant"] } };
  await render("/projects");
  expect(el.querySelector(".sub").textContent).toBe("只列你参与的项目；点进去落到驾驶舱（会议时间线）");
});

test("负责人两页签：项目列表（默认）/ 项目总览", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/projects");
  expect(names(tabs())).toEqual(["项目列表", "项目总览"]);
  expect(tabs()[0].getAttribute("aria-selected")).toBe("true");
});

test("项目总览：非成员项目置灰且不可点击，成员项目可进入", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/projects");
  await click("项目总览");
  const rows = [...el.querySelectorAll('[aria-label="项目明细"] tbody tr')];
  const grid = rows.find((r) => r.textContent.includes("GRID-B"));
  const bank = rows.find((r) => r.textContent.includes("BANK-A"));
  expect(grid.getAttribute("aria-disabled")).toBe("true");
  expect(grid.querySelector("a")).toBeNull();
  expect(bank.querySelector("a")?.getAttribute("href")).toBe("/project/BANK-A");
});

test("?tab=overview 直接打开总览；?tab=deletions 打开总览里的资料删除记录子页签", async () => {
  auth = { user: { username: "l1", roles: ["project_lead"] } };
  await render("/projects?tab=overview");
  expect(tabs()[1].getAttribute("aria-selected")).toBe("true");
  expect(el.textContent).toContain("GRID-B");
  act(() => root.unmount()); el.remove();
  await render("/projects?tab=deletions");
  expect(tabs()[1].getAttribute("aria-selected")).toBe("true");
  expect(el.textContent).toContain("没有删除申请");
  expect(el.textContent).toContain("资料删除记录");
});
